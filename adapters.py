"""模型适配器层 — 隔离不同 LLM 提供商的差异"""

from __future__ import annotations

import re

from typings import ChatMessage, Role


class ModelAdapter:
    """默认适配器（OpenAI 兼容），子类覆盖特定行为。"""

    def client_kwargs(self) -> dict:
        """额外的 AsyncOpenAI 构造参数（如 default_headers）。"""
        return {}

    def serialize_message(self, msg: ChatMessage) -> dict:
        """ChatMessage → API dict。"""
        d = {"role": msg.role.value}

        if msg.role == Role.TOOL:
            text_parts = [b["text"] for b in msg.content if b.get("type") == "text"]
            d["content"] = "\n".join(text_parts) if text_parts else ""
            if msg.tool_call_id:
                d["tool_call_id"] = msg.tool_call_id

        elif msg.role == Role.ASSISTANT:
            text_parts = [b["text"] for b in msg.content if b.get("type") == "text"]
            d["content"] = "\n".join(text_parts) if text_parts else ""
            if msg.tool_calls:
                d["tool_calls"] = [tc.model_dump() for tc in msg.tool_calls]

        elif msg.role == Role.SYSTEM:
            text_parts = [b["text"] for b in msg.content if b.get("type") == "text"]
            d["content"] = "\n".join(text_parts)

        else:  # USER
            if len(msg.content) == 1 and msg.content[0].get("type") == "text":
                d["content"] = msg.content[0]["text"]
            else:
                d["content"] = msg.content
        return d

    def extract_reasoning(self, response_message) -> str | None:
        """从 LLM response message 中提取推理内容。"""
        return getattr(response_message, "reasoning", None)

    # --- parallel 模式新增方法 ---

    @property
    def supports_structured_output(self) -> bool:
        """该模型是否支持 OpenAI structured output (response_format)"""
        return True

    @property
    def supports_tool_calling(self) -> bool:
        """该模型是否支持 function calling"""
        return True

    def clean_response(self, content: str) -> str:
        """清理 LLM 响应文本：剥离 <think> 块、去除多余包装等。
        默认实现不做任何处理（OpenAI/Claude 不需要）。"""
        return content

    def extract_html(self, content: str) -> str:
        """从 LLM 响应中提取 HTML 内容。
        处理 markdown 代码块包装、<think> 块等。"""
        content = self.clean_response(content)
        content = content.strip()
        # 尝试提取 ```html ... ``` 代码块
        match = re.search(r"```(?:html)?\s*\n(.*?)```", content, re.DOTALL)
        if match:
            return match.group(1).strip()
        # 如果以 <!DOCTYPE 或 <html 开头，直接使用
        if content.lstrip().startswith(("<!DOCTYPE", "<!doctype", "<html", "<HTML")):
            return content
        return content

    def build_plan_messages(self, system_prompt: str, user_prompt: str) -> list[dict]:
        """构建规划阶段的 messages 列表。
        默认使用 system + user 两条消息。"""
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    def build_slide_messages(self, system_prompt: str, user_prompt: str) -> list[dict]:
        """构建单页生成阶段的 messages 列表。"""
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]


class KimiCodeAdapter(ModelAdapter):
    """Kimi Code 适配器（用于 Claude Code 等编码工具集成场景）。

    差异:
    - 需要 User-Agent: claude-code/1.0
    - thinking 模型，assistant 消息必须回传 reasoning_content
    - reasoning 字段名是 reasoning_content 而非 reasoning
    - 不支持 structured output
    """

    @property
    def supports_structured_output(self) -> bool:
        return False

    def client_kwargs(self) -> dict:
        return {"default_headers": {"User-Agent": "claude-code/1.0"}}

    def serialize_message(self, msg: ChatMessage) -> dict:
        d = super().serialize_message(msg)
        if msg.role == Role.ASSISTANT and msg.reasoning:
            d["reasoning_content"] = msg.reasoning
        return d

    def extract_reasoning(self, response_message) -> str | None:
        return getattr(response_message, "reasoning_content", None)


class KimiAdapter(ModelAdapter):
    """Kimi API 适配器（api.moonshot.cn，标准 OpenAI 兼容）。

    差异:
    - 不支持 OpenAI structured output (.parse())
    - 不返回 reasoning 字段
    """

    @property
    def supports_structured_output(self) -> bool:
        return False


class MiniMaxAdapter(ModelAdapter):
    """MiniMax 适配器（api.minimaxi.com，标准 OpenAI 兼容）。

    差异:
    - 不支持 OpenAI structured output (.parse())
    """

    @property
    def supports_structured_output(self) -> bool:
        return False


class QwenAdapter(ModelAdapter):
    """通义千问适配器（DashScope OpenAI 兼容接口）。

    差异:
    - qwen3.5 系列为思考模型，响应中可能包含 <think>...</think> 推理块
    - DashScope 不完全支持 OpenAI structured output (.parse())
    - reasoning 字段名是 reasoning_content
    """

    @property
    def supports_structured_output(self) -> bool:
        return False

    def clean_response(self, content: str) -> str:
        """剥离 <think>...</think> 推理块"""
        return re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()

    def extract_reasoning(self, response_message) -> str | None:
        return getattr(response_message, "reasoning_content", None)

    def serialize_message(self, msg: ChatMessage) -> dict:
        d = super().serialize_message(msg)
        if msg.role == Role.ASSISTANT and msg.reasoning:
            d["reasoning_content"] = msg.reasoning
        return d


class DeepSeekAdapter(ModelAdapter):
    """DeepSeek 适配器。

    差异:
    - deepseek-reasoner 不支持 structured output 和 tool calling
    - deepseek-reasoner 不支持 temperature/top_p 等采样参数
    - 响应中可能包含 <think>...</think> 推理块
    - reasoning 字段名是 reasoning_content
    """

    @property
    def supports_structured_output(self) -> bool:
        return False  # deepseek-reasoner 不支持

    @property
    def supports_tool_calling(self) -> bool:
        return False  # deepseek-reasoner 不支持

    def clean_response(self, content: str) -> str:
        """剥离 <think>...</think> 推理块"""
        return re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()

    def extract_reasoning(self, response_message) -> str | None:
        return getattr(response_message, "reasoning_content", None)

    def serialize_message(self, msg: ChatMessage) -> dict:
        d = super().serialize_message(msg)
        if msg.role == Role.ASSISTANT and msg.reasoning:
            d["reasoning_content"] = msg.reasoning
        return d


# ============ 适配器注册表 ============

_ADAPTER_REGISTRY: dict[str, type[ModelAdapter]] = {
    "default": ModelAdapter,
    "openai": ModelAdapter,
    "kimi": KimiAdapter,
    "kimi-code": KimiCodeAdapter,
    "qwen": QwenAdapter,
    "deepseek": DeepSeekAdapter,
    "minimax": MiniMaxAdapter,
}


def get_adapter(name: str) -> ModelAdapter:
    """根据名称获取适配器实例。"""
    cls = _ADAPTER_REGISTRY.get(name.lower())
    if cls is None:
        raise ValueError(
            f"Unknown adapter '{name}'. Available: {', '.join(_ADAPTER_REGISTRY)}"
        )
    return cls()
