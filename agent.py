"""Lite Presenter Agent — 合并 agent.py + env.py 精华"""

import asyncio
import inspect
import json
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Literal

import jsonlines
import yaml
from fastmcp.utilities.json_schema import compress_schema
from fastmcp.utilities.types import get_cached_typeadapter
from jinja2 import Template
from jinja2.runtime import StrictUndefined
from openai.types.chat.chat_completion_message import ChatCompletionMessage
from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageFunctionToolCall as ToolCall,
)
from pydantic import BaseModel

from adapters import ModelAdapter
from constants import (
    AGENT_PROMPT,
    CONTEXT_MODE_PROMPT,
    CONTINUE_MSG,
    CUTOFF_WARNING,
    HALF_BUDGET_NOTICE_MSG,
    HIST_LOST_MSG,
    LAST_ITER_MSG,
    MAX_LOGGING_LENGTH,
    MAX_TOOLCALL_PER_TURN,
    MEMORY_COMPACT_MSG,
    TOOL_CUTOFF_LEN,
    URGENT_BUDGET_NOTICE_MSG,
)
from llm import LLM, get_json_from_response
from log import debug, info, timer, warning
from typings import ChatMessage, Cost, Role, RoleConfig


class Agent:
    def __init__(
        self,
        llm: LLM,
        workspace: Path,
        language: Literal["zh", "en"],
        context_window: int,
        adapter: ModelAdapter | None = None,
        config_file: str | None = None,
        keep_reasoning: bool = True,
        context_folding: bool = True,
        max_context_folds: int = 5,
        cutoff_len: int = TOOL_CUTOFF_LEN,
    ):
        self.name = "Design"
        self.cost = Cost()
        self.context_length = 0
        self.context_warning = 0
        self.workspace = workspace
        self.language = language
        self.keep_reasoning = keep_reasoning
        self.context_window = context_window
        self.max_context_turns = max_context_folds
        self.cutoff_len = cutoff_len
        self.llm = llm
        self.model = llm.model_name
        self.adapter = adapter or ModelAdapter()

        # Load role config
        config_file = Path(config_file) if config_file else Path(__file__).parent / "Design.yaml"
        if not config_file.exists():
            raise FileNotFoundError(f"Cannot found role config file at: {config_file}")
        with open(config_file, encoding="utf-8") as f:
            config_data = yaml.safe_load(f)
        self.role_config = RoleConfig(**config_data)

        # Tool registries
        self._tools_dict: dict[str, dict] = {}
        self._local_tools: dict[str, Callable] = {}

        if language not in self.role_config.system:
            raise ValueError(f"Language '{language}' not found in system prompts")

        self.error_history: list[ToolCall | ChatMessage] = []
        self.research_iter = 0
        if context_folding:
            self.context_warning = -1

        # Build system prompt
        self.system = self.role_config.system[language]
        self.system += AGENT_PROMPT.format(
            workspace=self.workspace,
            cutoff_len=self.cutoff_len,
            time=datetime.now().strftime("%Y-%m-%d"),
            max_toolcall_per_turn=MAX_TOOLCALL_PER_TURN,
        )
        if context_folding:
            self.system += CONTEXT_MODE_PROMPT

        self.prompt: Template = Template(
            self.role_config.instruction, undefined=StrictUndefined
        )
        self.chat_history: list[ChatMessage] = [
            ChatMessage(role=Role.SYSTEM, content=self.system)
        ]

    def register_tool(
        self,
        func: Callable,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> None:
        """Register a callable as a tool. JSON Schema auto-generated from type hints."""
        tool_name = name or func.__name__
        tool_desc = description or inspect.getdoc(func) or ""
        schema = get_cached_typeadapter(func).json_schema()
        schema = compress_schema(schema, prune_titles=True)
        self._tools_dict[tool_name] = {
            "type": "function",
            "function": {
                "name": tool_name,
                "description": tool_desc,
                "parameters": schema,
            },
        }
        self._local_tools[tool_name] = func

    def _setup_toolset(self):
        """Filter tools based on RoleConfig.toolset.include_tools."""
        toolset = self.role_config.toolset
        self.tools = []
        for tool_name in toolset.include_tools:
            if tool_name in self._tools_dict:
                self.tools.append(self._tools_dict[tool_name])
            else:
                warning(f"Tool '{tool_name}' declared in toolset but not registered")
        available_tools = [t["function"]["name"] for t in self.tools]
        debug(f"{self.name} Agent got {len(self.tools)} tools: {', '.join(available_tools)}")

    def _serialize_messages(self) -> list[dict]:
        """Convert chat_history to API-compatible dict list via adapter."""
        return [self.adapter.serialize_message(msg) for msg in self.chat_history]

    async def action(self, **chat_kwargs):
        """Tool calling interface"""
        if len(self.chat_history) == 1:
            self.chat_history.append(
                ChatMessage(
                    role=Role.USER,
                    content=self.prompt.render(**chat_kwargs),
                )
            )
            self.log_message(self.chat_history[-1])

        with timer(f"{self.name} Agent LLM call"):
            response = await self.llm.run(
                messages=self._serialize_messages(),
                tools=self.tools,
            )
            if response.usage is not None:
                self.cost += response.usage
                self.context_length = response.usage.total_tokens
            agent_message: ChatCompletionMessage = response.choices[0].message
        reasoning = self.adapter.extract_reasoning(agent_message) if self.keep_reasoning else None
        self.chat_history.append(
            ChatMessage(
                role=Role.ASSISTANT,
                content=agent_message.content,
                cost=response.usage,
                tool_calls=agent_message.tool_calls,
                reasoning=reasoning,
            )
        )
        self.log_message(self.chat_history[-1])
        return self.chat_history[-1]

    async def execute(self, tool_calls: list[ToolCall]) -> str | list[ChatMessage]:
        """Execute tool calls and return observations or finalize result."""
        coros = []
        observations: list[ChatMessage] = []
        finish_id = None
        outcome = None

        for t in tool_calls:
            arguments = t.function.arguments
            if len(arguments) == 0:
                arguments = None
            else:
                try:
                    assert len(tool_calls) <= MAX_TOOLCALL_PER_TURN, (
                        f"Too many tool calls ({len(tool_calls)}), max allowed is {MAX_TOOLCALL_PER_TURN}"
                    )
                    arguments = get_json_from_response(t.function.arguments)
                    if t.function.name == "finalize":
                        arguments["agent_name"] = self.name
                        finish_id = t.id
                        assert "outcome" in arguments, (
                            "Finalize tool call must have an outcome"
                        )
                        outcome = arguments["outcome"]
                    assert isinstance(arguments, dict), (
                        f"Tool call arguments must be a dict or empty, while {arguments} is given"
                    )
                    t.function.arguments = json.dumps(arguments, ensure_ascii=False)
                except AssertionError as e:
                    observations.append(
                        ChatMessage(
                            role=Role.TOOL,
                            content=str(e),
                            tool_call_id=t.id,
                            is_error=True,
                        )
                    )
                    info(f"Tool call `{t.function}` encountered error: {e}")
                    continue
            info(f"{self.name} Agent calling tool `{t.function.name}`")
            coros.append(self._tool_execute(t))

        observations.extend(await asyncio.gather(*coros))
        self.chat_history.extend(observations)

        for t, o in zip(
            sorted(tool_calls, key=lambda x: x.id),
            sorted(observations, key=lambda x: x.id),
        ):
            if o.is_error:
                self.error_history.append(t)
                self.error_history.append(o)

        if finish_id is not None:
            for obs in observations:
                if obs.tool_call_id == finish_id and obs.text == outcome:
                    info(f"{self.name} Agent finished with result: {obs.text}")
                    return obs.text

        # Context budget warnings
        if (
            self.context_warning == 0
            and self.context_length > self.context_window * 0.5
        ):
            self.context_warning += 1
            observations[0].content.insert(0, HALF_BUDGET_NOTICE_MSG)
        elif (
            self.context_warning == 1
            and self.context_length > self.context_window * 0.8
        ):
            observations[0].content.insert(0, URGENT_BUDGET_NOTICE_MSG)
            self.context_warning = 2

        for obs in observations:
            self.log_message(obs)

        if self.context_length > self.context_window:
            if self.context_warning == -1:
                await self.compact_history()
            else:
                raise RuntimeError(
                    f"{self.name} agent exceeded context window: {self.context_length}/{self.context_window}"
                )
        return observations

    async def _tool_execute(self, tool_call: ToolCall) -> ChatMessage:
        """Execute a single tool call and return a ChatMessage observation."""
        try:
            start_time = time.time()
            if len(tool_call.function.arguments) == 0:
                arguments = None
            else:
                arguments = json.loads(tool_call.function.arguments)

            result_text, is_error = await self._call_local_tool(
                tool_call.function.name, arguments
            )
        except KeyError:
            result_text = f"Tool `{tool_call.function.name}` not found."
            is_error = True
        except Exception as e:
            result_text = f"Tool `{tool_call.function.name}` execution failed with error: {e}"
            is_error = True
        finally:
            elapsed = time.time() - start_time
            debug(f"Tool `{tool_call.function.name}` execution took {elapsed:.2f} seconds")

        if is_error:
            warning(
                f"Tool `{tool_call.function.name}` with params:`{tool_call.function.arguments}` encountered error: {result_text}"
            )

        # Truncate if needed
        if len(result_text) > self.cutoff_len:
            truncated = result_text[: self.cutoff_len]
            truncated = truncated[: truncated.rfind("\n")]
            if tool_call.function.name == "read_file":
                local_file = json.loads(tool_call.function.arguments).get("path", "unknown")
            else:
                hash_id = uuid.uuid4().hex[:4]
                local_file = self.workspace / f"{tool_call.function.name}_{hash_id}.txt"
                local_file.write_text(result_text)
                local_file = str(local_file)
            truncated += CUTOFF_WARNING.format(
                line=truncated.count("\n"), resource_id=str(local_file)
            )
            result_text = truncated

        return ChatMessage(
            role=Role.TOOL,
            content=[{"type": "text", "text": result_text}],
            from_tool=tool_call.function,
            tool_call_id=tool_call.id,
            is_error=is_error,
        )

    async def _call_local_tool(
        self, name: str, arguments: dict | None
    ) -> tuple[str, bool]:
        """Execute a locally registered tool. Returns (result_text, is_error)."""
        func = self._local_tools[name]
        kwargs = arguments or {}
        try:
            raw = (
                await func(**kwargs)
                if asyncio.iscoroutinefunction(func)
                else func(**kwargs)
            )
            return str(raw), False
        except Exception as e:
            return str(e), True

    async def compact_history(self, keep_head: int = 10, keep_tail: int = 4):
        """Summarize the history to free context."""
        if keep_head + keep_tail > len(self.chat_history):
            return
        if self.research_iter == self.max_context_turns:
            return

        self.save_history(message_only=True)
        self.research_iter += 1
        head, tail = self._split_history(keep_head, keep_tail)
        summary_ask = ChatMessage(
            role=Role.USER, content=MEMORY_COMPACT_MSG.format(language=self.language)
        )
        response = await self.llm.run(
            self._serialize_messages() + [self.adapter.serialize_message(summary_ask)],
            tools=self.tools,
        )
        agent_message = response.choices[0].message
        summary_message = ChatMessage(
            id=f"context_fold_{uuid.uuid4().hex[:8]}",
            role=agent_message.role,
            content=agent_message.content,
            tool_calls=agent_message.tool_calls,
            reasoning=self.adapter.extract_reasoning(agent_message)
            if self.keep_reasoning
            else None,
        )
        debug(
            f"Summary of Iter {self.research_iter:02d}: \n"
            + summary_message.text
        )
        tasks = [self._tool_execute(tc) for tc in summary_message.tool_calls or []]
        observations = await asyncio.gather(*tasks)
        if observations:
            observations[-1].content.append(CONTINUE_MSG)
            if self.research_iter == self.max_context_turns:
                observations[-1].content.append(LAST_ITER_MSG)
        new_tail = [summary_ask, summary_message, *observations]
        self.chat_history = head + tail + new_tail

    def _split_history(self, keep_head, keep_tail):
        head = []
        for msg in self.chat_history:
            if len(head) < keep_head or msg.role == Role.TOOL:
                head.append(msg)
            else:
                break
        head[-1].content.append(HIST_LOST_MSG)

        tail = self.chat_history[-keep_tail:]
        for i, m in enumerate(tail):
            if m.role == Role.ASSISTANT and m not in head:
                tail = tail[i:]
                break
        else:
            tail = []
        return head, tail

    def save_history(self, hist_dir: Path | None = None, message_only: bool = False):
        hist_dir = hist_dir or self.workspace / ".history"
        hist_dir.mkdir(parents=True, exist_ok=True)

        history_file = hist_dir / f"{self.name}-history.jsonl"
        if self.research_iter >= 0:
            history_file = hist_dir / f"{self.name}-{self.research_iter:02d}-history.jsonl"
        with jsonlines.open(history_file, mode="w") as writer:
            for message in self.chat_history:
                writer.write(message.model_dump())

        if message_only:
            return

        config_file = hist_dir / f"{self.name}-config.json"
        with open(config_file, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "name": self.name,
                    "model": self.model,
                    "context_window": self.context_length,
                    "cost": self.cost.model_dump(),
                    "tools": self.tools,
                },
                f,
                ensure_ascii=False,
                indent=2,
            )

        if self.error_history:
            error_file = hist_dir / f"{self.name}-errors.jsonl"
            with jsonlines.open(error_file, mode="w") as writer:
                for msg in self.error_history:
                    writer.write(msg.model_dump())

        debug(
            f"{self.name} done | cost:{self.cost} ctx:{self.context_length} | history:{history_file.name} config:{config_file.name}"
        )

    def log_message(self, msg: ChatMessage):
        if len(msg.text) < MAX_LOGGING_LENGTH:
            debug(f"{self.name}: {msg.text}")
        else:
            debug(f"{self.name}: {msg.text[:MAX_LOGGING_LENGTH]}...")

    async def design_loop(self, markdown_file: str, prompt: str) -> str:
        """Main design loop: action -> execute -> repeat until finalize."""
        self._setup_toolset()
        (self.workspace / "slides").mkdir(exist_ok=True)
        while True:
            await self.action(markdown_file=markdown_file, prompt=prompt)
            tool_calls = self.chat_history[-1].tool_calls
            if not tool_calls:
                raise RuntimeError("Agent returned no tool calls")
            result = await self.execute(tool_calls)
            if isinstance(result, str):
                return result
