"""LLM 客户端单元测试。

覆盖 call_llm、call_llm_structured、generate_embedding、客户端单例。
所有测试使用 mock，不依赖真实 API。
"""

from __future__ import annotations

import json
import logging
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agents.llm_client import (
    EmbeddingDimensionError,
    _get_embedding_client,
    _get_llm_client,
    _routed_model,
    call_llm,
    call_llm_structured,
    create_embedding_client,
    create_llm_client,
    generate_embedding,
)
from services.provider_credentials import (
    CredentialContext,
    CredentialUnavailableError,
    credential_scope,
)

# ============================================================================
# 客户端单例
# ============================================================================


class TestClientSingleton:
    """单例模式测试。"""

    def test_get_llm_client_requires_user_credential(self):
        with pytest.raises(CredentialUnavailableError):
            _get_llm_client()

    def test_get_embedding_client_requires_user_credential(self):
        with pytest.raises(CredentialUnavailableError):
            _get_embedding_client()

    def test_create_llm_client_is_alias(self):
        with pytest.raises(CredentialUnavailableError):
            create_llm_client()

    def test_create_embedding_client_is_alias(self):
        with pytest.raises(CredentialUnavailableError):
            create_embedding_client()

    def test_llm_client_uses_user_endpoint(self):
        generation = CredentialContext(
            credential_id=uuid.uuid4(), version=1, provider="deepseek",
            purpose="generation", endpoint="https://api.deepseek.com/v1",
            model="deepseek-chat", api_key="test-user-key",
        )
        with credential_scope(generation, None):
            c = _get_llm_client()
        assert generation.endpoint in str(c.base_url)

    def test_embedding_client_uses_user_endpoint(self):
        embedding = CredentialContext(
            credential_id=uuid.uuid4(), version=1, provider="dashscope",
            purpose="embedding", endpoint="https://dashscope.aliyuncs.com/compatible-mode/v1",
            model="text-embedding-v4", api_key="test-user-key",
        )
        with credential_scope(None, embedding):
            c = _get_embedding_client()
        assert embedding.endpoint in str(c.base_url)

    def test_node_model_routing_prefers_explicit_then_route_then_default(self):
        settings = MagicMock(
            llm_model="default-model",
            llm_coder_model="coder-model",
            llm_module_model="module-model",
        )
        assert _routed_model(settings, "explicit-model", "coder") == "explicit-model"
        assert _routed_model(settings, None, "coder") == "coder-model"
        assert _routed_model(settings, None, "module:frames") == "module-model"
        assert _routed_model(settings, None, None) == "default-model"


# ============================================================================
# call_llm
# ============================================================================


class TestCallLLM:
    """call_llm 函数测试。"""

    @pytest.mark.asyncio
    async def test_normal_text_response(self, mock_llm_client):
        """正常文本响应应返回 content。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = "这是一段 LLM 回复"
        message.tool_calls = None
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 100
        mock_response.usage.completion_tokens = 50
        mock_response.usage.total_tokens = 150

        mock_llm_client.chat.completions.create.return_value = mock_response

        result = await call_llm(
            system_prompt="你是助手",
            user_message="你好",
            temperature=0.3,
        )

        assert result["content"] == "这是一段 LLM 回复"
        assert result["tool_calls"] == []
        assert result["usage"]["input"] == 100
        assert result["usage"]["output"] == 50

    @pytest.mark.asyncio
    async def test_tool_call_response(self, mock_llm_client):
        """function calling 响应应正确解析 tool_calls。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = None

        tc = MagicMock()
        tc.id = "call_001"
        tc.function.name = "output_structured_result"
        tc.function.arguments = json.dumps({"key": "value", "number": 42})
        message.tool_calls = [tc]

        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 200
        mock_response.usage.completion_tokens = 100
        mock_response.usage.total_tokens = 300

        mock_llm_client.chat.completions.create.return_value = mock_response

        result = await call_llm(
            system_prompt="你是助手",
            user_message="输出 JSON",
            tools=[{"type": "function", "function": {"name": "test", "parameters": {}}}],
        )

        assert result["content"] is None
        assert len(result["tool_calls"]) == 1
        assert result["tool_calls"][0]["name"] == "output_structured_result"
        assert result["tool_calls"][0]["arguments"] == {"key": "value", "number": 42}

    @pytest.mark.asyncio
    async def test_empty_choices_returns_empty(self, mock_llm_client):
        """LLM 返回空 choices 时应安全降级。"""
        mock_response = MagicMock()
        mock_response.choices = []
        mock_llm_client.chat.completions.create.return_value = mock_response

        result = await call_llm(
            system_prompt="助手",
            user_message="测试",
        )

        assert result["content"] is None
        assert result["tool_calls"] == []
        assert result["usage"]["input"] == 0

    @pytest.mark.asyncio
    async def test_json_parse_error_in_tool_calls(self, mock_llm_client):
        """tool_calls 中 JSON 解析失败时应回退为 raw。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = None

        tc = MagicMock()
        tc.id = "call_001"
        tc.function.name = "test_tool"
        tc.function.arguments = "not valid json {{{"
        message.tool_calls = [tc]

        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15

        mock_llm_client.chat.completions.create.return_value = mock_response

        result = await call_llm(
            system_prompt="助手",
            user_message="测试",
            tools=[{"type": "function", "function": {"name": "test", "parameters": {}}}],
        )

        assert len(result["tool_calls"]) == 1
        assert result["tool_calls"][0]["arguments"] == {"raw": "not valid json {{{"}

    @pytest.mark.asyncio
    async def test_custom_model_override(self, mock_llm_client):
        """自定义 model 参数应传递给 API。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = "ok"
        message.tool_calls = None
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        await call_llm(
            system_prompt="助手",
            user_message="测试",
            model="custom-model-name",
        )

        call_kwargs = mock_llm_client.chat.completions.create.call_args
        assert call_kwargs is not None
        # 验证 model 参数被传递
        called_model = call_kwargs[1].get("model") if call_kwargs[1] else None
        assert called_model == "custom-model-name"

    @pytest.mark.asyncio
    async def test_no_tools_passed(self, mock_llm_client):
        """不传 tools 时，请求应不含 tool_choice。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = "ok"
        message.tool_calls = None
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        await call_llm(system_prompt="助手", user_message="测试")

        call_kwargs = mock_llm_client.chat.completions.create.call_args
        # 不应包含 tools 参数
        if call_kwargs and call_kwargs[1]:
            assert "tools" not in call_kwargs[1]

    @pytest.mark.asyncio
    async def test_max_tokens_default(self, mock_llm_client):
        """默认 max_tokens 应为 4096。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = "ok"
        message.tool_calls = None
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        await call_llm(system_prompt="助手", user_message="测试")

        call_kwargs = mock_llm_client.chat.completions.create.call_args
        if call_kwargs and call_kwargs[1]:
            assert call_kwargs[1].get("max_tokens") == 4096


# ============================================================================
# call_llm_structured
# ============================================================================


class TestCallLLMStructured:
    """call_llm_structured 函数测试。"""

    @pytest.mark.asyncio
    async def test_normal_structured_output(self, mock_llm_client):
        """正常结构化输出应正确解析。"""
        expected = {
            "name": "test",
            "items": [{"id": 1, "value": "hello"}],
            "count": 42,
        }

        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = None
        tc = MagicMock()
        tc.id = "call_001"
        tc.function.name = "output_structured_result"
        tc.function.arguments = json.dumps(expected)
        message.tool_calls = [tc]
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 100
        mock_response.usage.completion_tokens = 50
        mock_response.usage.total_tokens = 150

        mock_llm_client.chat.completions.create.return_value = mock_response

        result = await call_llm_structured(
            system_prompt="你是助手",
            user_message="输出结构化数据",
            output_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "items": {"type": "array"},
                    "count": {"type": "integer"},
                },
            },
        )

        assert result == expected
        assert result["name"] == "test"
        assert result["count"] == 42

    @pytest.mark.asyncio
    async def test_uses_tool_choice_forced(self, mock_llm_client):
        """应将 output_schema 注入 system prompt（不使用 function calling）。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = json.dumps({"ok": True})
        message.tool_calls = None
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        await call_llm_structured(
            system_prompt="助手",
            user_message="测试",
            output_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
        )

        call_kwargs = mock_llm_client.chat.completions.create.call_args
        if call_kwargs and call_kwargs[1]:
            # 新版不传 tools/tool_choice，output_schema 注入到 system prompt 的 messages 中
            tools = call_kwargs[1].get("tools")
            tool_choice = call_kwargs[1].get("tool_choice")
            assert tools is None, "不应使用 tools/function calling"
            assert tool_choice is None, "不应使用 tool_choice"
            # 验证 schema 出现在 messages 的 system prompt 中
            system_content = call_kwargs[1]["messages"][0]["content"]
            assert "ok" in system_content
            assert call_kwargs[1]["response_format"] == {"type": "json_object"}
            assert call_kwargs[1]["extra_body"] == {
                "thinking": {"type": "disabled"}
            }

    @pytest.mark.asyncio
    async def test_empty_choices_raises(self, mock_llm_client):
        """空 choices 应抛出 RuntimeError。"""
        mock_response = MagicMock()
        mock_response.choices = []
        mock_llm_client.chat.completions.create.return_value = mock_response

        with pytest.raises(RuntimeError, match="empty response"):
            await call_llm_structured(
                system_prompt="助手",
                user_message="测试",
                output_schema={"type": "object", "properties": {}},
            )

    @pytest.mark.asyncio
    async def test_no_tool_calls_raises(self, mock_llm_client):
        """非 JSON 内容且无 tool_calls 时，应在重试后抛出 RuntimeError。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = "I cannot do that"
        message.tool_calls = None
        # 需要设置 finish_reason 避免 MagicMock 被当作 "length"
        choice.finish_reason = "stop"
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        with pytest.raises(RuntimeError, match="Failed to parse"):
            await call_llm_structured(
                system_prompt="助手",
                user_message="测试",
                output_schema={"type": "object", "properties": {}},
            )

    @pytest.mark.asyncio
    async def test_truncated_retry_adds_compact_output_instruction(self, mock_llm_client):
        """截断重试应提示模型压缩输出，避免单纯放大响应造成浪费。"""
        first = MagicMock()
        first_choice = MagicMock()
        first_choice.message.content = '{"items": [bad'
        first_choice.message.tool_calls = None
        first_choice.finish_reason = "length"
        first.choices = [first_choice]
        first.usage = None

        second = MagicMock()
        second_choice = MagicMock()
        second_choice.message.content = '{"items": ["ok"]}'
        second_choice.message.tool_calls = None
        second_choice.finish_reason = "stop"
        second.choices = [second_choice]
        second.usage = MagicMock()
        second.usage.prompt_tokens = 1
        second.usage.completion_tokens = 1
        second.usage.total_tokens = 2

        mock_llm_client.chat.completions.create = AsyncMock(side_effect=[first, second])

        with (
            patch("agents.llm_client._log_usage") as log_usage,
            patch("services.telemetry.record_gateway_retry") as record_retry,
        ):
            result = await call_llm_structured(
                system_prompt="助手",
                user_message="测试",
                output_schema={"type": "object", "properties": {"items": {"type": "array"}}},
                max_tokens=8,
            )

        assert result == {"items": ["ok"]}
        assert log_usage.call_count == 2
        record_retry.assert_called_once_with(operation="structured", reason="length")
        second_call_messages = mock_llm_client.chat.completions.create.call_args_list[1].kwargs["messages"]
        assert "压缩 narration" in second_call_messages[-1]["content"]
        assert mock_llm_client.chat.completions.create.call_args_list[0].kwargs["max_tokens"] == 8
        assert mock_llm_client.chat.completions.create.call_args_list[1].kwargs["max_tokens"] == 16

    @pytest.mark.asyncio
    async def test_malformed_json_with_stop_reason_is_retried(self, mock_llm_client):
        """可解析的 JSON 外壳即使 finish_reason=stop 也应进行一次修复重试。"""
        first = MagicMock()
        first_choice = MagicMock()
        first_choice.message.content = '{"items": [1 2]}'
        first_choice.message.tool_calls = None
        first_choice.finish_reason = "stop"
        first.choices = [first_choice]
        first.usage = None

        second = MagicMock()
        second_choice = MagicMock()
        second_choice.message.content = '{"items": [1, 2]}'
        second_choice.message.tool_calls = None
        second_choice.finish_reason = "stop"
        second.choices = [second_choice]
        second.usage = MagicMock()
        second.usage.prompt_tokens = 1
        second.usage.completion_tokens = 1
        second.usage.total_tokens = 2

        mock_llm_client.chat.completions.create = AsyncMock(side_effect=[first, second])

        with (
            patch("agents.llm_client._log_usage") as log_usage,
            patch("services.telemetry.record_gateway_retry") as record_retry,
        ):
            result = await call_llm_structured(
                system_prompt="助手",
                user_message="测试",
                output_schema={"type": "object", "properties": {"items": {"type": "array"}}},
                max_tokens=8,
            )

        assert result == {"items": [1, 2]}
        assert log_usage.call_count == 2
        record_retry.assert_called_once_with(operation="structured", reason="parse_error")
        assert mock_llm_client.chat.completions.create.call_args_list[0].kwargs["max_tokens"] == 8
        assert mock_llm_client.chat.completions.create.call_args_list[1].kwargs["max_tokens"] == 8

    @pytest.mark.asyncio
    async def test_json_parse_failure_raises(self, mock_llm_client):
        """tool_calls 中的 JSON 解析失败应抛出 RuntimeError。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = None
        tc = MagicMock()
        tc.id = "call_001"
        tc.function.name = "output_structured_result"
        tc.function.arguments = "not json {{{"  # 无效 JSON
        message.tool_calls = [tc]
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        with pytest.raises(RuntimeError, match="Failed to parse"):
            await call_llm_structured(
                system_prompt="助手",
                user_message="测试",
                output_schema={"type": "object", "properties": {}},
            )

    @pytest.mark.asyncio
    async def test_default_max_tokens(self, mock_llm_client):
        """默认 max_tokens 应为 8192。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = None
        tc = MagicMock()
        tc.id = "call_001"
        tc.function.name = "output_structured_result"
        tc.function.arguments = json.dumps({"ok": True})
        message.tool_calls = [tc]
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        await call_llm_structured(
            system_prompt="助手",
            user_message="测试",
            output_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
        )

        call_kwargs = mock_llm_client.chat.completions.create.call_args
        if call_kwargs and call_kwargs[1]:
            assert call_kwargs[1].get("max_tokens") == 8192

    @pytest.mark.asyncio
    async def test_temperature_default(self, mock_llm_client):
        """默认 temperature 应为 0.2。"""
        mock_response = MagicMock()
        choice = MagicMock()
        message = MagicMock()
        message.content = None
        tc = MagicMock()
        tc.id = "call_001"
        tc.function.name = "output_structured_result"
        tc.function.arguments = json.dumps({"x": 1})
        message.tool_calls = [tc]
        choice.message = message
        mock_response.choices = [choice]
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 1
        mock_response.usage.completion_tokens = 1
        mock_response.usage.total_tokens = 2

        mock_llm_client.chat.completions.create.return_value = mock_response

        await call_llm_structured(
            system_prompt="助手",
            user_message="测试",
            output_schema={"type": "object", "properties": {"x": {"type": "integer"}}},
        )

        call_kwargs = mock_llm_client.chat.completions.create.call_args
        if call_kwargs and call_kwargs[1]:
            assert call_kwargs[1].get("temperature") == 0.2

    @pytest.mark.asyncio
    async def test_parse_failure_does_not_log_or_raise_model_content(
        self, mock_llm_client, caplog
    ):
        secret_content = '{"lesson": TOP-SECRET-PROMPT}'
        response = MagicMock()
        choice = MagicMock()
        choice.message.content = secret_content
        choice.message.tool_calls = None
        choice.finish_reason = "stop"
        response.choices = [choice]
        response.usage = None
        mock_llm_client.chat.completions.create.return_value = response

        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError) as exc:
            await call_llm_structured(
                system_prompt="助手",
                user_message="测试",
                output_schema={"type": "object"},
            )

        assert "TOP-SECRET-PROMPT" not in caplog.text
        assert "TOP-SECRET-PROMPT" not in str(exc.value)


# ============================================================================
# generate_embedding
# ============================================================================


class TestGenerateEmbedding:
    """generate_embedding 函数测试。"""

    @pytest.mark.asyncio
    async def test_normal_embedding(self, mock_embedding_client):
        """正常 embedding 返回 float 列表。"""
        dim = 1024
        mock_response = MagicMock()
        embedding_data = MagicMock()
        embedding_data.embedding = [0.1] * dim
        mock_response.data = [embedding_data]
        mock_embedding_client.embeddings.create.return_value = mock_response

        result = await generate_embedding("测试文本")

        assert len(result) == dim
        assert all(isinstance(v, float) for v in result)

    @pytest.mark.asyncio
    async def test_empty_data_raises(self, mock_embedding_client):
        """空 data 应抛出 RuntimeError。"""
        mock_response = MagicMock()
        mock_response.data = []
        mock_embedding_client.embeddings.create.return_value = mock_response

        with pytest.raises(RuntimeError, match="empty"):
            await generate_embedding("测试")

    @pytest.mark.asyncio
    async def test_uses_configured_model(self, mock_embedding_client):
        """应使用配置中的 embedding_model。"""
        mock_response = MagicMock()
        embedding_data = MagicMock()
        embedding_data.embedding = [0.0] * 1024
        mock_response.data = [embedding_data]
        mock_embedding_client.embeddings.create.return_value = mock_response

        await generate_embedding("test")

        call_kwargs = mock_embedding_client.embeddings.create.call_args
        if call_kwargs and call_kwargs[1]:
            assert "model" in call_kwargs[1]
            assert call_kwargs[1]["input"] == "test"

    @pytest.mark.asyncio
    async def test_dimension_mismatch_raises_clear_error(self, mock_embedding_client):
        """Provider dimension drift must fail before pgvector insertion."""
        mock_response = MagicMock()
        embedding_data = MagicMock()
        embedding_data.embedding = [0.0] * 1536
        mock_response.data = [embedding_data]
        mock_embedding_client.embeddings.create.return_value = mock_response

        with pytest.raises(EmbeddingDimensionError, match="dimension mismatch"):
            await generate_embedding("test")


@pytest.mark.asyncio
async def test_single_structured_attempt_does_not_expand_an_invalid_fact_repair(mock_llm_client):
    response = MagicMock()
    choice = MagicMock()
    choice.message.content = '{"items": [1 2]}'
    choice.message.tool_calls = None
    choice.finish_reason = "stop"
    response.choices = [choice]
    response.usage = None
    mock_llm_client.chat.completions.create = AsyncMock(return_value=response)
    with patch("agents.llm_client._log_usage"), pytest.raises(RuntimeError, match="parse"):
        await call_llm_structured("assistant", "bounded fact repair", output_schema={"type": "object"},
                                  max_tokens=128, max_attempts=1)
    assert mock_llm_client.chat.completions.create.await_count == 1


@pytest.mark.asyncio
async def test_invalid_structured_retry_budget_is_rejected_before_client_access():
    with patch("agents.llm_client._get_llm_client", side_effect=AssertionError("I/O before validation")) as client:
        for attempts in (0, 3, True):
            with pytest.raises(ValueError):
                await call_llm_structured("assistant", "user", output_schema={}, max_attempts=attempts)
    client.assert_not_called()
