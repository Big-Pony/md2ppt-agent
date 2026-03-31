import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageFunctionToolCall,
    Function,
)
from openai.types.completion_usage import CompletionUsage
from pydantic import BaseModel, Field, field_validator, model_validator

from log import warning as _warn_log


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ChatMessage(BaseModel):
    """Chat message model"""

    role: Role
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    content: None | str | list[dict]
    reasoning: None | str = None
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    is_error: bool = False
    cost: CompletionUsage | None = None
    from_tool: Function | None = None
    tool_call_id: str | None = None
    tool_calls: list[ChatCompletionMessageFunctionToolCall] | None = None
    extra_info: dict[str, Any] = Field(default_factory=dict)

    def model_post_init(self, _):
        if not isinstance(self.content, list):
            content = []
            if self.content is not None and self.content.strip():
                content.append({"type": "text", "text": self.content})
            self.content = content

        for block in self.content:
            if block["type"] == "text":
                block["text"] = block["text"].strip()

    @property
    def text(self):
        texts = []
        assert isinstance(self.content, list), "content must be a list"
        for block in self.content:
            if block["type"] == "text":
                texts.append(block["text"])
            elif block["type"] == "image_url":
                texts.append("<image>")

        texts.extend([t.function.model_dump_json() for t in self.tool_calls or []])
        if len(texts) == 0:
            return ""
        elif len(texts) == 1:
            return texts[0]
        else:
            return str(texts)

    @property
    def has_image(self) -> bool:
        for block in self.content:
            if block["type"] == "image_url":
                return True
        return False


class ToolSet(BaseModel):
    include_tool_servers: list[str] | Literal["all"] = "all"
    exclude_tool_servers: list[str] = []
    include_tools: list[str] = []
    exclude_tools: list[str] = []

    def __add__(self, other: "ToolSet"):
        if self.include_tool_servers == "all" or other.include_tool_servers == "all":
            self.include_tool_servers = "all"
        else:
            self.include_tool_servers.extend(other.include_tool_servers)
        self.exclude_tool_servers.extend(other.exclude_tool_servers)
        self.include_tools.extend(other.include_tools)
        self.exclude_tools.extend(other.exclude_tools)
        return self


# 有效版式类型
VALID_LAYOUT_TYPES = {
    "cover", "section-divider", "key-points", "two-column", "three-column",
    "big-number", "table", "timeline", "quote", "image-text", "full-image", "summary",
}


class SlideOutline(BaseModel):
    """单页幻灯片大纲"""

    slide_number: int
    title: str
    layout_type: str  # cover, section-divider, key-points, two-column, three-column, big-number, table, timeline, quote, image-text, full-image, summary
    key_points: list[str]
    source_paragraphs: list[str] = []
    images: list[str] = []
    mermaid_diagrams: list[str] = []  # 分配的 mermaid 代码块 ID，如 ["mermaid_1"]
    notes: str = ""

    @field_validator("source_paragraphs", mode="before")
    @classmethod
    def filter_source_paragraphs(cls, v: list) -> list[str]:
        """过滤非字符串元素（LLM 有时会将后续 slide 对象错误嵌入此字段）"""
        if not isinstance(v, list):
            return []
        return [item for item in v if isinstance(item, str)]

    @field_validator("layout_type")
    @classmethod
    def validate_layout_type(cls, v: str) -> str:
        if v not in VALID_LAYOUT_TYPES:
            _warn_log(f"无效的 layout_type '{v}'，降级为 'key-points'")
            return "key-points"
        return v

    @model_validator(mode="after")
    def truncate_source_paragraphs(self) -> "SlideOutline":
        """source_paragraphs 总长度超过 300 字时，从后向前截断。"""
        max_chars = 500
        total = sum(len(p) for p in self.source_paragraphs)
        if total <= max_chars:
            return self
        # 从前往后保留，直到累计超过上限
        kept: list[str] = []
        acc = 0
        for p in self.source_paragraphs:
            if acc + len(p) > max_chars:
                remaining = max_chars - acc
                if remaining > 20:  # 至少保留 20 字才有意义
                    kept.append(p[:remaining] + "…")
                break
            kept.append(p)
            acc += len(p)
        self.source_paragraphs = kept
        _warn_log(f"第 {self.slide_number} 页 source_paragraphs 超过 {max_chars} 字（{total} 字），已截断")
        return self


class DesignPlan(BaseModel):
    """规划阶段输出的完整设计方案"""

    theme: str
    color_scheme: dict[str, str]  # {primary, secondary, accent, background, text}
    font_families: dict[str, str]  # {title, body}
    css_skeleton: str = ""  # Phase 1 生成的 :root 设计 token CSS，注入到每页 HTML
    slides: list[SlideOutline]


class SlideResult(BaseModel):
    """单页幻灯片的生成结果"""

    slide_number: int
    html_path: str
    success: bool
    attempts: int
    error: str | None = None


class VisualIssue(BaseModel):
    """视觉校验诊断出的单个问题"""

    type: Literal["overflow", "clip", "overlap", "style", "layout"]
    severity: Literal["critical", "warning"]
    element: str
    description: str
    suggested_fix: Literal[
        "reduce_content",
        "reduce_font_size",
        "reduce_spacing",
        "simplify_layout",
        "fix_style",
    ]


class DiagnosisReport(BaseModel):
    """VL 模型输出的结构化诊断报告"""

    issues: list[VisualIssue]
    overall_assessment: str
    priority_fixes: list[str]


class RoleConfig(BaseModel):
    """Role configuration model"""

    system: dict[str, str]
    instruction: str
    use_model: str
    toolset: ToolSet
    # parallel 模式专用（可选）
    planning_system: dict[str, str] | None = None
    planning_instruction: str | None = None
    slide_system: dict[str, str] | None = None
    slide_instruction: str | None = None
    slide_fix_instruction: str | None = None
    slide_diagnose_instruction: str | None = None


class Cost(BaseModel):
    prompt: int = 0
    completion: int = 0
    total: int = 0

    def __add__(self, other: CompletionUsage):
        self.prompt += other.prompt_tokens
        self.completion += other.completion_tokens
        self.total += other.total_tokens
        return self

    def __repr__(self):
        return f"{self.prompt / 1000:.1f}K prompt tokens and {self.completion / 1000:.1f}K completion tokens"
