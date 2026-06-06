"""Lite Presenter — FastAPI HTTP 接口"""
from __future__ import annotations

import asyncio
import io
import os
import re
import zipfile
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import yaml
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from main import generate

# ============ 配置 ============

TASK_TTL_SECONDS = int(os.getenv("TASK_TTL_SECONDS", "86400"))   # 24 小时
CLEANUP_INTERVAL = int(os.getenv("CLEANUP_INTERVAL", "300"))     # 5 分钟
WORKSPACES_DIR = Path(os.getenv("WORKSPACES_DIR", "./workspaces"))
CONFIG_FILE = os.getenv("CONFIG_FILE", str(Path(__file__).parent / "config.yaml"))


# ============ 任务状态 ============

class TaskState(BaseModel):
    task_id: str
    output_dir: str
    status: Literal["pending", "running", "done", "failed"] = "pending"
    created_at: datetime = None
    completed_at: datetime | None = None
    output_path: str | None = None
    error: str | None = None

    def model_post_init(self, _):
        if self.created_at is None:
            self.created_at = datetime.now()


# in-memory 任务注册表
_tasks: dict[str, TaskState] = {}


# ============ 清理逻辑 ============

async def _cleanup_expired_tasks(ttl_seconds: int = TASK_TTL_SECONDS) -> None:
    """清理超过 TTL 的已完成/失败任务（TTL 从完成时刻起算）"""
    now = datetime.now()
    expired = [
        task_id
        for task_id, task in list(_tasks.items())
        if task.status in ("done", "failed")
        and task.completed_at is not None
        and (now - task.completed_at).total_seconds() > ttl_seconds
    ]
    for task_id in expired:
        task = _tasks.pop(task_id)
        output_dir = Path(task.output_dir)
        if output_dir.exists():
            shutil.rmtree(output_dir, ignore_errors=True)


async def _cleanup_loop() -> None:
    """后台定期清理循环"""
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL)
        await _cleanup_expired_tasks()


@asynccontextmanager
async def lifespan(app: FastAPI):
    WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
    task = asyncio.create_task(_cleanup_loop())
    yield
    task.cancel()


# ============ FastAPI 应用 ============

app = FastAPI(title="Lite Presenter API", lifespan=lifespan)


# ============ 接口响应模型 ============

class TaskResponse(BaseModel):
    task_id: str
    status: str


class HealthResponse(BaseModel):
    status: str


# ============ 工具函数 ============

def _validate_md_file(file: UploadFile) -> None:
    """校验上传文件必须是 .md"""
    if not (file.filename or "").endswith(".md"):
        raise HTTPException(status_code=422, detail="只接受 .md 文件")


async def _save_upload(file: UploadFile, output_dir: Path) -> Path:
    """将上传文件保存到目标路径，清理文件名防止路径遍历，限制大小 1MB"""
    MAX_SIZE = 1 * 1024 * 1024  # 1MB
    safe_name = Path(file.filename or "upload.md").name
    dest = output_dir / safe_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    content = await file.read()
    if len(content) > MAX_SIZE:
        raise HTTPException(status_code=413, detail=f"文件过大，最大允许 1MB，当前 {len(content)} 字节")
    dest.write_bytes(content)
    return dest


_VALID_LANGUAGES = {"zh", "en"}
_VALID_ASPECT_RATIOS = {"16:9", "4:3", "A1", "A2", "A3", "A4"}
_VALID_MODES = {"parallel", "react"}


def _validate_params(language: str, aspect_ratio: str, mode: str, concurrency: int, max_retries: int) -> None:
    if language not in _VALID_LANGUAGES:
        raise HTTPException(status_code=422, detail=f"language 必须是 {_VALID_LANGUAGES}")
    if aspect_ratio not in _VALID_ASPECT_RATIOS:
        raise HTTPException(status_code=422, detail=f"aspect_ratio 必须是 {_VALID_ASPECT_RATIOS}")
    if mode not in _VALID_MODES:
        raise HTTPException(status_code=422, detail=f"mode 必须是 {_VALID_MODES}")
    if not (1 <= concurrency <= 40):
        raise HTTPException(status_code=422, detail="concurrency 必须在 1-40 之间")
    if not (0 <= max_retries <= 10):
        raise HTTPException(status_code=422, detail="max_retries 必须在 0-10 之间")


# ============ 路由 ============

@app.get("/health", response_model=HealthResponse)
async def health():
    return {"status": "ok"}


@app.post("/generate/async", response_model=TaskResponse, status_code=202)
async def generate_async(
    file: UploadFile = File(...),
    prompt: str = Form("请根据文稿内容制作幻灯片"),
    language: str = Form("zh"),
    aspect_ratio: str = Form("16:9"),
    mode: str = Form("parallel"),
    concurrency: int = Form(40),
    max_retries: int = Form(3),
    fix_history: bool = Form(True),
):
    _validate_md_file(file)
    _validate_params(language, aspect_ratio, mode, concurrency, max_retries)

    task_id = str(uuid.uuid4())
    output_dir = WORKSPACES_DIR / task_id
    output_dir.mkdir(parents=True, exist_ok=True)

    md_path = await _save_upload(file, output_dir)

    task = TaskState(task_id=task_id, output_dir=str(output_dir))
    _tasks[task_id] = task

    async def _run():
        task.status = "running"
        try:
            await generate(
                markdown_file=str(md_path),
                output_dir=str(output_dir),
                config_file=CONFIG_FILE,
                language=language,
                aspect_ratio=aspect_ratio,
                prompt=prompt,
                mode=mode,
                concurrency=concurrency,
                max_retries=max_retries,
                fix_history=fix_history,
            )
            output_pptx = output_dir / "output.pptx"
            task.output_path = str(output_pptx) if output_pptx.exists() else None
            task.status = "done"
            task.completed_at = datetime.now()
        except Exception as e:
            task.status = "failed"
            task.error = str(e)
            task.completed_at = datetime.now()

    asyncio.create_task(_run())
    return TaskResponse(task_id=task_id, status=task.status)


@app.post("/generate/sync")
async def generate_sync(
    file: UploadFile = File(...),
    prompt: str = Form("请根据文稿内容制作幻灯片"),
    language: str = Form("zh"),
    aspect_ratio: str = Form("16:9"),
    mode: str = Form("parallel"),
    concurrency: int = Form(40),
    max_retries: int = Form(3),
    fix_history: bool = Form(True),
):
    _validate_md_file(file)
    _validate_params(language, aspect_ratio, mode, concurrency, max_retries)

    task_id = str(uuid.uuid4())
    output_dir = WORKSPACES_DIR / task_id
    output_dir.mkdir(parents=True, exist_ok=True)

    md_path = await _save_upload(file, output_dir)

    # 注册任务（同步完成后也纳入 TTL 管理）
    task = TaskState(task_id=task_id, output_dir=str(output_dir))
    _tasks[task_id] = task
    task.status = "running"

    try:
        await generate(
            markdown_file=str(md_path),
            output_dir=str(output_dir),
            config_file=CONFIG_FILE,
            language=language,
            aspect_ratio=aspect_ratio,
            prompt=prompt,
            mode=mode,
            concurrency=concurrency,
            max_retries=max_retries,
            fix_history=fix_history,
        )
        output_pptx = output_dir / "output.pptx"
        if not output_pptx.exists():
            raise RuntimeError("PPTX 文件未生成")
        task.status = "done"
        task.output_path = str(output_pptx)
        task.completed_at = datetime.now()
        return FileResponse(
            path=str(output_pptx),
            media_type="application/octet-stream",
            filename="presentation.pptx",
        )
    except Exception as e:
        task.status = "failed"
        task.error = str(e)
        task.completed_at = datetime.now()
        raise HTTPException(status_code=500, detail=str(e))


class TextGenerateRequest(BaseModel):
    content: str
    prompt: str = "请根据文稿内容制作幻灯片"
    language: str = "zh"
    aspect_ratio: str = "16:9"
    mode: str = "parallel"
    concurrency: int = 40
    max_retries: int = 3
    fix_history: bool = True


_RE_THINK_BLOCK = re.compile(r"<think>[\s\S]*?</think>\s*")


def _clean_content(raw: str) -> str:
    """剥离上游 LLM 可能残留的 <think>...</think> 推理块"""
    return _RE_THINK_BLOCK.sub("", raw)


@app.post("/generate/text/async", response_model=TaskResponse, status_code=202)
async def generate_text_async(req: TextGenerateRequest):
    _validate_params(req.language, req.aspect_ratio, req.mode, req.concurrency, req.max_retries)

    task_id = str(uuid.uuid4())
    output_dir = WORKSPACES_DIR / task_id
    output_dir.mkdir(parents=True, exist_ok=True)

    md_path = output_dir / "input.md"
    md_path.write_text(_clean_content(req.content), encoding="utf-8")

    task = TaskState(task_id=task_id, output_dir=str(output_dir))
    _tasks[task_id] = task

    async def _run():
        task.status = "running"
        try:
            await generate(
                markdown_file=str(md_path),
                output_dir=str(output_dir),
                config_file=CONFIG_FILE,
                language=req.language,
                aspect_ratio=req.aspect_ratio,
                prompt=req.prompt,
                mode=req.mode,
                concurrency=req.concurrency,
                max_retries=req.max_retries,
                fix_history=req.fix_history,
            )
            output_pptx = output_dir / "output.pptx"
            task.output_path = str(output_pptx) if output_pptx.exists() else None
            task.status = "done"
            task.completed_at = datetime.now()
        except Exception as e:
            task.status = "failed"
            task.error = str(e)
            task.completed_at = datetime.now()

    asyncio.create_task(_run())
    return TaskResponse(task_id=task_id, status=task.status)


@app.post("/generate/text/sync")
async def generate_text_sync(req: TextGenerateRequest):
    _validate_params(req.language, req.aspect_ratio, req.mode, req.concurrency, req.max_retries)

    task_id = str(uuid.uuid4())
    output_dir = WORKSPACES_DIR / task_id
    output_dir.mkdir(parents=True, exist_ok=True)

    md_path = output_dir / "input.md"
    md_path.write_text(_clean_content(req.content), encoding="utf-8")

    task = TaskState(task_id=task_id, output_dir=str(output_dir))
    _tasks[task_id] = task
    task.status = "running"

    try:
        await generate(
            markdown_file=str(md_path),
            output_dir=str(output_dir),
            config_file=CONFIG_FILE,
            language=req.language,
            aspect_ratio=req.aspect_ratio,
            prompt=req.prompt,
            mode=req.mode,
            concurrency=req.concurrency,
            max_retries=req.max_retries,
            fix_history=req.fix_history,
        )
        output_pptx = output_dir / "output.pptx"
        if not output_pptx.exists():
            raise RuntimeError("PPTX 文件未生成")
        task.status = "done"
        task.output_path = str(output_pptx)
        task.completed_at = datetime.now()
        return FileResponse(
            path=str(output_pptx),
            media_type="application/octet-stream",
            filename="presentation.pptx",
        )
    except Exception as e:
        task.status = "failed"
        task.error = str(e)
        task.completed_at = datetime.now()
        raise HTTPException(status_code=500, detail=str(e))


class TaskDetailResponse(BaseModel):
    task_id: str
    status: str
    created_at: datetime
    completed_at: datetime | None = None
    output_path: str | None = None
    error: str | None = None


# ============ 批量查询 ============

MAX_BATCH_SIZE = 500


class BatchTaskQueryRequest(BaseModel):
    task_ids: list[str]


class BatchTaskItem(BaseModel):
    task_id: str
    status: str  # pending|running|done|failed|not_found
    created_at: datetime | None = None
    completed_at: datetime | None = None
    output_path: str | None = None
    error: str | None = None


class BatchTaskResponse(BaseModel):
    tasks: list[BatchTaskItem]


@app.post("/tasks/batch", response_model=BatchTaskResponse)
async def get_tasks_batch(req: BatchTaskQueryRequest):
    if not req.task_ids:
        raise HTTPException(status_code=422, detail="task_ids 不能为空")
    if len(req.task_ids) > MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=422,
            detail=f"单次最多查询 {MAX_BATCH_SIZE} 个任务,当前 {len(req.task_ids)}",
        )

    items: list[BatchTaskItem] = []
    for task_id in req.task_ids:
        task = _tasks.get(task_id)
        if task is None:
            items.append(BatchTaskItem(task_id=task_id, status="not_found"))
        else:
            items.append(BatchTaskItem(
                task_id=task.task_id,
                status=task.status,
                created_at=task.created_at,
                completed_at=task.completed_at,
                output_path=task.output_path,
                error=task.error,
            ))
    return BatchTaskResponse(tasks=items)


@app.get("/tasks/{task_id}", response_model=TaskDetailResponse)
async def get_task(task_id: str):
    task = _tasks.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务 {task_id} 不存在")
    return task


@app.get("/tasks/{task_id}/download")
async def download_task(task_id: str):
    task = _tasks.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务 {task_id} 不存在")
    if task.status != "done":
        raise HTTPException(status_code=409, detail=f"任务尚未完成，当前状态: {task.status}")
    if not task.output_path or not Path(task.output_path).exists():
        raise HTTPException(status_code=404, detail="PPTX 文件不存在或已被清理")
    return FileResponse(
        path=task.output_path,
        media_type="application/octet-stream",
        filename=f"presentation_{task_id[:8]}.pptx",
    )


# ============ 批量打包下载 ============

_RE_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _safe_zip_name(name: str) -> str:
    """清理 zip 内文件名中的非法字符，限长 80"""
    cleaned = _RE_UNSAFE_NAME.sub("_", name).strip()
    return (cleaned[:80] or "slide")


class ZipRequest(BaseModel):
    task_ids: list[str]
    names: list[str] | None = None  # 可选，与 task_ids 对齐的文件名（不含 .pptx）


@app.post("/tasks/zip")
async def download_tasks_zip(req: ZipRequest):
    if not req.task_ids:
        raise HTTPException(status_code=422, detail="task_ids 不能为空")
    if req.names is not None and len(req.names) != len(req.task_ids):
        raise HTTPException(status_code=422, detail="names 长度必须与 task_ids 一致")

    buf = io.BytesIO()
    used: set[str] = set()
    included = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, task_id in enumerate(req.task_ids):
            task = _tasks.get(task_id)
            if task is None or task.status != "done" or not task.output_path:
                continue
            path = Path(task.output_path)
            if not path.exists():
                continue
            if req.names and req.names[idx].strip():
                base = _safe_zip_name(req.names[idx])
            else:
                base = f"{idx + 1:02d}_{task_id[:8]}"
            arcname = f"{base}.pptx"
            n = 1
            while arcname in used:
                arcname = f"{base}_{n}.pptx"
                n += 1
            used.add(arcname)
            zf.write(str(path), arcname=arcname)
            included += 1

    if included == 0:
        raise HTTPException(status_code=404, detail="没有可打包的已完成任务")

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="courseware.zip"'},
    )
