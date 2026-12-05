"""Gemini implementation of LLMProvider, built on the google-genai SDK.

This is the only module that knows Gemini types. Tools are never executed by the SDK:
the model only asks for a call and our agent decides what to do with it.
"""

import logging
from collections.abc import Sequence
from itertools import groupby

from google import genai
from google.genai import errors, types
from tenacity import Retrying, before_sleep_log, retry_if_exception, stop_after_attempt
from tenacity.wait import wait_base, wait_exponential

from text2sql.config import Settings
from text2sql.llm.base import LLMError, LLMResponse, Message, ToolCall, ToolSpec

logger = logging.getLogger(__name__)

TIMEOUT_MS = 30_000
MAX_ATTEMPTS = 4
RETRY_WAIT = wait_exponential(multiplier=2, max=30)  # 2, 4, 8 seconds


class GeminiProvider:
    """Sends our messages to Gemini and translates the reply back."""

    def __init__(
        self, client: genai.Client, model: str, retry_wait: wait_base = RETRY_WAIT
    ) -> None:
        self._client = client
        self._model = model
        self._retrying = Retrying(
            retry=retry_if_exception(_is_retryable),
            stop=stop_after_attempt(MAX_ATTEMPTS),
            wait=retry_wait,
            before_sleep=before_sleep_log(logger, logging.WARNING),
            reraise=True,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "GeminiProvider":
        """Create a provider from GEMINI_API_KEY and LLM_MODEL."""
        if settings.gemini_api_key is None or settings.llm_model is None:
            raise LLMError("Set GEMINI_API_KEY and LLM_MODEL in .env")
        client = genai.Client(
            api_key=settings.gemini_api_key.get_secret_value(),
            http_options=types.HttpOptions(timeout=TIMEOUT_MS),
        )
        return cls(client, settings.llm_model)

    def generate(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> LLMResponse:
        """Send the whole conversation and return the next assistant message."""
        contents = _to_contents(messages)
        config = _to_config(messages, tools)
        try:
            response = self._retrying(
                self._client.models.generate_content,
                model=self._model,
                contents=contents,
                config=config,
            )
        # Everything the SDK can raise (API errors, timeouts, network) becomes our error
        except Exception as error:
            raise LLMError(f"Gemini request failed: {error}") from error
        result = _to_response(response)
        logger.info(
            "LLM reply: model=%s input_tokens=%d output_tokens=%d",
            self._model,
            result.input_tokens,
            result.output_tokens,
            extra={
                "model": self._model,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            },
        )
        return result


def _is_retryable(error: BaseException) -> bool:
    """Retry only what can succeed later: rate limits (429) and server errors (5xx)."""
    return isinstance(error, errors.APIError) and (error.code == 429 or error.code >= 500)


def _to_config(
    messages: Sequence[Message], tools: Sequence[ToolSpec]
) -> types.GenerateContentConfig:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    declarations = [
        types.FunctionDeclaration(
            name=tool.name,
            description=tool.description,
            parameters_json_schema=tool.parameters,
        )
        for tool in tools
    ]
    return types.GenerateContentConfig(
        system_instruction=system or None,
        tools=[types.Tool(function_declarations=declarations)] if declarations else None,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


def _to_contents(messages: Sequence[Message]) -> list[types.Content]:
    """Translate the conversation, without system messages (they go into the config).

    Results of parallel tool calls must arrive together, so consecutive tool
    messages are merged into one Content.
    """
    contents: list[types.Content] = []
    for is_result, group in groupby(messages, key=lambda m: m.role == "tool"):
        if is_result:
            results = [_to_result_part(message) for message in group]
            contents.append(types.Content(role="user", parts=results))
            continue
        for message in group:
            if message.role == "user":
                question = types.Part(text=message.content)
                contents.append(types.Content(role="user", parts=[question]))
            elif message.role == "assistant":
                contents.append(_to_model_content(message))
    return contents


def _to_model_content(message: Message) -> types.Content:
    # The original Content carries the thought signatures, which Gemini requires back
    if isinstance(message.provider_data, types.Content):
        return message.provider_data
    parts = [types.Part(text=message.content)] if message.content else []
    parts += [
        types.Part(
            function_call=types.FunctionCall(id=call.id, name=call.name, args=call.arguments)
        )
        for call in message.tool_calls
    ]
    return types.Content(role="model", parts=parts)


def _to_result_part(message: Message) -> types.Part:
    return types.Part(
        function_response=types.FunctionResponse(
            id=message.tool_call_id,
            name=message.tool_name,
            response={"result": message.content},
        )
    )


def _to_response(response: types.GenerateContentResponse) -> LLMResponse:
    candidate = response.candidates[0] if response.candidates else None
    content = candidate.content if candidate else None
    if content is None or not content.parts:
        reason = candidate.finish_reason if candidate else response.prompt_feedback
        raise LLMError(f"Gemini returned an empty reply: {reason}")

    text = "".join(part.text for part in content.parts if part.text and not part.thought)
    calls = [part.function_call for part in content.parts if part.function_call]
    tool_calls = tuple(
        ToolCall(
            id=call.id or f"call_{index}",
            name=call.name or "",  # the SDK types it as optional
            arguments=dict(call.args or {}),
        )
        for index, call in enumerate(calls)
    )
    usage = response.usage_metadata or types.GenerateContentResponseUsageMetadata()
    return LLMResponse(
        message=Message(
            role="assistant", content=text, tool_calls=tool_calls, provider_data=content
        ),
        input_tokens=usage.prompt_token_count or 0,
        # Thinking tokens are billed as output
        output_tokens=(usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
    )
