"""API 接口测试"""
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


# ---- TaskState 测试 ----

def test_task_state_initial_values():
    from api import TaskState
    t = TaskState(task_id="abc", output_dir="/tmp/abc")
    assert t.status == "pending"
    assert t.output_path is None
    assert t.error is None
    assert isinstance(t.created_at, datetime)


# ---- 清理逻辑测试 ----

@pytest.mark.asyncio
async def test_cleanup_removes_expired_tasks(tmp_path):
    from api import TaskState, _tasks, _cleanup_expired_tasks

    # 创建过期任务（25 小时前）
    old_task = TaskState(task_id="old-task", output_dir=str(tmp_path / "old-task"))
    old_task.status = "done"
    old_task.completed_at = datetime.now() - timedelta(hours=25)
    Path(old_task.output_dir).mkdir()
    _tasks["old-task"] = old_task

    # 创建未过期任务
    new_task = TaskState(task_id="new-task", output_dir=str(tmp_path / "new-task"))
    new_task.status = "done"
    _tasks["new-task"] = new_task

    await _cleanup_expired_tasks(ttl_seconds=86400)

    assert "old-task" not in _tasks
    assert "new-task" in _tasks
    assert not Path(old_task.output_dir).exists()

    # 清理
    _tasks.clear()


@pytest.mark.asyncio
async def test_cleanup_skips_running_tasks(tmp_path):
    from api import TaskState, _tasks, _cleanup_expired_tasks

    running_task = TaskState(task_id="running-task", output_dir=str(tmp_path / "running"))
    running_task.status = "running"
    running_task.created_at = datetime.now() - timedelta(hours=25)
    _tasks["running-task"] = running_task

    await _cleanup_expired_tasks(ttl_seconds=86400)

    assert "running-task" in _tasks  # 不应被清理
    _tasks.clear()


# ---- 接口测试 fixture ----

@pytest.fixture
def client():
    from api import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def mock_generate():
    """mock generate() 避免真实 LLM 调用，写入假 PPTX 文件"""
    async def fake_generate(markdown_file, output_dir, **kwargs):
        output_pptx = Path(output_dir) / "output.pptx"
        output_pptx.write_bytes(b"FAKE_PPTX_CONTENT")

    with patch("api.generate", new=fake_generate):
        yield


# ---- /health ----

def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ---- /generate/async ----

def test_async_generate_returns_task_id(client, mock_generate):
    with open("tests/fixtures/mini.md", "rb") as f:
        resp = client.post(
            "/generate/async",
            files={"file": ("mini.md", f, "text/markdown")},
        )
    assert resp.status_code == 202
    data = resp.json()
    assert "task_id" in data
    assert data["status"] == "pending"


def test_async_invalid_file_rejected(client):
    resp = client.post(
        "/generate/async",
        files={"file": ("test.txt", b"hello", "text/plain")},
    )
    assert resp.status_code == 422


# ---- /tasks/{task_id} ----

def test_task_status_pending(client, mock_generate):
    with open("tests/fixtures/mini.md", "rb") as f:
        resp = client.post(
            "/generate/async",
            files={"file": ("mini.md", f, "text/markdown")},
        )
    task_id = resp.json()["task_id"]
    status_resp = client.get(f"/tasks/{task_id}")
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] in ("pending", "running", "done")


def test_task_not_found(client):
    resp = client.get("/tasks/nonexistent-task-id")
    assert resp.status_code == 404


# ---- /tasks/{task_id}/download ----

def test_task_download_done(client, tmp_path):
    from api import TaskState, _tasks

    task_id = "test-done-task"
    pptx_path = tmp_path / "output.pptx"
    pptx_path.write_bytes(b"FAKE_PPTX")

    task = TaskState(task_id=task_id, output_dir=str(tmp_path))
    task.status = "done"
    task.output_path = str(pptx_path)
    _tasks[task_id] = task

    resp = client.get(f"/tasks/{task_id}/download")
    assert resp.status_code == 200
    assert "presentation" in resp.headers.get("content-disposition", "")
    assert resp.content == b"FAKE_PPTX"

    del _tasks[task_id]


def test_task_download_not_ready(client, tmp_path):
    from api import TaskState, _tasks

    task_id = "test-running-task"
    task = TaskState(task_id=task_id, output_dir=str(tmp_path))
    task.status = "running"
    _tasks[task_id] = task

    resp = client.get(f"/tasks/{task_id}/download")
    assert resp.status_code == 409

    del _tasks[task_id]


# ---- /generate/sync ----

def test_sync_generate_returns_pptx(client, mock_generate):
    with open("tests/fixtures/mini.md", "rb") as f:
        resp = client.post(
            "/generate/sync",
            files={"file": ("mini.md", f, "text/markdown")},
        )
    assert resp.status_code == 200
    assert "presentation" in resp.headers.get("content-disposition", "")
    assert len(resp.content) > 0


def test_sync_file_too_large(client):
    large_content = b"# test\n" + b"x" * (1 * 1024 * 1024 + 1)  # 超过 1MB
    resp = client.post(
        "/generate/sync",
        files={"file": ("big.md", large_content, "text/markdown")},
    )
    assert resp.status_code == 413


def test_async_file_too_large(client):
    large_content = b"# test\n" + b"x" * (1 * 1024 * 1024 + 1)
    resp = client.post(
        "/generate/async",
        files={"file": ("big.md", large_content, "text/markdown")},
    )
    assert resp.status_code == 413


def test_sync_invalid_file_rejected(client):
    resp = client.post(
        "/generate/sync",
        files={"file": ("test.txt", b"hello", "text/plain")},
    )
    assert resp.status_code == 422


# ---- /tasks/batch ----

def test_batch_query_happy_path(client):
    """批量查询存在的单个 task,返回完整字段"""
    from api import TaskState, _tasks

    task_id = "test-batch-happy-1"
    task = TaskState(task_id=task_id, output_dir="/tmp/batch-happy-1")
    task.status = "done"
    task.output_path = "/tmp/batch-happy-1/output.pptx"
    _tasks[task_id] = task

    try:
        resp = client.post("/tasks/batch", json={"task_ids": [task_id]})
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["tasks"]) == 1
        item = data["tasks"][0]
        assert item["task_id"] == task_id
        assert item["status"] == "done"
        assert item["output_path"] == "/tmp/batch-happy-1/output.pptx"
        assert item["error"] is None
        assert item["created_at"] is not None
    finally:
        _tasks.pop(task_id, None)


def test_batch_query_mixed_found_and_not_found(client):
    """混合存在与不存在的 task_id,not_found 条目也返回且顺序保持"""
    from api import TaskState, _tasks

    task_id = "test-batch-mixed-exists"
    task = TaskState(task_id=task_id, output_dir="/tmp/batch-mixed")
    task.status = "running"
    _tasks[task_id] = task

    try:
        resp = client.post("/tasks/batch", json={
            "task_ids": [task_id, "nonexistent-xyz", task_id]
        })
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["tasks"]) == 3

        # 顺序保持:位置 0 = 存在,位置 1 = not_found,位置 2 = 重复存在
        assert data["tasks"][0]["task_id"] == task_id
        assert data["tasks"][0]["status"] == "running"

        assert data["tasks"][1]["task_id"] == "nonexistent-xyz"
        assert data["tasks"][1]["status"] == "not_found"
        assert data["tasks"][1]["created_at"] is None
        assert data["tasks"][1]["completed_at"] is None
        assert data["tasks"][1]["output_path"] is None
        assert data["tasks"][1]["error"] is None

        # 重复 id 保留
        assert data["tasks"][2]["task_id"] == task_id
        assert data["tasks"][2]["status"] == "running"
    finally:
        _tasks.pop(task_id, None)


def test_batch_query_all_not_found(client):
    """全部 task_id 不存在,HTTP 200 且全部标记为 not_found"""
    resp = client.post("/tasks/batch", json={
        "task_ids": ["ghost-1", "ghost-2", "ghost-3"]
    })
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["tasks"]) == 3
    for item in data["tasks"]:
        assert item["status"] == "not_found"
        assert item["created_at"] is None
        assert item["output_path"] is None


def test_batch_query_empty_list_returns_422(client):
    """task_ids 为空数组返回 422"""
    resp = client.post("/tasks/batch", json={"task_ids": []})
    assert resp.status_code == 422
    assert "task_ids" in resp.json()["detail"]


def test_batch_query_over_limit_returns_422(client):
    """task_ids 超过 500 个返回 422"""
    task_ids = [f"over-limit-id-{i}" for i in range(501)]
    resp = client.post("/tasks/batch", json={"task_ids": task_ids})
    assert resp.status_code == 422
    assert "500" in resp.json()["detail"]


def test_batch_query_exactly_max_size_passes(client):
    """task_ids 恰好 500 个时通过,全部 not_found"""
    task_ids = [f"max-id-{i}" for i in range(500)]
    resp = client.post("/tasks/batch", json={"task_ids": task_ids})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["tasks"]) == 500
    assert data["tasks"][0]["status"] == "not_found"
    assert data["tasks"][-1]["status"] == "not_found"


# ---- /tasks/zip ----

def test_tasks_zip_packages_done_tasks(client, tmp_path):
    import io
    import zipfile
    from api import TaskState, _tasks
    _tasks.clear()
    for tid in ("t1", "t2"):
        d = tmp_path / tid
        d.mkdir()
        pptx = d / "output.pptx"
        pptx.write_bytes(f"PPTX-{tid}".encode())
        t = TaskState(task_id=tid, output_dir=str(d))
        t.status = "done"
        t.output_path = str(pptx)
        _tasks[tid] = t
    running = TaskState(task_id="t3", output_dir=str(tmp_path / "t3"))
    running.status = "running"
    _tasks["t3"] = running

    resp = client.post("/tasks/zip", json={
        "task_ids": ["t1", "t2", "t3"],
        "names": ["第1章", "第2章", "第3章"],
    })
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = zf.namelist()
    assert len(names) == 2  # t3 未完成被跳过
    assert "第1章.pptx" in names
    assert zf.read("第1章.pptx") == b"PPTX-t1"
    _tasks.clear()


def test_tasks_zip_no_done_returns_404(client):
    from api import _tasks
    _tasks.clear()
    resp = client.post("/tasks/zip", json={"task_ids": ["nope"]})
    assert resp.status_code == 404
    _tasks.clear()
