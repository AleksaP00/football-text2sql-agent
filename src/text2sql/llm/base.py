"""Provider-independent LLM types. The agent knows only these, never a vendor SDK."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

Role = Literal["system", "user", "assistant", "tool"]


class LLMError(Exception):
    """The provider could not return a usable reply."""


@dataclass(frozen=True)
class ToolCall:
    """A request from the model to run one of our tools."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolSpec:
    """Description of a tool that is sent to the model."""

    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema of the arguments


@dataclass(frozen=True)
class Message:
    """One entry in the conversation.

    An assistant message carries text, tool calls or both. A tool message carries
    the result of one call and points back to it with tool_call_id and tool_name.
    """

    role: Role
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    tool_name: str | None = None
    # Opaque data of the provider that created the message (e.g. Gemini thought
    # signatures). The agent never reads it, it only sends the message back.
    provider_data: Any = None


@dataclass(frozen=True)
class LLMResponse:
    """The model's reply and what it cost in tokens."""

    message: Message
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def text(self) -> str:
        return self.message.content

    @property
    def tool_calls(self) -> tuple[ToolCall, ...]:
        return self.message.tool_calls


class LLMProvider(Protocol):
    """Anything with this method can drive the agent: Gemini, Ollama or a test fake."""

    def generate(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> LLMResponse:
        """Send the whole conversation and return the next assistant message."""
        ...
