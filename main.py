"""Lite Presenter — 精简版 DeepPresenter 入口脚本"""

import argparse
import asyncio
import shutil
import sys
from pathlib import Path

import yaml

from adapters import ModelAdapter, get_adapter
from agent import Agent
from llm import LLM
from log import info, set_logger
from orchestrator import Orchestrator
from tools import (
    convert_html_to_pptx,
    finalize,
    inspect_slide,
    list_directory,
    read_file,
    thinking,
    write_file,
)


def _build_sub_llm(
    sub_cfg: dict,
    main_cfg: dict,
    main_adapter: ModelAdapter,
    thinking: bool = False,
) -> tuple[LLM, ModelAdapter]:
    """从 sub_cfg 构建独立的 LLM + adapter。
    base_url / api_key 未填写时继承主模型配置。
    """
    merged = {
        "base_url": main_cfg.get("base_url"),
        "api_key": main_cfg.get("api_key"),
    }
    merged.update(sub_cfg)
    adapter_name = merged.pop("adapter", None)
    adapter = get_adapter(adapter_name) if adapter_name else main_adapter
    extra_kwargs = adapter.client_kwargs()
    if extra_kwargs:
        existing = merged.get("client_kwargs", {})
        existing.update(extra_kwargs)
        merged["client_kwargs"] = existing
    if thinking:
        sp = merged.setdefault("sampling_parameters", {})
        sp.setdefault("extra_body", {})["thinking"] = {"type": "enabled"}
    return LLM(**merged), adapter


async def generate(
    markdown_file: str,
    output_dir: str,
    config_file: str = "config.yaml",
    language: str = "zh",
    aspect_ratio: str = "16:9",
    prompt: str = "请根据文稿内容制作幻灯片",
    mode: str = "parallel",
    concurrency: int = 40,
    max_retries: int = 3,
    fix_history: bool = True,
):
    # 1. 加载配置
    config_path = Path(config_file)
    if not config_path.exists():
        print(f"配置文件不存在: {config_file}")
        sys.exit(1)
    with open(config_path, encoding="utf-8") as f:
        config_data = yaml.safe_load(f)

    # 适配器（通过 config.yaml 中的 adapter 字段选择）
    adapter_name = config_data.pop("adapter", "default")
    adapter = get_adapter(adapter_name)

    # 提取全局参数（非 LLM 字段）
    context_window = config_data.pop("context_window", 200000)
    context_folding = config_data.pop("context_folding", True)
    max_context_folds = config_data.pop("max_context_folds", 5)
    thinking = config_data.pop("thinking", False)

    # 提取 text_model / vision_model 子配置（在主 LLM 构建前 pop，避免干扰）
    text_model_cfg = config_data.pop("text_model", None)
    vision_model_cfg = config_data.pop("vision_model", None)
    diagnose_model_cfg = config_data.pop("diagnose_model", None)
    fix_model_cfg = config_data.pop("fix_model", None)

    # 将适配器的 client_kwargs 合并进 LLM 配置
    llm_config = config_data.get("design_agent", config_data)
    extra_kwargs = adapter.client_kwargs()
    if extra_kwargs:
        existing = llm_config.get("client_kwargs", {})
        existing.update(extra_kwargs)
        llm_config["client_kwargs"] = existing

    # 将 thinking 开关注入 sampling_parameters
    if thinking:
        sp = llm_config.setdefault("sampling_parameters", {})
        sp.setdefault("extra_body", {})["thinking"] = {"type": "enabled"}

    llm = LLM(**llm_config)

    # 构建可选的文本模型 / 视觉模型（不配置则运行时 fallback 到主模型）
    main_base = {"base_url": llm_config.get("base_url"), "api_key": llm_config.get("api_key")}
    llm_text, adapter_text = _build_sub_llm(text_model_cfg, main_base, adapter, thinking) if text_model_cfg else (None, None)
    llm_vision, adapter_vision = _build_sub_llm(vision_model_cfg, main_base, adapter, thinking) if vision_model_cfg else (None, None)
    llm_diagnose, adapter_diagnose = _build_sub_llm(diagnose_model_cfg, main_base, adapter) if diagnose_model_cfg else (None, None)
    llm_fix, adapter_fix = _build_sub_llm(fix_model_cfg, main_base, adapter) if fix_model_cfg else (None, None)

    # 2. 创建工作目录
    workspace = Path(output_dir).absolute()
    workspace.mkdir(parents=True, exist_ok=True)
    import logging
    if "lite-presenter" not in logging.Logger.manager.loggerDict:
        set_logger("lite-presenter", workspace / ".history" / "lite-presenter.log")

    # 复制 markdown 文件到 workspace
    md_source = Path(markdown_file).absolute()
    if not md_source.exists():
        print(f"Markdown 文件不存在: {markdown_file}")
        sys.exit(1)
    md_dest = workspace / md_source.name
    if md_source != md_dest:
        shutil.copy2(md_source, md_dest)

    # 同时复制 markdown 同目录下的图片资源
    md_parent = md_source.parent
    for ext in ("*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "*.webp", "*.bmp"):
        for img in md_parent.glob(ext):
            dest_img = workspace / img.name
            if not dest_img.exists():
                shutil.copy2(img, dest_img)

    # 也复制子目录中的图片（如 images/ 目录）
    for subdir in md_parent.iterdir():
        if subdir.is_dir() and subdir.name not in (".history", "slides", "__pycache__"):
            dest_subdir = workspace / subdir.name
            if not dest_subdir.exists():
                shutil.copytree(subdir, dest_subdir)

    info(f"工作目录: {workspace}")
    info(f"文稿文件: {md_dest}")

    # 3. 构建 prompt（注入 aspect_ratio）
    full_prompt = prompt
    if aspect_ratio not in prompt:
        full_prompt += f"\nAspect Ratio: {aspect_ratio}"

    # 4. 根据 mode 选择执行路径
    if mode == "parallel":
        info("运行模式: parallel（两阶段并行）")
        orchestrator = Orchestrator(
            llm=llm,
            workspace=workspace,
            language=language,
            adapter=adapter,
            aspect_ratio=aspect_ratio,
            max_concurrent=concurrency,
            max_retries=max_retries,
            fix_history=fix_history,
            llm_text=llm_text,
            llm_vision=llm_vision,
            adapter_text=adapter_text,
            adapter_vision=adapter_vision,
            llm_diagnose=llm_diagnose,
            adapter_diagnose=adapter_diagnose,
            llm_fix=llm_fix,
            adapter_fix=adapter_fix,
        )
        slides_dir_str = await orchestrator.run(str(md_dest), full_prompt)
        info(f"设计完成: {slides_dir_str}")
        cost = orchestrator.cost

        # 将 HTML slides 合并为 PPTX
        slides_dir = Path(slides_dir_str)
        if slides_dir.exists() and list(slides_dir.glob("slide_*.html")):
            output_pptx = workspace / "output.pptx"
            info(f"正在转换为 PPTX: {output_pptx}")
            await convert_html_to_pptx(
                slides_dir, output_pptx, aspect_ratio=aspect_ratio, soft_parsing=True
            )
            info(f"PPTX 输出: {output_pptx}")
        else:
            info("未找到 slides 目录或 HTML 文件，跳过 PPTX 转换")

        info(f"Token 消耗: {cost}")
        info(f"输出目录: {workspace}")

    else:
        info("运行模式: react（ReAct 循环）")
        # 创建 Agent
        agent = Agent(
            llm=llm,
            workspace=workspace,
            language=language,
            context_window=context_window,
            adapter=adapter,
            context_folding=context_folding,
            max_context_folds=max_context_folds,
        )

        # 注册本地工具
        agent.register_tool(read_file)
        agent.register_tool(write_file)
        agent.register_tool(list_directory)
        agent.register_tool(thinking)
        agent.register_tool(inspect_slide)
        agent.register_tool(finalize)

        # 运行设计循环
        info("开始幻灯片设计...")
        result = await agent.design_loop(
            markdown_file=str(md_dest),
            prompt=full_prompt,
        )
        info(f"设计完成: {result}")

        # 将 HTML slides 合并为 PPTX
        slides_dir = workspace / "slides"
        if slides_dir.exists() and list(slides_dir.glob("slide_*.html")):
            output_pptx = workspace / "output.pptx"
            info(f"正在转换为 PPTX: {output_pptx}")
            await convert_html_to_pptx(
                slides_dir, output_pptx, aspect_ratio=aspect_ratio, soft_parsing=True
            )
            info(f"PPTX 输出: {output_pptx}")
        else:
            info("未找到 slides 目录或 HTML 文件，跳过 PPTX 转换")

        # 保存历史和统计
        agent.save_history()
        info(f"Token 消耗: {agent.cost}")
        info(f"输出目录: {workspace}")


def main():
    parser = argparse.ArgumentParser(
        description="Lite Presenter — 从 Markdown 生成 PPT",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--input", "-i",
        required=True,
        help="输入 Markdown 文件路径",
    )
    parser.add_argument(
        "--output", "-o",
        default="./output",
        help="输出目录路径 (默认: ./output)",
    )
    parser.add_argument(
        "--config", "-c",
        default=str(Path(__file__).parent / "config.yaml"),
        help="LLM 配置文件路径 (默认: config.yaml)",
    )
    parser.add_argument(
        "--language", "-l",
        default="zh",
        choices=["zh", "en"],
        help="语言 (默认: zh)",
    )
    parser.add_argument(
        "--aspect-ratio", "-a",
        default="16:9",
        choices=["16:9", "4:3", "A1", "A2", "A3", "A4"],
        help="幻灯片比例 (默认: 16:9)",
    )
    parser.add_argument(
        "--prompt", "-p",
        default="请根据文稿内容制作幻灯片",
        help="自定义提示语",
    )
    parser.add_argument(
        "--mode", "-m",
        default="parallel",
        choices=["parallel", "react"],
        help="生成模式: parallel(两阶段并行) 或 react(原 ReAct 循环) (默认: parallel)",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=40,
        help="parallel 模式的最大并发数 (默认: 40，自动取页数与该值的最小值)",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help="parallel 模式每页最大重试次数 (默认: 3)",
    )
    parser.add_argument(
        "--fix-history",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="重试时将历史失败记录传给 LLM，辅助修复（默认开启，--no-fix-history 关闭）",
    )

    args = parser.parse_args()
    asyncio.run(
        generate(
            markdown_file=args.input,
            output_dir=args.output,
            config_file=args.config,
            language=args.language,
            aspect_ratio=args.aspect_ratio,
            prompt=args.prompt,
            mode=args.mode,
            concurrency=args.concurrency,
            max_retries=args.max_retries,
            fix_history=args.fix_history,
        )
    )


if __name__ == "__main__":
    main()

