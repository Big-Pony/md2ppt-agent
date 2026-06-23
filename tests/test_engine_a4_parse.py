from engine_a4.parse import parse_pages

MD = """# 封面：面向对象
- 课程导论

---

## 三大特征
**要点列表：**
- 封装
- 继承
**讲师备注：**
- 课堂提问

---

## 示例代码
```python
class A: pass
```
"""


def test_parse_three_pages():
    pages = parse_pages(MD)
    assert len(pages) == 3


def test_first_page_strips_cover_prefix():
    pages = parse_pages(MD)
    assert pages[0]["title"] == "面向对象"


def test_bullets_and_notes_separated():
    pages = parse_pages(MD)
    assert pages[1]["bullets"] == ["封装", "继承"]
    assert "课堂提问" in pages[1]["notes"]


def test_code_extracted():
    pages = parse_pages(MD)
    assert pages[2]["code"] is not None and "class A" in pages[2]["code"]
