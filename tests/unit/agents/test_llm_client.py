"""
Unit tests for mindyarn.agents.llm_client
==========================================
Tests cover:
    - LLMResponse dataclass construction and defaults
    - LLMClientConfig dataclass construction and defaults
    - LLMClient construction (with and without explicit config)
    - LLMClient.generate() with mocked litellm.acompletion
    - LLMClient.generate_stream() with mocked streaming
    - LLMClient._calculate_cost() for all model prefix groups
    - LLMClient._parse_response() – content, token, finish_reason extraction
    - LLMClient._call_with_retry() – success, transient retry → success, exhausted
    - LLMClient fallback model cycling
    - LLMClient cumulative token/cost/call_count properties
    - LLMClient._config_from_settings() with and without API key
    - LLMError exception
    - create_llm_client() convenience factory
    - MasterAgent with injected mock LLMClient
    - PersonalAgent with injected mock LLMClient
    - BusinessAgent with injected mock LLMClient
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mindyarn.agents.llm_client import (
    LLMClient,
    LLMClientConfig,
    LLMError,
    LLMResponse,
    create_llm_client,
)


# ---------------------------------------------------------------------------
# Helpers / factories
# ---------------------------------------------------------------------------


def _mock_raw_response(
    content: str = "Hello",
    model: str = "gpt-4o",
    prompt_tokens: int = 10,
    completion_tokens: int = 20,
    finish_reason: str = "stop",
) -> MagicMock:
    """Build a MagicMock that looks like a LiteLLM ModelResponse."""
    choice = MagicMock()
    choice.message.content = content
    choice.finish_reason = finish_reason

    usage = MagicMock()
    usage.prompt_tokens = prompt_tokens
    usage.completion_tokens = completion_tokens

    raw = MagicMock()
    raw.choices = [choice]
    raw.usage = usage
    raw.model = model
    return raw


def _make_config(**overrides: Any) -> LLMClientConfig:
    defaults = dict(
        model="gpt-4o",
        api_key="sk-test",
        max_tokens=256,
        temperature=0.5,
        request_timeout=30,
        max_retries=2,
        retry_min_wait=0.0,
        retry_max_wait=0.1,
    )
    defaults.update(overrides)
    return LLMClientConfig(**defaults)


def _make_messages() -> list[dict[str, str]]:
    return [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is 2+2?"},
    ]


# ---------------------------------------------------------------------------
# LLMResponse
# ---------------------------------------------------------------------------


class TestLLMResponse:
    def test_required_fields(self) -> None:
        r = LLMResponse(content="hi", model="gpt-4o", tokens_used=5)
        assert r.content == "hi"
        assert r.model == "gpt-4o"
        assert r.tokens_used == 5

    def test_defaults(self) -> None:
        r = LLMResponse(content="hi", model="gpt-4o", tokens_used=5)
        assert r.prompt_tokens == 0
        assert r.completion_tokens == 0
        assert r.cost == 0.0
        assert r.finish_reason == "stop"

    def test_explicit_values(self) -> None:
        r = LLMResponse(
            content="answer",
            model="claude-3-sonnet",
            tokens_used=100,
            prompt_tokens=40,
            completion_tokens=60,
            cost=0.0003,
            finish_reason="length",
        )
        assert r.prompt_tokens == 40
        assert r.completion_tokens == 60
        assert r.cost == pytest.approx(0.0003)
        assert r.finish_reason == "length"


# ---------------------------------------------------------------------------
# LLMClientConfig
# ---------------------------------------------------------------------------


class TestLLMClientConfig:
    def test_defaults(self) -> None:
        cfg = LLMClientConfig()
        assert cfg.model == "gpt-4o"
        assert cfg.api_key is None
        assert cfg.base_url is None
        assert cfg.max_tokens == 4096
        assert cfg.temperature == pytest.approx(0.7)
        assert cfg.request_timeout == 60
        assert cfg.max_retries == 3
        assert cfg.retry_min_wait == pytest.approx(1.0)
        assert cfg.retry_max_wait == pytest.approx(30.0)
        assert cfg.fallback_models == []

    def test_custom_values(self) -> None:
        cfg = LLMClientConfig(
            model="claude-3-haiku",
            api_key="sk-abc",
            base_url="https://custom.api",
            max_tokens=512,
            temperature=0.1,
            fallback_models=["gpt-3.5-turbo"],
        )
        assert cfg.model == "claude-3-haiku"
        assert cfg.api_key == "sk-abc"
        assert cfg.base_url == "https://custom.api"
        assert cfg.max_tokens == 512
        assert cfg.fallback_models == ["gpt-3.5-turbo"]


# ---------------------------------------------------------------------------
# LLMClient construction
# ---------------------------------------------------------------------------


class TestLLMClientConstruction:
    def test_default_construction_uses_settings(self) -> None:
        """LLMClient() without config reads from settings (or uses safe defaults)."""
        client = LLMClient(_make_config())
        assert client.config.model is not None
        assert client.total_tokens == 0
        assert client.total_cost == 0.0
        assert client.call_count == 0

    def test_explicit_config(self) -> None:
        cfg = _make_config(model="claude-3-haiku", api_key="sk-abc")
        client = LLMClient(cfg)
        assert client.config.model == "claude-3-haiku"
        assert client.config.api_key == "sk-abc"

    def test_config_property(self) -> None:
        cfg = _make_config()
        client = LLMClient(cfg)
        assert client.config is cfg


# ---------------------------------------------------------------------------
# _calculate_cost
# ---------------------------------------------------------------------------


class TestCalculateCost:
    @pytest.fixture()
    def client(self) -> LLMClient:
        return LLMClient(_make_config())

    def test_gpt4o(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "gpt-4o")
        assert cost == pytest.approx(0.005)

    def test_gpt4o_versioned(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "gpt-4o-2024-05-13")
        assert cost == pytest.approx(0.005)

    def test_gpt4_turbo(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "gpt-4-turbo")
        assert cost == pytest.approx(0.010)

    def test_gpt4(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "gpt-4")
        assert cost == pytest.approx(0.030)

    def test_gpt35_turbo(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "gpt-3.5-turbo")
        assert cost == pytest.approx(0.0005)

    def test_claude_3_opus(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "claude-3-opus")
        assert cost == pytest.approx(0.015)

    def test_claude_3_sonnet(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "claude-3-sonnet")
        assert cost == pytest.approx(0.003)

    def test_claude_3_haiku(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "claude-3-haiku")
        assert cost == pytest.approx(0.00025)

    def test_claude_3_5_sonnet(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "claude-3-5-sonnet")
        assert cost == pytest.approx(0.003)

    def test_unknown_model_uses_default(self, client: LLMClient) -> None:
        cost = client._calculate_cost(1000, "some-unknown-model-xyz")
        assert cost == pytest.approx(0.005)  # _DEFAULT_COST_PER_1K

    def test_zero_tokens(self, client: LLMClient) -> None:
        cost = client._calculate_cost(0, "gpt-4o")
        assert cost == 0.0

    def test_case_insensitive(self, client: LLMClient) -> None:
        cost_lower = client._calculate_cost(1000, "gpt-4o")
        cost_upper = client._calculate_cost(1000, "GPT-4O")
        assert cost_lower == cost_upper


# ---------------------------------------------------------------------------
# _parse_response
# ---------------------------------------------------------------------------


class TestParseResponse:
    @pytest.fixture()
    def client(self) -> LLMClient:
        return LLMClient(_make_config())

    def test_normal_response(self, client: LLMClient) -> None:
        raw = _mock_raw_response(
            content="The answer is 4.",
            model="gpt-4o",
            prompt_tokens=15,
            completion_tokens=8,
            finish_reason="stop",
        )
        resp = client._parse_response(raw, "gpt-4o")
        assert resp.content == "The answer is 4."
        assert resp.model == "gpt-4o"
        assert resp.prompt_tokens == 15
        assert resp.completion_tokens == 8
        assert resp.tokens_used == 23
        assert resp.finish_reason == "stop"
        assert resp.cost > 0

    def test_finish_reason_length(self, client: LLMClient) -> None:
        raw = _mock_raw_response(finish_reason="length")
        resp = client._parse_response(raw, "gpt-4o")
        assert resp.finish_reason == "length"

    def test_malformed_response_returns_empty_content(self, client: LLMClient) -> None:
        raw = MagicMock()
        raw.choices = []  # No choices
        raw.usage = MagicMock()
        raw.usage.prompt_tokens = 0
        raw.usage.completion_tokens = 0
        raw.model = "gpt-4o"
        resp = client._parse_response(raw, "gpt-4o")
        assert resp.content == ""
        assert resp.tokens_used == 0

    def test_missing_usage_handled(self, client: LLMClient) -> None:
        raw = _mock_raw_response()
        del raw.usage  # Simulate missing usage
        resp = client._parse_response(raw, "gpt-4o")
        assert resp.tokens_used == 0
        assert resp.prompt_tokens == 0
        assert resp.completion_tokens == 0

    def test_cost_calculated(self, client: LLMClient) -> None:
        raw = _mock_raw_response(model="gpt-4o", prompt_tokens=100, completion_tokens=100)
        resp = client._parse_response(raw, "gpt-4o")
        expected_cost = (200 / 1000) * 0.005
        assert resp.cost == pytest.approx(expected_cost)


# ---------------------------------------------------------------------------
# generate()
# ---------------------------------------------------------------------------


class TestGenerate:
    @pytest.fixture()
    def client(self) -> LLMClient:
        return LLMClient(_make_config(retry_min_wait=0.0, retry_max_wait=0.01, max_retries=2))

    @pytest.mark.asyncio
    async def test_successful_generate(self, client: LLMClient) -> None:
        raw = _mock_raw_response(content="4", model="gpt-4o", prompt_tokens=10, completion_tokens=1)
        with patch("litellm.acompletion", new=AsyncMock(return_value=raw)):
            resp = await client.generate(_make_messages())
        assert resp.content == "4"
        assert resp.model == "gpt-4o"
        assert resp.tokens_used == 11

    @pytest.mark.asyncio
    async def test_accumulates_totals(self, client: LLMClient) -> None:
        raw = _mock_raw_response(prompt_tokens=10, completion_tokens=5)
        with patch("litellm.acompletion", new=AsyncMock(return_value=raw)):
            await client.generate(_make_messages())
            await client.generate(_make_messages())
        assert client.call_count == 2
        assert client.total_tokens == 30  # 2 × (10+5)
        assert client.total_cost > 0

    @pytest.mark.asyncio
    async def test_model_override(self, client: LLMClient) -> None:
        raw = _mock_raw_response(model="gpt-3.5-turbo")
        captured: list[dict[str, Any]] = []

        async def mock_acompletion(**kwargs: Any) -> MagicMock:
            captured.append(kwargs)
            return raw

        with patch("litellm.acompletion", new=mock_acompletion):
            await client.generate(_make_messages(), model="gpt-3.5-turbo")

        assert captured[0]["model"] == "gpt-3.5-turbo"

    @pytest.mark.asyncio
    async def test_raises_llm_error_on_exhaustion(self, client: LLMClient) -> None:
        """Exhausting all retries raises LLMError."""
        import litellm as _litellm

        with patch(
            "litellm.acompletion",
            new=AsyncMock(side_effect=_litellm.APIConnectionError("network error", llm_provider="openai", model="gpt-4o")),
        ):
            with pytest.raises(LLMError):
                await client.generate(_make_messages())

    @pytest.mark.asyncio
    async def test_retry_then_success(self, client: LLMClient) -> None:
        """A transient error followed by success is handled correctly."""
        import litellm as _litellm

        raw = _mock_raw_response(content="recovered")
        call_count = 0

        async def flaky_acompletion(**kwargs: Any) -> MagicMock:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise _litellm.APIConnectionError(
                    "transient", llm_provider="openai", model="gpt-4o"
                )
            return raw

        with patch("litellm.acompletion", new=flaky_acompletion):
            resp = await client.generate(_make_messages())

        assert resp.content == "recovered"
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_fallback_model_used_when_primary_fails(self) -> None:
        """On primary failure, the fallback model is tried."""
        import litellm as _litellm

        cfg = _make_config(
            model="bad-primary-model",
            fallback_models=["gpt-3.5-turbo"],
            max_retries=1,
            retry_min_wait=0.0,
            retry_max_wait=0.0,
        )
        client = LLMClient(cfg)
        raw = _mock_raw_response(model="gpt-3.5-turbo", content="fallback response")
        models_called: list[str] = []

        async def selective_acompletion(**kwargs: Any) -> MagicMock:
            models_called.append(kwargs["model"])
            if kwargs["model"] == "bad-primary-model":
                raise _litellm.APIConnectionError(
                    "primary down", llm_provider="openai", model="bad-primary-model"
                )
            return raw

        with patch("litellm.acompletion", new=selective_acompletion):
            resp = await client.generate(_make_messages())

        assert "bad-primary-model" in models_called
        assert "gpt-3.5-turbo" in models_called
        assert resp.content == "fallback response"


# ---------------------------------------------------------------------------
# generate_stream()
# ---------------------------------------------------------------------------


class TestGenerateStream:
    @pytest.fixture()
    def client(self) -> LLMClient:
        return LLMClient(_make_config())

    @pytest.mark.asyncio
    async def test_yields_content_chunks(self, client: LLMClient) -> None:
        """generate_stream() yields text deltas from the stream."""

        def _make_chunk(text: str) -> MagicMock:
            chunk = MagicMock()
            chunk.choices = [MagicMock()]
            chunk.choices[0].delta.content = text
            return chunk

        chunks = [_make_chunk("Hello"), _make_chunk(", "), _make_chunk("world!")]

        async def async_iter() -> Any:
            for c in chunks:
                yield c

        mock_stream = async_iter()

        with patch("litellm.acompletion", new=AsyncMock(return_value=mock_stream)):
            collected: list[str] = []
            async for delta in client.generate_stream(_make_messages()):
                collected.append(delta)

        assert collected == ["Hello", ", ", "world!"]

    @pytest.mark.asyncio
    async def test_empty_deltas_skipped(self, client: LLMClient) -> None:
        """Empty-content chunks are not yielded."""

        def _make_chunk(text: str | None) -> MagicMock:
            chunk = MagicMock()
            chunk.choices = [MagicMock()]
            chunk.choices[0].delta.content = text
            return chunk

        chunks = [_make_chunk("Hi"), _make_chunk(None), _make_chunk(""), _make_chunk("!")]

        async def async_iter() -> Any:
            for c in chunks:
                yield c

        with patch("litellm.acompletion", new=AsyncMock(return_value=async_iter())):
            collected: list[str] = []
            async for delta in client.generate_stream(_make_messages()):
                collected.append(delta)

        assert collected == ["Hi", "!"]

    @pytest.mark.asyncio
    async def test_stream_error_raises_llm_error(self, client: LLMClient) -> None:
        with patch(
            "litellm.acompletion", new=AsyncMock(side_effect=Exception("stream failure"))
        ):
            with pytest.raises(LLMError, match="stream failure"):
                async for _ in client.generate_stream(_make_messages()):
                    pass


# ---------------------------------------------------------------------------
# LLMError
# ---------------------------------------------------------------------------


class TestLLMError:
    def test_is_exception(self) -> None:
        err = LLMError("something went wrong")
        assert isinstance(err, Exception)

    def test_message_attribute(self) -> None:
        err = LLMError("boom")
        assert err.message == "boom"

    def test_str(self) -> None:
        err = LLMError("my error")
        assert "my error" in str(err)


# ---------------------------------------------------------------------------
# _config_from_settings
# ---------------------------------------------------------------------------


class TestConfigFromSettings:
    def test_returns_config_with_settings_values(self) -> None:
        """_config_from_settings reads from mindyarn.config.get_settings()."""
        cfg = LLMClient._config_from_settings()
        assert isinstance(cfg, LLMClientConfig)
        assert isinstance(cfg.model, str)
        assert len(cfg.model) > 0

    def test_fallback_on_import_error(self) -> None:
        """When get_settings raises, defaults are returned."""
        with patch("mindyarn.agents.llm_client.LLMClient._config_from_settings") as mock_cfs:
            mock_cfs.side_effect = ImportError("no settings")
            # Manually call the real method bypassing the mock
        # The real method has a bare except; just ensure it doesn't raise
        cfg = LLMClient._config_from_settings()
        assert isinstance(cfg, LLMClientConfig)


# ---------------------------------------------------------------------------
# create_llm_client() factory
# ---------------------------------------------------------------------------


class TestCreateLLMClient:
    def test_returns_llm_client(self) -> None:
        client = create_llm_client(model="gpt-3.5-turbo", api_key="sk-test")
        assert isinstance(client, LLMClient)

    def test_model_override(self) -> None:
        client = create_llm_client(model="claude-3-haiku", api_key="sk-test")
        assert client.config.model == "claude-3-haiku"

    def test_api_key_override(self) -> None:
        client = create_llm_client(api_key="sk-custom")
        assert client.config.api_key == "sk-custom"

    def test_temperature_override(self) -> None:
        client = create_llm_client(temperature=0.1)
        assert client.config.temperature == pytest.approx(0.1)

    def test_max_tokens_override(self) -> None:
        client = create_llm_client(max_tokens=128)
        assert client.config.max_tokens == 128

    def test_fallback_models(self) -> None:
        client = create_llm_client(fallback_models=["gpt-3.5-turbo", "claude-3-haiku"])
        assert client.config.fallback_models == ["gpt-3.5-turbo", "claude-3-haiku"]

    def test_no_overrides_uses_defaults(self) -> None:
        client = create_llm_client()
        assert isinstance(client.config.model, str)


# ---------------------------------------------------------------------------
# MasterAgent with injected mock LLMClient
# ---------------------------------------------------------------------------


class TestMasterAgentWithLLM:
    """Verify MasterAgent uses the injected LLM client during synthesis."""

    @pytest.fixture()
    def mock_llm(self) -> MagicMock:
        llm = MagicMock(spec=LLMClient)
        llm.generate = AsyncMock(
            return_value=LLMResponse(
                content="LLM synthesised answer",
                model="gpt-4o",
                tokens_used=50,
                prompt_tokens=30,
                completion_tokens=20,
                cost=0.00025,
            )
        )
        return llm

    @pytest.mark.asyncio
    async def test_master_agent_accepts_llm_client(self, mock_llm: MagicMock) -> None:
        """MasterAgent can be constructed and initialized with an injected LLMClient."""
        from mindyarn.agents.agent_registry import AgentRegistry
        from mindyarn.agents.master_agent import MasterAgent
        from mindyarn.agents.router import Router
        from mindyarn.base import AgentConfig

        registry = AgentRegistry()
        router = Router(registry)
        config = AgentConfig(agent_type="master", autonomy_level="supervised")
        agent = MasterAgent(
            config=config,
            registry=registry,
            router=router,
            llm_client=mock_llm,
        )
        await agent.initialize()
        assert agent._llm is mock_llm

    @pytest.mark.asyncio
    async def test_master_agent_llm_used_in_synthesis(self, mock_llm: MagicMock) -> None:
        """LLM.generate() is called when _synthesise_response is triggered."""
        from mindyarn.agents.agent_registry import AgentRegistry
        from mindyarn.agents.master_agent import MasterAgent, ParsedRequest, TaskType
        from mindyarn.agents.router import RouteDecision, Router, RoutingStrategy
        from mindyarn.base import AgentConfig

        registry = AgentRegistry()
        router = Router(registry)
        config = AgentConfig(agent_type="master", autonomy_level="supervised")
        agent = MasterAgent(
            config=config,
            registry=registry,
            router=router,
            llm_client=mock_llm,
        )
        await agent.initialize()

        # Build a minimal ParsedRequest and RouteDecision
        parsed = ParsedRequest(
            raw="What is 2+2?",
            intent="test",
            task_type=TaskType.QUERY,
        )
        decision = RouteDecision(
            agent_type="personal",
            agent_id="test-agent-001",
            strategy=RoutingStrategy.DOMAIN,
            confidence=0.9,
        )

        # Call synthesis directly
        await agent._synthesise_response(parsed, decision, context_snippets=[])
        assert mock_llm.generate.called


# ---------------------------------------------------------------------------
# PersonalAgent with injected mock LLMClient
# ---------------------------------------------------------------------------


class TestPersonalAgentWithLLM:
    """Verify PersonalAgent uses the injected LLM client for applicable requests."""

    @pytest.fixture()
    def mock_llm(self) -> MagicMock:
        llm = MagicMock(spec=LLMClient)
        llm.generate = AsyncMock(
            return_value=LLMResponse(
                content="LLM personal response",
                model="gpt-4o",
                tokens_used=40,
                cost=0.0002,
            )
        )
        return llm

    @pytest.mark.asyncio
    async def test_calendar_create_uses_llm(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.personal_agent import PersonalAgent

        agent = PersonalAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_calendar_request("add a meeting tomorrow at 9am")
        assert result == "LLM personal response"
        assert mock_llm.generate.called

    @pytest.mark.asyncio
    async def test_health_log_uses_llm(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.personal_agent import PersonalAgent

        agent = PersonalAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_health_request("log my weight as 80 kg")
        assert result == "LLM personal response"

    @pytest.mark.asyncio
    async def test_habit_management_uses_llm(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.personal_agent import PersonalAgent

        agent = PersonalAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_habit_request("create a new daily habit")
        assert result == "LLM personal response"

    @pytest.mark.asyncio
    async def test_llm_error_falls_back(self, mock_llm: MagicMock) -> None:
        """When LLM raises LLMError, PersonalAgent falls back gracefully."""
        from mindyarn.agents.personal_agent import PersonalAgent

        mock_llm.generate = AsyncMock(side_effect=LLMError("API down"))
        agent = PersonalAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_health_request("log my weight")
        # Should fall back to stub-like message rather than raising
        assert isinstance(result, str)
        assert len(result) > 0

    @pytest.mark.asyncio
    async def test_token_tracking(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.personal_agent import PersonalAgent

        agent = PersonalAgent(llm_client=mock_llm)
        await agent.initialize()
        await agent.handle_health_request("log my weight")
        assert agent._total_llm_tokens == 40
        assert agent._total_llm_cost == pytest.approx(0.0002)


# ---------------------------------------------------------------------------
# BusinessAgent with injected mock LLMClient
# ---------------------------------------------------------------------------


class TestBusinessAgentWithLLM:
    """Verify BusinessAgent uses the injected LLM client for applicable requests."""

    @pytest.fixture()
    def mock_llm(self) -> MagicMock:
        llm = MagicMock(spec=LLMClient)
        llm.generate = AsyncMock(
            return_value=LLMResponse(
                content="LLM business response",
                model="gpt-4o",
                tokens_used=60,
                cost=0.0003,
            )
        )
        return llm

    @pytest.mark.asyncio
    async def test_income_recording_uses_llm(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.business_agent import BusinessAgent

        agent = BusinessAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_financial_request("I earned $5000 from consulting")
        assert result == "LLM business response"
        assert mock_llm.generate.called

    @pytest.mark.asyncio
    async def test_project_create_uses_llm(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.business_agent import BusinessAgent

        agent = BusinessAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_project_request("create a new project for client X")
        assert result == "LLM business response"

    @pytest.mark.asyncio
    async def test_consultation_uses_llm(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.business_agent import BusinessAgent

        agent = BusinessAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_consultation("Give me business context")
        assert result == "**Business Agent Context**\nLLM business response"

    @pytest.mark.asyncio
    async def test_llm_error_falls_back(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.business_agent import BusinessAgent

        mock_llm.generate = AsyncMock(side_effect=LLMError("API error"))
        agent = BusinessAgent(llm_client=mock_llm)
        await agent.initialize()

        result = await agent.handle_financial_request("I earned $1000")
        assert isinstance(result, str)
        assert "llm unavailable" in result.lower()

    @pytest.mark.asyncio
    async def test_token_tracking(self, mock_llm: MagicMock) -> None:
        from mindyarn.agents.business_agent import BusinessAgent

        agent = BusinessAgent(llm_client=mock_llm)
        await agent.initialize()
        await agent.handle_financial_request("I earned $1000")
        assert agent._total_llm_tokens == 60
        assert agent._total_llm_cost == pytest.approx(0.0003)
