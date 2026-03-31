"""两阶段并行幻灯片编排器"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Literal

import yaml
from jinja2 import Template
from jinja2.runtime import StrictUndefined

from adapters import ModelAdapter
from llm import LLM, get_json_from_response
from log import info, warning
from tools import convert_html_to_pptx, pre_validate_html, render_mermaid_in_html, validate_slide_visual
from typings import Cost, DesignPlan, DiagnosisReport, RoleConfig, SlideOutline, SlideResult

# body 尺寸映射（与 Design.yaml system prompt 及 html2pptx 保持一致）
_BODY_SIZE_MAP = {
    "16:9": "1280x720",
    "4:3": "960x720",
    "A1": "2244x3178",
    "A2": "1587x2244",
    "A3": "1122x1587",
    "A4": "794x1123",
}

# 必需的 CSS 变量及其默认值
_REQUIRED_CSS_VARS = {
    "--c-bg": "#f5f7fa",
    "--c-primary": "#1e3a5f",
    "--c-secondary": "#4a6fa5",
    "--c-accent": "#e07a5f",
    "--c-text": "#2d3748",
    "--c-text-muted": "#718096",
    "--f-title": "'Arial', sans-serif",
    "--f-body": "'Arial', sans-serif",
    "--sp-xs": "8px",
    "--sp-sm": "14px",
    "--sp-md": "22px",
    "--sp-lg": "36px",
    "--sp-xl": "52px",
    "--fs-xs": "13px",
    "--fs-sm": "16px",
    "--fs-md": "18px",
    "--fs-lg": "22px",
    "--fs-xl": "32px",
    "--fs-2xl": "44px",
    "--radius": "6px",
    "--shadow": "0 2px 8px rgba(0,0,0,.15)",
    "--layout-padding": "48px 60px",
    "--title-fs": "var(--fs-xl)",
    "--title-mb": "var(--sp-md)",
}


class Orchestrator:
    """两阶段幻灯片生成编排器。

    Phase 1: 单次 LLM 调用 → DesignPlan（页数/版式/配色/字体）
    Phase 2: asyncio.Semaphore 控制并发，并行生成每页 HTML
    """

    def __init__(
        self,
        llm: LLM,
        workspace: Path,
        language: str,
        adapter: ModelAdapter,
        aspect_ratio: str = "16:9",
        max_concurrent: int = 40,
        max_retries: int = 3,
        fix_history: bool = True,
        llm_text: LLM | None = None,
        llm_vision: LLM | None = None,
        adapter_text: ModelAdapter | None = None,
        adapter_vision: ModelAdapter | None = None,
        llm_diagnose: LLM | None = None,
        adapter_diagnose: ModelAdapter | None = None,
        llm_fix: LLM | None = None,
        adapter_fix: ModelAdapter | None = None,
        config_file: str | None = None,
    ):
        self.llm = llm
        self.workspace = workspace
        self.language = language
        self.adapter = adapter
        self.aspect_ratio = aspect_ratio
        self.max_concurrent = max_concurrent
        self.max_retries = max_retries
        self.fix_history = fix_history
        # 路由用的模型：未配置则 fallback 到主模型
        self._llm_text = llm_text or llm
        self._llm_vision = llm_vision or llm
        self._adapter_text = adapter_text or adapter
        self._adapter_vision = adapter_vision or adapter
        self._llm_diagnose = llm_diagnose
        self._adapter_diagnose = adapter_diagnose
        self._llm_fix = llm_fix or self._llm_text
        self._adapter_fix = adapter_fix or self._adapter_text
        self.cost = Cost()
        self._playwright = None  # 生命周期由 generate_all 管理
        self._mermaid_map: dict[str, str] = {}  # mermaid_id → code

        # 加载 Design.yaml
        config_path = Path(config_file) if config_file else Path(__file__).parent / "Design.yaml"
        if not config_path.exists():
            raise FileNotFoundError(f"Design.yaml not found at: {config_path}")
        with open(config_path, encoding="utf-8") as f:
            config_data = yaml.safe_load(f)
        self.role_config = RoleConfig(**config_data)

        if self.role_config.planning_system is None:
            raise ValueError("Design.yaml 缺少 planning_system 字段，请更新配置")
        if self.role_config.slide_system is None:
            raise ValueError("Design.yaml 缺少 slide_system 字段，请更新配置")

        lang = self.language if self.language in self.role_config.planning_system else "zh"
        self._planning_system = self.role_config.planning_system[lang]
        self._slide_system_tpl = Template(
            self.role_config.slide_system[lang], undefined=StrictUndefined
        )
        self._planning_instruction_tpl = Template(
            self.role_config.planning_instruction or "", undefined=StrictUndefined
        )
        self._slide_instruction_tpl = Template(
            self.role_config.slide_instruction or "", undefined=StrictUndefined
        )
        self._slide_fix_instruction_tpl = Template(
            self.role_config.slide_fix_instruction or "", undefined=StrictUndefined
        )
        self._slide_diagnose_instruction_tpl = Template(
            self.role_config.slide_diagnose_instruction or "", undefined=StrictUndefined
        )

    async def run(self, markdown_file: str, prompt: str) -> str:
        """主入口：规划 → 并行生成 → 返回 slides 目录路径"""
        md_path = Path(markdown_file)
        markdown_content = md_path.read_text(encoding="utf-8")

        image_list = self._discover_images(markdown_content)
        info(f"[Orchestrator] 发现图片: {image_list or '无'}")

        mermaid_blocks = self._extract_mermaid_blocks(markdown_content)
        self._mermaid_map = {m["id"]: m["code"] for m in mermaid_blocks}
        if mermaid_blocks:
            info(f"[Orchestrator] 发现 Mermaid 图表: {len(mermaid_blocks)} 个")

        # Phase 1: 规划
        info("[Orchestrator] Phase 1: 开始规划...")
        model_parts = [f"文本模型: {self._llm_text.model_name}"]
        if self._llm_diagnose:
            model_parts.append(f"诊断模型: {self._llm_diagnose.model_name}")
        elif self._llm_vision is not self.llm:
            model_parts.append(f"视觉模型: {self._llm_vision.model_name}")
        if self._llm_fix is not self._llm_text:
            model_parts.append(f"修复模型: {self._llm_fix.model_name}")
        info(f"[Orchestrator] {'  '.join(model_parts)}")
        plan = await self.plan(markdown_content, image_list, prompt, mermaid_blocks)
        info(f"[Orchestrator] 规划完成: {len(plan.slides)} 页幻灯片，主题: {plan.theme}")

        # Phase 2: 并行生成（并发数动态取页数与上限的最小值）
        slides_dir = self.workspace / "slides"
        slides_dir.mkdir(exist_ok=True)
        self.max_concurrent = min(len(plan.slides), self.max_concurrent)
        info(f"[Orchestrator] Phase 2: 并行生成 {len(plan.slides)} 页幻灯片 (并发={self.max_concurrent})...")
        results = await self.generate_all(plan, slides_dir)

        # 统计结果
        success = [r for r in results if r.success]
        failed = [r for r in results if not r.success]
        info(f"[Orchestrator] 生成完成: {len(success)} 成功, {len(failed)} 失败")
        if failed:
            for r in failed:
                warning(f"  第 {r.slide_number} 页失败: {r.error}")

        info(f"[Orchestrator] Token 消耗: {self.cost}")
        return str(slides_dir)

    async def plan(
        self, markdown_content: str, image_list: str, prompt: str,
        mermaid_blocks: list[dict] | None = None,
    ) -> DesignPlan:
        """Phase 1: 调用 LLM 生成设计方案"""
        user_prompt = self._planning_instruction_tpl.render(
            markdown_content=markdown_content,
            image_list=image_list,
            prompt=prompt,
            aspect_ratio=self.aspect_ratio,
            mermaid_blocks=mermaid_blocks or [],
        )
        messages = self._adapter_text.build_plan_messages(self._planning_system, user_prompt)

        if self._adapter_text.supports_structured_output and not self._llm_text.soft_response_parsing:
            response = await self._llm_text.run(messages, response_format=DesignPlan)
        else:
            response = await self._llm_text.run(messages)

        if response.usage is not None:
            self.cost += response.usage

        raw_content = response.choices[0].message.content or ""
        cleaned = self._adapter_text.clean_response(raw_content)

        try:
            data = get_json_from_response(cleaned)
            data = self._fix_plan_json(data)
            plan = DesignPlan.model_validate(data)
        except Exception as e:
            raise ValueError(
                f"规划阶段 JSON 解析失败: {e}\n原始内容: {cleaned[:500]}"
            ) from e

        # 校验 css_skeleton
        self._validate_css_skeleton(plan)

        return plan

    @staticmethod
    def _fix_plan_json(data: dict) -> dict:
        """修复 LLM 输出的规划 JSON 结构问题。

        常见问题：LLM 将后续 slide 对象错误嵌入某一页的 source_paragraphs 中，
        导致 slides 数组不完整且 source_paragraphs 包含非字符串元素。
        """
        if not isinstance(data, dict) or "slides" not in data:
            return data

        slides = data["slides"]
        if not isinstance(slides, list):
            return data

        extracted: list[dict] = []
        for slide in slides:
            if not isinstance(slide, dict):
                continue
            sp = slide.get("source_paragraphs")
            if isinstance(sp, list):
                # 提取误嵌入 source_paragraphs 的 slide 对象
                for item in sp:
                    if isinstance(item, dict) and "slide_number" in item:
                        extracted.append(item)

        if extracted:
            # 收集已有 slide_number
            existing = {s.get("slide_number") for s in slides if isinstance(s, dict)}
            for s in extracted:
                if s.get("slide_number") not in existing:
                    slides.append(s)
                    existing.add(s["slide_number"])
            # 按 slide_number 排序
            slides.sort(key=lambda s: s.get("slide_number", 0) if isinstance(s, dict) else 0)
            data["slides"] = slides

        return data

    def _validate_css_skeleton(self, plan: DesignPlan) -> None:
        """校验 css_skeleton 中的必需变量，缺失则补全默认值。"""
        skeleton = plan.css_skeleton
        if not skeleton:
            # 完全为空，用全部默认值构建
            pairs = ";".join(f"{k}:{v}" for k, v in _REQUIRED_CSS_VARS.items())
            plan.css_skeleton = f":root{{{pairs}}}"
            warning("[Orchestrator] css_skeleton 为空，已使用默认值补全")
            return

        missing = []
        for var_name, default_val in _REQUIRED_CSS_VARS.items():
            # 检查变量名是否出现在 skeleton 中
            if var_name + ":" not in skeleton and var_name + " :" not in skeleton:
                missing.append((var_name, default_val))

        if missing:
            # 在 :root{...} 的闭合大括号前插入缺失变量
            patch = ";" + ";".join(f"{k}:{v}" for k, v in missing)
            if skeleton.rstrip().endswith("}"):
                plan.css_skeleton = skeleton.rstrip()[:-1] + patch + "}"
            else:
                plan.css_skeleton = skeleton + patch
            names = ", ".join(k for k, _ in missing)
            warning(f"[Orchestrator] css_skeleton 缺失变量已补全: {names}")

    async def generate_all(
        self, plan: DesignPlan, slides_dir: Path
    ) -> list[SlideResult]:
        """Phase 2: 并发生成所有幻灯片（共享一个 Playwright 浏览器实例）"""
        semaphore = asyncio.Semaphore(self.max_concurrent)
        browser = await self._launch_browser()

        async def bounded_generate(outline: SlideOutline) -> SlideResult:
            async with semaphore:
                return await self.generate_single_slide(plan, outline, slides_dir, browser)

        try:
            tasks = [bounded_generate(outline) for outline in plan.slides]
            results = await asyncio.gather(*tasks, return_exceptions=False)
        finally:
            if browser is not None:
                await browser.close()
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None

        return list(results)

    async def _launch_browser(self):
        """启动 Playwright 浏览器，若未安装则返回 None。"""
        try:
            from playwright.async_api import async_playwright
            self._playwright = await async_playwright().start()
            browser = await self._playwright.chromium.launch()
            info("[Orchestrator] Playwright 浏览器已启动（视觉验证已启用）")
            return browser
        except ImportError:
            info("[Orchestrator] Playwright 未安装，跳过视觉验证")
            return None

    async def generate_single_slide(
        self, plan: DesignPlan, outline: SlideOutline, slides_dir: Path, browser=None
    ) -> SlideResult:
        """生成单页幻灯片，包含重试逻辑"""
        html_path = slides_dir / f"slide_{outline.slide_number:02d}.html"
        body_size = _BODY_SIZE_MAP.get(self.aspect_ratio, "1280x720")
        attempts = 0
        last_error: str | None = None
        screenshot: bytes | None = None
        layout_info: str | None = None
        _fix_history: list[dict] = []
        html: str = ""

        for attempt in range(1, self.max_retries + 1):
            attempts = attempt
            try:
                if attempt == 1:
                    html = await self._call_llm_for_slide(plan, outline)
                else:
                    # 三级降级修复路由
                    html = await self._route_fix(
                        plan, outline, html, last_error,
                        screenshot, layout_info,
                        _fix_history if self.fix_history else None,
                    )
                    screenshot = None
                    layout_info = None

                if not html or "<" not in html:
                    raise ValueError("LLM 返回空内容或非 HTML 内容")

                html_path.write_text(html, encoding="utf-8")

                # Mermaid 渲染：将 <div class="mermaid"> 块转为内联 SVG
                if await render_mermaid_in_html(html_path, browser):
                    html = html_path.read_text(encoding="utf-8")

                # 轻量级预校验（避免不必要的 Playwright 调用）
                pre_issues = pre_validate_html(html, body_size)
                if pre_issues:
                    last_error = "; ".join(pre_issues)
                    screenshot = None
                    layout_info = None
                    if self.fix_history:
                        _fix_history.append({"attempt": attempt, "error": last_error})
                    warning(f"  第 {outline.slide_number} 页: 预校验失败 (attempt {attempt}): {last_error[:200]}")
                    if attempt == self.max_retries:
                        return SlideResult(
                            slide_number=outline.slide_number,
                            html_path=str(html_path),
                            success=False,
                            attempts=attempts,
                            error=last_error,
                        )
                    continue

                # 第一层：html2pptx 结构验证
                try:
                    await convert_html_to_pptx(
                        html_path, output_pptx=None, aspect_ratio=self.aspect_ratio, soft_parsing=True
                    )
                except Exception as ve:
                    last_error = f"[结构验证] {ve}"
                    screenshot = None
                    layout_info = None
                    if self.fix_history:
                        _fix_history.append({"attempt": attempt, "error": last_error})
                    warning(f"  第 {outline.slide_number} 页: 结构验证失败 (attempt {attempt}): {last_error[:200]}")
                    if attempt == self.max_retries:
                        return SlideResult(
                            slide_number=outline.slide_number,
                            html_path=str(html_path),
                            success=False,
                            attempts=attempts,
                            error=last_error,
                        )
                    continue

                # 第二层：Playwright 视觉溢出检测
                visual_issues, screenshot, layout_info = await validate_slide_visual(html_path, self.aspect_ratio, browser)
                if visual_issues:
                    last_error = "[视觉检测] " + "; ".join(visual_issues)
                    if self.fix_history:
                        _fix_history.append({"attempt": attempt, "error": last_error})
                    warning(f"  第 {outline.slide_number} 页: 视觉检测失败 (attempt {attempt}): {last_error[:200]}")
                    if attempt == self.max_retries:
                        return SlideResult(
                            slide_number=outline.slide_number,
                            html_path=str(html_path),
                            success=False,
                            attempts=attempts,
                            error=last_error,
                        )
                    continue

                info(f"  第 {outline.slide_number} 页: 生成成功 (attempt {attempt})")
                return SlideResult(
                    slide_number=outline.slide_number,
                    html_path=str(html_path),
                    success=True,
                    attempts=attempts,
                )

            except Exception as e:
                last_error = str(e)
                screenshot = None
                layout_info = None
                if self.fix_history:
                    _fix_history.append({"attempt": attempt, "error": last_error})
                warning(f"  第 {outline.slide_number} 页: 生成异常 (attempt {attempt}): {last_error[:200]}")
                if attempt == self.max_retries:
                    return SlideResult(
                        slide_number=outline.slide_number,
                        html_path=str(html_path),
                        success=False,
                        attempts=attempts,
                        error=last_error,
                    )

        return SlideResult(
            slide_number=outline.slide_number,
            html_path=str(html_path),
            success=False,
            attempts=attempts,
            error=last_error or "未知错误",
        )

    async def _call_llm_for_slide(self, plan: DesignPlan, outline: SlideOutline) -> str:
        """首次调用 LLM 生成单页 HTML"""
        body_size = _BODY_SIZE_MAP.get(self.aspect_ratio, "1280x720")
        system_prompt = self._slide_system_tpl.render(body_size=body_size)
        user_prompt = self._slide_instruction_tpl.render(
            slide=outline, plan=plan, mermaid_map=self._mermaid_map,
        )
        messages = self._adapter_text.build_slide_messages(system_prompt, user_prompt)

        response = await self._llm_text.run(messages)
        if response.usage is not None:
            self.cost += response.usage

        raw = response.choices[0].message.content or ""
        return self._adapter_text.extract_html(raw)

    async def _call_llm_for_slide_fix_legacy(
        self, plan: DesignPlan, outline: SlideOutline, html: str, error: str,
        screenshot: bytes | None = None,
        layout_info: str | None = None,
        fix_history: list[dict] | None = None,
    ) -> str:
        """[Legacy] 修复验证失败的 HTML，可附带截图供视觉模型一步完成诊断+修复"""
        import base64

        body_size = _BODY_SIZE_MAP.get(self.aspect_ratio, "1280x720")
        system_prompt = self._slide_system_tpl.render(body_size=body_size)

        fix_text = self._slide_fix_instruction_tpl.render(
            diagnosis_report=error + ("\n\n元素坐标快照：\n" + layout_info if layout_info else ""),
            fix_history=fix_history,
            html=html,
            slide=outline,
            plan=plan,
        )

        if screenshot and self._llm_vision.is_multimodal:
            b64 = base64.b64encode(screenshot).decode()
            user_content = [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": fix_text},
            ]
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ]
            response = await self._llm_vision.run(messages)
            if response.usage is not None:
                self.cost += response.usage
            raw = response.choices[0].message.content or ""
            return self._adapter_vision.extract_html(raw)
        else:
            messages = self._adapter_fix.build_slide_messages(system_prompt, fix_text)
            response = await self._llm_fix.run(messages)
            if response.usage is not None:
                self.cost += response.usage
            raw = response.choices[0].message.content or ""
            return self._adapter_fix.extract_html(raw)

    async def _call_llm_for_slide_fix(
        self, plan: DesignPlan, outline: SlideOutline, html: str,
        diagnosis_report: str,
        fix_history: list[dict] | None = None,
    ) -> str:
        """根据诊断报告修复 HTML（纯文本模型，不传截图）"""
        body_size = _BODY_SIZE_MAP.get(self.aspect_ratio, "1280x720")
        system_prompt = self._slide_system_tpl.render(body_size=body_size)

        fix_text = self._slide_fix_instruction_tpl.render(
            diagnosis_report=diagnosis_report,
            fix_history=fix_history,
            html=html,
            slide=outline,
            plan=plan,
        )

        messages = self._adapter_fix.build_slide_messages(system_prompt, fix_text)
        response = await self._llm_fix.run(messages)
        if response.usage is not None:
            self.cost += response.usage
        raw = response.choices[0].message.content or ""
        return self._adapter_fix.extract_html(raw)

    async def _route_fix(
        self,
        plan: DesignPlan,
        outline: SlideOutline,
        html: str,
        error: str,
        screenshot: bytes | None,
        layout_info: str | None,
        fix_history: list[dict] | None,
    ) -> str:
        """三级降级修复路由"""
        # Level 1: 双模型 — VL 诊断 + 文本修复
        if screenshot and self._llm_diagnose:
            report = await self._call_llm_for_diagnose(screenshot, layout_info, error)
            if report is not None:
                diagnosis_str = report.model_dump_json(indent=2)
                return await self._call_llm_for_slide_fix(
                    plan, outline, html,
                    diagnosis_report=diagnosis_str,
                    fix_history=fix_history,
                )
            # 诊断失败，降级到 Level 2
            warning("[Orchestrator] 诊断模型返回 None，降级到 Level 2")

        # Level 2: 传统视觉模型一步修复
        if screenshot and self._llm_vision.is_multimodal:
            return await self._call_llm_for_slide_fix_legacy(
                plan, outline, html, error,
                screenshot=screenshot,
                layout_info=layout_info,
                fix_history=fix_history,
            )

        # Level 3: 纯文本修复（无截图时）
        return await self._call_llm_for_slide_fix(
            plan, outline, html,
            diagnosis_report=error,
            fix_history=fix_history,
        )

    async def _call_llm_for_diagnose(
        self,
        screenshot: bytes,
        layout_info: str | None,
        error: str,
    ) -> DiagnosisReport | None:
        """调用 VL 模型诊断视觉问题，返回结构化报告。解析失败返回 None（触发降级）。"""
        import base64

        diagnose_text = self._slide_diagnose_instruction_tpl.render(
            error=error,
            layout_info=layout_info,
        )

        b64 = base64.b64encode(screenshot).decode()
        user_content = [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            {"type": "text", "text": diagnose_text},
        ]
        messages = [
            {"role": "system", "content": "你是一位幻灯片布局质量检查员，请以 JSON 格式输出诊断报告。"},
            {"role": "user", "content": user_content},
        ]

        try:
            response = await self._llm_diagnose.run(messages)
            if response.usage is not None:
                self.cost += response.usage
            raw = response.choices[0].message.content or ""
            raw = self._adapter_diagnose.clean_response(raw)
            data = get_json_from_response(raw)
            return DiagnosisReport.model_validate(data)
        except Exception as e:
            warning(f"[Orchestrator] 诊断模型解析失败，降级处理: {e}")
            return None

    @staticmethod
    def _extract_mermaid_blocks(markdown_content: str) -> list[dict]:
        """从 Markdown 中提取 ```mermaid 代码块。

        返回 [{"id": "mermaid_1", "code": "...", "context": "..."}]
        """
        pattern = re.compile(r"```mermaid\s*\n(.*?)```", re.DOTALL)
        blocks: list[dict] = []
        lines = markdown_content.split("\n")
        for i, match in enumerate(pattern.finditer(markdown_content), start=1):
            code = match.group(1).strip()
            # 提取代码块前后各 2 行作为上下文
            start_line = markdown_content[:match.start()].count("\n")
            ctx_start = max(0, start_line - 2)
            ctx_end = min(len(lines), start_line + 1)
            context_lines = [l.strip() for l in lines[ctx_start:ctx_end] if l.strip() and not l.strip().startswith("```")]
            context = " ".join(context_lines)[:80] or f"mermaid 图表 {i}"
            blocks.append({"id": f"mermaid_{i}", "code": code, "context": context})
        return blocks

    def _discover_images(self, markdown_content: str) -> str:
        """扫描 workspace 中的图片文件，返回列表字符串"""
        image_exts = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp"}
        found = []
        for p in self.workspace.iterdir():
            if p.suffix.lower() in image_exts:
                found.append(p.name)
        # 也扫描子目录
        for subdir in self.workspace.iterdir():
            if subdir.is_dir() and subdir.name not in ("slides", ".history", "__pycache__"):
                for p in subdir.iterdir():
                    if p.suffix.lower() in image_exts:
                        found.append(f"{subdir.name}/{p.name}")
        if not found:
            return "（无图片）"
        return "\n".join(f"- {name}" for name in sorted(found))
