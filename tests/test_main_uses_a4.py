import asyncio
from pathlib import Path
import main as main_mod


def test_generate_invokes_a4(tmp_path, monkeypatch):
    md = tmp_path / "in.md"
    md.write_text("# 封面\n- 导论\n\n---\n\n## 正文\n- 甲\n", encoding="utf-8")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        'adapter: openai\n'
        'base_url: "https://example.invalid/v1"\n'
        'model: "qwen3.6-flash"\n'
        'api_key: "sk-test"\n'
        'context_window: 131072\n'
        'thinking: false\n',
        encoding="utf-8",
    )
    out_dir = tmp_path / "ws"
    called = {}

    async def fake_generate_a4(md_path, out_path, llm, *, concurrency=40, chat_fn=None):
        called["md"] = md_path
        called["out"] = out_path
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(b"PK\x03\x04fake")
        return {"pages": 2, "keys": ["cover", "ending"], "fallback": 0, "out": out_path}

    # generate() 内对 generate_a4 是延迟 import，patch 其源头模块
    import engine_a4.render as render_mod
    monkeypatch.setattr(render_mod, "generate_a4", fake_generate_a4)

    asyncio.run(main_mod.generate(
        markdown_file=str(md),
        output_dir=str(out_dir),
        config_file=str(cfg),
        aspect_ratio="4:3",     # 应被忽略
        mode="parallel",
    ))

    assert called, "generate_a4 未被调用"
    assert (out_dir / "output.pptx").exists()
