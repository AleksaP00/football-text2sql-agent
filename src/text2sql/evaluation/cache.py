"""Keep what the LLM answered, and keep to its requests-per-minute limit."""

import hashlib
import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from text2sql.llm.base import LLMProvider, LLMResponse, Message, ToolSpec


class ResponseCache:
    """One JSON file per (model, prompt, question)."""

    def __init__(self, directory: Path, read: bool = True) -> None:
        self._directory = directory
        self._read = read  # False: ignore saved replies, but still save the new ones

    def get(self, model: str, prompt: str, question: str) -> dict[str, Any] | None:
        path = self._path(model, prompt, question)
        if not self._read or not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put(self, model: str, prompt: str, question: str, entry: dict[str, Any]) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(entry, ensure_ascii=False, indent=2)
        self._path(model, prompt, question).write_text(text, encoding="utf-8")

    def _path(self, model: str, prompt: str, question: str) -> Path:
        # Hashing the whole prompt means any edit to it gives new keys
        key = json.dumps([model, hashlib.sha256(prompt.encode()).hexdigest(), question])
        return self._directory / f"{hashlib.sha256(key.encode()).hexdigest()}.json"


class ThrottledLLM:
    """An LLMProvider that leaves enough time between calls for the free tier."""

    def __init__(
        self,
        llm: LLMProvider,
        requests_per_minute: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._llm = llm
        self._interval = 60 / requests_per_minute
        self._clock = clock
        self._sleep = sleep
        self._next_call = 0.0
        self.calls = 0
        self.waited_seconds = 0.0  # so that latency can be reported without our pauses

    def generate(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> LLMResponse:
        delay = self._next_call - self._clock()
        if delay > 0:
            self._sleep(delay)
            self.waited_seconds += delay
        self._next_call = self._clock() + self._interval
        self.calls += 1
        return self._llm.generate(messages, tools)
