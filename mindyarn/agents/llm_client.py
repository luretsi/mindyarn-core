"""mindyarn.agents.llm_client – LiteLLM-based LLM client for MindYarn agents.

Provides a unified, async-first interface to multiple LLM providers (OpenAI,
Anthropic, OpenRouter, Ollama) via LiteLLM.  Every agent in the framework
uses this client rather than calling provider SDKs directly, ensuring:

* **Provider portability** – switching models requires only an env-var change.
* **Observability** – every call is logged with token counts and cost.
* **Resilience** – automatic retries with exponential back-off via Tenacity.
* **Streaming** – first-class ``AsyncGenerator`` streaming support.

Configuration
-------------
The client reads defaults from :class:`~mindyarn.config.LLMSettings` but
every parameter can be overridden per-call via ``**kwargs`` forwarded to
:func:`litellm.acompletion`.

Example::

    from mindyarn.agents.llm_client import LLMClient, LLMClientConfig

    client = LLMClient(LLMClientConfig(model="gpt-4o", api_key="sk-..."))
    response = await client.generate([
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is 2+2?"},
    ])
    print(response.content)   # "4"
    print(response.tokens_used)
    print(response.cost)
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

import litellm
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Cost table (approximate; update when provider pricing changes)
# ---------------------------------------------------------------------------

#: Approximate cost in USD per 1 000 tokens for known model prefixes.
#: The lookup uses ``str.startswith`` against model names so that versioned
#: identifiers like ``"gpt-4o-2024-05-13"`` still match.
_COST_PER_1K_TOKENS: list[tuple[str, float]] = [
    ("gpt-4o", 0.005),
    ("gpt-4-turbo", 0.010),
    ("gpt-4", 0.030),
    ("gpt-3.5-turbo", 0.0005),
    ("claude-3-opus", 0.015),
    ("claude-3-sonnet", 0.003),
    ("claude-3-haiku", 0.00025),
    ("claude-3-5-sonnet", 0.003),
    ("claude-3-5-haiku", 0.001),
    ("claude-sonnet", 0.003),
    ("claude-haiku", 0.00025),
    ("claude-opus", 0.015),
]

#: Default fallback rate when the model is not found in the table.
_DEFAULT_COST_PER_1K: float = 0.005


# ---------------------------------------------------------------------------
# Public data structures
# ---------------------------------------------------------------------------


@dataclass
class LLMResponse:
    """Structured result returned by :meth:`LLMClient.generate`.

    Attributes:
        content: The text produced by the model (first choice, finish reason
            checked).
        model: The model identifier returned by the provider.
        tokens_used: Total tokens consumed (prompt + completion).
        prompt_tokens: Tokens consumed by the prompt.
        completion_tokens: Tokens produced in the completion.
        cost: Estimated USD cost for the call.
        finish_reason: Provider finish reason (e.g. ``"stop"``, ``"length"``).
    """

    content: str
    model: str
    tokens_used: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    finish_reason: str = "stop"


@dataclass
class LLMClientConfig:
    """Construction-time configuration for :class:`LLMClient`.

    Attributes:
        model: LiteLLM model string (e.g. ``"gpt-4o"``, ``"claude-3-sonnet"``,
            ``"ollama/llama3"``).
        api_key: Provider API key.  When ``None`` the key is read from the
            environment variable expected by LiteLLM for the provider.
        base_url: Custom base URL for OpenRouter / Ollama / self-hosted
            endpoints.
        max_tokens: Hard cap on generated tokens per call.
        temperature: Sampling temperature in ``[0.0, 2.0]``.
        request_timeout: HTTP-level timeout in seconds.
        max_retries: How many times to retry on transient errors.
        retry_min_wait: Minimum back-off seconds before first retry.
        retry_max_wait: Maximum back-off seconds between retries.
        fallback_models: Ordered list of model strings to try when the primary
            model fails after all retries.
    """

    model: str = "gpt-4o"
    api_key: str | None = None
    base_url: str | None = None
    max_tokens: int = 4096
    temperature: float = 0.7
    request_timeout: int = 60
    max_retries: int = 3
    retry_min_wait: float = 1.0
    retry_max_wait: float = 30.0
    fallback_models: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Main client
# ---------------------------------------------------------------------------


class LLMClient:
    """Async LLM client wrapping LiteLLM with retry, streaming, and cost tracking.

    Args:
        config: Construction-time configuration.  When ``None`` a default
            :class:`LLMClientConfig` is constructed (reads from the MindYarn
            settings singleton when pydantic-settings is available).

    Example::

        client = LLMClient()
        response = await client.generate([
            {"role": "user", "content": "Hello!"},
        ])
        print(response.content)
    """

    def __init__(self, config: LLMClientConfig | None = None) -> None:
        if config is None:
            config = self._config_from_settings()
        self._config = config
        self._total_tokens: int = 0
        self._total_cost: float = 0.0
        self._call_count: int = 0
        logger.debug(
            "llm_client.created model=%s max_tokens=%s",
            self._config.model,
            self._config.max_tokens,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        stream: bool = False,
        model: str | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        """Generate a single (non-streaming) LLM response.

        Args:
            messages: OpenAI-style chat messages list, e.g.::

                [
                    {"role": "system", "content": "You are a helpful assistant."},
                    {"role": "user", "content": "What is 2+2?"},
                ]

            stream: When ``True``, the full stream is consumed internally and
                returned as a single :class:`LLMResponse`.  Use
                :meth:`generate_stream` when you need incremental chunks.
            model: Override the configured model for this call only.
            **kwargs: Additional keyword arguments forwarded verbatim to
                :func:`litellm.acompletion` (e.g. ``top_p``, ``stop``).

        Returns:
            A populated :class:`LLMResponse`.

        Raises:
            LLMError: On non-retryable provider errors or exhausted retries.
        """
        effective_model = model or self._config.model
        call_kwargs = self._build_call_kwargs(effective_model, **kwargs)

        logger.debug(
            "llm_client.generate model=%s messages=%s",
            effective_model,
            len(messages),
        )

        raw_response = await self._call_with_retry(messages, call_kwargs)
        response = self._parse_response(raw_response, effective_model)

        self._update_totals(response)
        logger.info(
            "llm_client.generate_complete model=%s tokens=%s cost=%.6f finish=%s",
            response.model,
            response.tokens_used,
            response.cost,
            response.finish_reason,
        )
        return response

    async def generate_stream(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[str, None]:
        """Stream LLM output as incremental text chunks.

        Each yielded string is a content delta from a single streaming chunk.
        The generator finishes when the stream is exhausted.

        Args:
            messages: OpenAI-style chat messages list.
            model: Override the configured model for this call only.
            **kwargs: Additional keyword arguments forwarded to
                :func:`litellm.acompletion` with ``stream=True``.

        Yields:
            Incremental content strings (deltas).

        Example::

            async for chunk in client.generate_stream(messages):
                print(chunk, end="", flush=True)
        """
        effective_model = model or self._config.model
        call_kwargs = self._build_call_kwargs(effective_model, stream=True, **kwargs)

        logger.debug(
            "llm_client.stream_start model=%s messages=%s",
            effective_model,
            len(messages),
        )

        try:
            raw_stream = await litellm.acompletion(messages=messages, **call_kwargs)
            async for chunk in raw_stream:
                delta = self._extract_chunk_content(chunk)
                if delta:
                    yield delta
        except Exception as exc:  # noqa: BLE001
            logger.error("llm_client.stream_error model=%s error=%s", effective_model, exc)
            raise LLMError(f"Streaming failed for model {effective_model!r}: {exc}") from exc

        logger.debug("llm_client.stream_complete model=%s", effective_model)

    @property
    def total_tokens(self) -> int:
        """Cumulative tokens consumed across all calls on this instance."""
        return self._total_tokens

    @property
    def total_cost(self) -> float:
        """Cumulative estimated USD cost across all calls on this instance."""
        return self._total_cost

    @property
    def call_count(self) -> int:
        """Number of ``generate`` calls completed successfully."""
        return self._call_count

    @property
    def config(self) -> LLMClientConfig:
        """The active :class:`LLMClientConfig`."""
        return self._config

    # ------------------------------------------------------------------
    # Cost calculation
    # ------------------------------------------------------------------

    def _calculate_cost(self, tokens: int, model: str) -> float:
        """Calculate approximate USD cost for *tokens* using *model*.

        Performs a prefix match against :data:`_COST_PER_1K_TOKENS`.  When no
        match is found the default rate is applied.

        Args:
            tokens: Total tokens consumed (prompt + completion).
            model: Model identifier string (may contain version suffix).

        Returns:
            Estimated USD cost as a float.
        """
        model_lower = model.lower()
        for prefix, rate in _COST_PER_1K_TOKENS:
            if model_lower.startswith(prefix):
                return (tokens / 1000) * rate
        return (tokens / 1000) * _DEFAULT_COST_PER_1K

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _config_from_settings() -> LLMClientConfig:
        """Build an :class:`LLMClientConfig` from the MindYarn settings singleton.

        Falls back to a bare default config if the settings module is
        unavailable (e.g. pydantic not installed).

        Returns:
            A :class:`LLMClientConfig` populated from ``mindyarn.config``.
        """
        try:
            from mindyarn.config import get_settings  # avoid circular import

            s = get_settings()
            llm = s.llm
            return LLMClientConfig(
                model=llm.model,
                api_key=llm.api_key,
                base_url=llm.base_url,
                max_tokens=llm.max_tokens,
                temperature=llm.temperature,
                request_timeout=llm.request_timeout,
            )
        except Exception:  # noqa: BLE001
            return LLMClientConfig()

    def _build_call_kwargs(self, model: str, **overrides: Any) -> dict[str, Any]:
        """Assemble keyword arguments for a LiteLLM call.

        Args:
            model: Resolved model string.
            **overrides: Caller-supplied overrides (highest priority).

        Returns:
            Dictionary of kwargs ready to unpack into ``litellm.acompletion``.
        """
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": self._config.max_tokens,
            "temperature": self._config.temperature,
            "timeout": self._config.request_timeout,
        }
        if self._config.api_key:
            kwargs["api_key"] = self._config.api_key
        if self._config.base_url:
            kwargs["base_url"] = self._config.base_url
        kwargs.update(overrides)
        return kwargs

    async def _call_with_retry(
        self,
        messages: list[dict[str, str]],
        call_kwargs: dict[str, Any],
    ) -> Any:
        """Call ``litellm.acompletion`` with retry / fallback logic.

        Attempts the primary model with exponential back-off, then cycles
        through :attr:`LLMClientConfig.fallback_models` on persistent failure.

        Args:
            messages: Chat messages.
            call_kwargs: Pre-built kwargs dict (includes ``"model"``).

        Returns:
            Raw LiteLLM response object.

        Raises:
            LLMError: When all models are exhausted.
        """
        primary_model = call_kwargs["model"]
        models_to_try = [primary_model] + list(self._config.fallback_models)
        last_exc: Exception | None = None

        for model in models_to_try:
            attempt_kwargs = {**call_kwargs, "model": model}
            try:
                async for attempt in AsyncRetrying(
                    retry=retry_if_exception_type(
                        (
                            litellm.APIConnectionError,
                            litellm.RateLimitError,
                            litellm.Timeout,
                            asyncio.TimeoutError,
                        )
                    ),
                    stop=stop_after_attempt(self._config.max_retries),
                    wait=wait_exponential(
                        min=self._config.retry_min_wait,
                        max=self._config.retry_max_wait,
                    ),
                    reraise=True,
                ):
                    with attempt:
                        logger.debug("llm_client.attempt model=%s", model)
                        return await litellm.acompletion(
                            messages=messages, **attempt_kwargs
                        )
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning(
                    "llm_client.model_failed model=%s error=%s next=%s",
                    model,
                    exc,
                    "fallback" if model != models_to_try[-1] else "none",
                )

        raise LLMError(
            f"All LLM models exhausted. Primary={primary_model!r}. "
            f"Last error: {last_exc}"
        ) from last_exc

    def _parse_response(self, raw: Any, model: str) -> LLMResponse:
        """Extract an :class:`LLMResponse` from the raw LiteLLM response.

        Args:
            raw: The object returned by ``litellm.acompletion``.
            model: The model that produced the response (for cost lookup).

        Returns:
            A populated :class:`LLMResponse`.
        """
        # Content
        content: str = ""
        finish_reason: str = "stop"
        try:
            choice = raw.choices[0]
            content = choice.message.content or ""
            finish_reason = choice.finish_reason or "stop"
        except (AttributeError, IndexError):
            logger.warning("llm_client.parse_response: unexpected response shape")

        # Token counts
        prompt_tokens: int = 0
        completion_tokens: int = 0
        try:
            usage = raw.usage
            prompt_tokens = int(usage.prompt_tokens or 0)
            completion_tokens = int(usage.completion_tokens or 0)
        except AttributeError:
            pass
        tokens_used = prompt_tokens + completion_tokens

        # Provider-reported model name (more precise than the call model)
        reported_model: str = model
        try:
            reported_model = raw.model or model
        except AttributeError:
            pass

        cost = self._calculate_cost(tokens_used, reported_model)

        return LLMResponse(
            content=content,
            model=reported_model,
            tokens_used=tokens_used,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost=cost,
            finish_reason=finish_reason,
        )

    def _update_totals(self, response: LLMResponse) -> None:
        """Accumulate totals from a completed call.

        Args:
            response: The parsed response whose counters to accumulate.
        """
        self._total_tokens += response.tokens_used
        self._total_cost += response.cost
        self._call_count += 1

    @staticmethod
    def _extract_chunk_content(chunk: Any) -> str:
        """Extract the content delta string from a streaming chunk.

        Args:
            chunk: A single streaming chunk from ``litellm.acompletion``.

        Returns:
            The delta string, or an empty string when no content is present.
        """
        try:
            return chunk.choices[0].delta.content or ""
        except (AttributeError, IndexError):
            return ""


# ---------------------------------------------------------------------------
# Exception
# ---------------------------------------------------------------------------


class LLMError(Exception):
    """Raised when the LLM call fails after all retries and fallbacks.

    Attributes:
        message: Human-readable error description.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# ---------------------------------------------------------------------------
# Convenience factory
# ---------------------------------------------------------------------------


def create_llm_client(
    model: str | None = None,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    fallback_models: list[str] | None = None,
) -> LLMClient:
    """Convenience factory to build an :class:`LLMClient` with selective overrides.

    When a parameter is ``None`` the value is taken from the MindYarn settings
    singleton (via :meth:`LLMClient._config_from_settings`).

    Args:
        model: Override the model from settings.
        api_key: Override the API key.
        base_url: Override the base URL.
        temperature: Override the sampling temperature.
        max_tokens: Override the maximum token limit.
        fallback_models: List of fallback model strings.

    Returns:
        A ready-to-use :class:`LLMClient`.
    """
    base_config = LLMClient._config_from_settings()
    config = LLMClientConfig(
        model=model or base_config.model,
        api_key=api_key or base_config.api_key,
        base_url=base_url or base_config.base_url,
        temperature=temperature if temperature is not None else base_config.temperature,
        max_tokens=max_tokens if max_tokens is not None else base_config.max_tokens,
        request_timeout=base_config.request_timeout,
        max_retries=base_config.max_retries,
        retry_min_wait=base_config.retry_min_wait,
        retry_max_wait=base_config.retry_max_wait,
        fallback_models=fallback_models or base_config.fallback_models,
    )
    return LLMClient(config)


__all__ = [
    "LLMClient",
    "LLMClientConfig",
    "LLMResponse",
    "LLMError",
    "create_llm_client",
]
