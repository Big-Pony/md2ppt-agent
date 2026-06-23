from engine_a4 import slots
from engine_a4.templates import POOL_KEYS


def test_meta_covers_all_pool_keys():
    assert set(slots.SLOT_META) == set(POOL_KEYS)


def test_template_type_lookup():
    assert slots.template_type("numbered_steps") == "process"
    assert slots.template_type("kpi_cards") == "list"


def test_subpool_returns_keys_of_type():
    data = slots.subpool("data")
    assert "bar_chart" in data and "radar_chart" in data
    assert all(slots.template_type(k) == "data" for k in data)


def test_subpool_unknown_type_empty():
    assert slots.subpool("不存在") == []


def test_shape_items_truncates_count():
    items = [f"第{i}条" for i in range(10)]
    out = slots.shape_items("kpi_cards", items)   # max 4
    assert len(out) == 4


def test_shape_items_truncates_chars():
    long = "甲" * 50
    out = slots.shape_items("line_chart", [long])  # char_budget 14
    assert len(out[0]) == 14


def test_shape_items_unknown_key_passthrough():
    items = ["a", "b"]
    assert slots.shape_items("不存在", items) == items
