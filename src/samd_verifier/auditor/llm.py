from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional, Protocol

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    BadRequestError,
    InternalServerError,
    RateLimitError,
)


class StructuredLLMClient(Protocol):
    """Minimal async structured-output LLM protocol (Dependency Inversion boundary)."""

    async def parse(
        self,
        *,
        messages: list[dict[str, Any]],
        response_format: type[Any],
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
    ) -> Any: ...

    async def close(self) -> None: ...


class OpenAILLMClient:
    """OpenAI-compatible structured-output client with semaphore concurrency & exponential backoff."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        max_concurrency: int = 4,
        client_cls: Callable[..., Any] = AsyncOpenAI,
    ) -> None:
        self.model = model
        self._semaphore = asyncio.Semaphore(max_concurrency)
        client_kwargs: dict[str, Any] = {"api_key": api_key}
        if base_url:
            client_kwargs["base_url"] = base_url
        self._client = client_cls(**client_kwargs)

    async def _call_with_retry(self, parse_kwargs: dict[str, Any]) -> Any:
        async with self._semaphore:
            for attempt in range(3):
                try:
                    return await self._client.beta.chat.completions.parse(**parse_kwargs)
                except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(1.5 * (2**attempt))
        raise RuntimeError("Unreachable retry state.")

    async def parse(
        self,
        *,
        messages: list[dict[str, Any]],
        response_format: type[Any],
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
    ) -> Any:
        parse_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "response_format": response_format,
        }
        if self.model.startswith(("gpt-4", "gpt-3.5")):
            parse_kwargs["temperature"] = 0.0
        if tools:
            parse_kwargs["tools"] = tools
            parse_kwargs["tool_choice"] = tool_choice or "auto"

        try:
            return await self._call_with_retry(parse_kwargs)
        except BadRequestError:
            if not tools:
                raise
            # Graceful fallback for OpenAI-compatible endpoints disallowing tools + response_format together
            parse_kwargs.pop("tools", None)
            parse_kwargs.pop("tool_choice", None)
            return await self._call_with_retry(parse_kwargs)

    async def close(self) -> None:
        await self._client.close()
