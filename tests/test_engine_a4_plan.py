import json
import pytest
from engine_a4 import plan
from engine_a4.templates import POOL_KEYS
from engine_a4 import slots


def _pages(n):
    pages = [{"title": "封面", "bullets": [], "notes": "", "code": None}]
    for i in range(n - 2):
        pages.append({"title": f"正文{i}", "bullets": ["甲", "乙", "丙"], "notes": "", "code": None})
    pages.append({"title": "谢谢", "bullets": [], "notes": "", "code": None})
    return pages


def test_assign_structural_cover_ending():
    st = plan.assign_structural(_pages(5))
    assert st[0] == "cover" and st[4] == "ending"


def test_assign_structural_toc_by_title():
    pages = _pages(5)
    pages[1] = {"title": "本章内容", "bullets": [], "notes": "", "code": None}
    assert plan.assign_structural(pages)[1] == "toc"


def test_map_unknown_uses_subpool():
    k = plan.map_unknown("data")
    assert slots.template_type(k) == "data"


def test_map_unknown_falls_back_vertical_list():
    assert plan.map_unknown(None) == "vertical_list"


def test_normalize_assigns_structural_and_clamps():
    pages = _pages(4)
    raw = [
        {"type": "list", "key": "kpi_cards", "title": "x", "items": [f"i{i}" for i in range(9)]},
        {"type": "list", "key": "vertical_list", "title": "正文0", "items": ["a", "b", "c"]},
        {"type": "list", "key": "agenda_list", "title": "正文1", "items": ["a", "b", "c"]},
        {"type": "list", "key": "icon_grid", "title": "谢谢", "items": []},
    ]
    out = plan.normalize_plan(raw, pages)
    assert out[0]["key"] == "cover" and out[3]["key"] == "ending"
    # 中间内容页保留所选 key，并按 SLOT_META clamp（这里第1页被结构页覆盖，验证第2页）
    assert out[1]["key"] in POOL_KEYS


def test_normalize_unknown_key_mapped():
    pages = _pages(3)
    raw = [
        {"type": "list", "key": "cover", "title": "封面", "items": []},
        {"type": "data", "key": "不存在的模板", "title": "正文0", "items": ["1", "2", "3"]},
        {"type": "list", "key": "ending", "title": "谢谢", "items": []},
    ]
    out = plan.normalize_plan(raw, pages)
    assert out[1]["key"] in POOL_KEYS


def test_normalize_no_triple():
    pages = _pages(6)
    raw = [{"type": "list", "key": "vertical_list", "title": p["title"], "items": ["a", "b", "c"]}
           for p in pages]
    out = plan.normalize_plan(raw, pages)
    keys = [o["key"] for o in out]
    # 中间正文页(1..4)不应出现连续3页同 key
    mids = keys[1:5]
    assert not any(mids[i] == mids[i+1] == mids[i+2] for i in range(len(mids) - 2))


@pytest.mark.asyncio
async def test_plan_deck_a4_with_fake_chat():
    pages = _pages(4)

    async def fake_chat(messages, llm):
        arr = [
            {"type": "list", "key": "vertical_list", "title": "封面", "items": []},
            {"type": "list", "key": "kpi_cards", "title": "正文0", "items": ["a", "b", "c"]},
            {"type": "process", "key": "numbered_steps", "title": "正文1", "items": ["s1", "s2", "s3"]},
            {"type": "list", "key": "agenda_list", "title": "谢谢", "items": []},
        ]
        return json.dumps(arr, ensure_ascii=False)

    out = await plan.plan_deck_a4(pages, llm=None, chat_fn=fake_chat)
    assert len(out) == 4
    assert out[0]["key"] == "cover" and out[-1]["key"] == "ending"
    assert all(set(o) >= {"key", "title", "items", "code"} for o in out)


@pytest.mark.asyncio
async def test_plan_deck_a4_bad_json_degrades():
    pages = _pages(3)

    async def fake_chat(messages, llm):
        return "不是JSON"

    out = await plan.plan_deck_a4(pages, llm=None, chat_fn=fake_chat)
    assert len(out) == 3
    assert out[0]["key"] == "cover" and out[-1]["key"] == "ending"
    assert out[1]["key"] in POOL_KEYS
