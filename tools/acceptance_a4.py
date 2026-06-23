"""A4 验收：解 pptx，按 <a:t> 文本判空白、<p:pic> 判整页栅格化；结构页豁免字数阈值。"""
from __future__ import annotations
import argparse, json, zipfile, re
from pathlib import Path

MIN_CHARS = 30
_STRUCT_KINDS = {"cover", "toc", "chapter", "ending"}
_T = re.compile(r"<a:t>(.*?)</a:t>", re.S)
_PIC = re.compile(r"<p:pic\b")


def audit(pptx_path: str, expect_pages: int | None = None) -> dict:
    p = Path(pptx_path)
    keys_path = p.with_suffix(".keys.json")
    keys = json.loads(keys_path.read_text(encoding="utf-8")) if keys_path.exists() else []
    per, blank = [], 0
    with zipfile.ZipFile(p) as z:
        slide_names = sorted(n for n in z.namelist()
                             if re.match(r"ppt/slides/slide\d+\.xml$", n))
        for i, name in enumerate(slide_names):
            xml = z.read(name).decode("utf-8", "ignore")
            chars = sum(len(t) for t in _T.findall(xml))
            pics = len(_PIC.findall(xml))
            kind = keys[i] if i < len(keys) else ""
            struct = kind in _STRUCT_KINDS
            is_blank = (not struct and chars < MIN_CHARS) or pics > 0
            blank += 1 if is_blank else 0
            per.append({"i": i + 1, "key": kind, "chars": chars,
                        "pics": pics, "struct": struct, "blank": is_blank})
    pages = len(per)
    pagecount_ok = (expect_pages is None) or (pages == expect_pages)
    return {"slides": pages, "per_slide": per, "blank": blank,
            "pagecount_ok": pagecount_ok, "ok": blank == 0 and pagecount_ok}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pptx")
    ap.add_argument("--expect", type=int, default=None)
    args = ap.parse_args(argv)
    rep = audit(args.pptx, args.expect)
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
