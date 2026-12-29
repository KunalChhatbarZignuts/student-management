"""Unit tests for the unified LLM client (OpenAI, Gemini, Ollama) and fallback."""

from unittest.mock import MagicMock, patch

from app.modules.ai.llm_client import generate_completion, is_llm_configured


def test_llm_disabled_returns_none():
    with patch("app.modules.ai.llm_client.settings") as mock_settings:
        mock_settings.LLM_ENABLED = False
        mock_settings.LLM_PROVIDER = "openai"
        mock_settings.LLM_API_KEY = "sk-test"
        assert is_llm_configured() is False
        assert generate_completion([{"role": "user", "content": "hi"}]) is None


def test_openai_completion_success():
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"choices": [{"message": {"content": "Hello from OpenAI!"}}]}

    with (
        patch("app.modules.ai.llm_client.settings") as mock_settings,
        patch("app.modules.ai.llm_client.httpx.post", return_value=mock_resp) as mock_post,
    ):
        mock_settings.LLM_ENABLED = True
        mock_settings.LLM_PROVIDER = "openai"
        mock_settings.LLM_API_KEY = "sk-test"
        mock_settings.LLM_MODEL = "gpt-4o-mini"
        mock_settings.LLM_BASE_URL = None
        mock_settings.LLM_TIMEOUT_SECONDS = 10.0

        reply = generate_completion([{"role": "user", "content": "hi"}], system_prompt="Be helpful")
        assert reply == "Hello from OpenAI!"
        mock_post.assert_called_once()


def test_gemini_completion_success():
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "Hello from Gemini!"}]}}]
    }

    with (
        patch("app.modules.ai.llm_client.settings") as mock_settings,
        patch("app.modules.ai.llm_client.httpx.post", return_value=mock_resp) as mock_post,
    ):
        mock_settings.LLM_ENABLED = True
        mock_settings.LLM_PROVIDER = "gemini"
        mock_settings.LLM_API_KEY = "AIza-test"
        mock_settings.LLM_MODEL = "gemini-2.0-flash"
        mock_settings.LLM_BASE_URL = None
        mock_settings.LLM_TIMEOUT_SECONDS = 10.0

        reply = generate_completion([{"role": "user", "content": "hi"}], system_prompt="Be helpful")
        assert reply == "Hello from Gemini!"
        mock_post.assert_called_once()


def test_ollama_completion_without_api_key():
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"message": {"content": "Hello from Ollama!"}}

    with (
        patch("app.modules.ai.llm_client.settings") as mock_settings,
        patch("app.modules.ai.llm_client.httpx.post", return_value=mock_resp),
    ):
        mock_settings.LLM_ENABLED = True
        mock_settings.LLM_PROVIDER = "ollama"
        mock_settings.LLM_API_KEY = ""
        mock_settings.LLM_MODEL = "llama3.2"
        mock_settings.LLM_BASE_URL = None
        mock_settings.LLM_TIMEOUT_SECONDS = 10.0

        assert is_llm_configured() is True
        assert generate_completion([{"role": "user", "content": "hi"}]) == "Hello from Ollama!"


def test_llm_error_falls_back_to_none():
    with (
        patch("app.modules.ai.llm_client.settings") as mock_settings,
        patch("app.modules.ai.llm_client.httpx.post", side_effect=RuntimeError("timeout")),
    ):
        mock_settings.LLM_ENABLED = True
        mock_settings.LLM_PROVIDER = "openai"
        mock_settings.LLM_API_KEY = "sk-test"
        mock_settings.LLM_MODEL = "gpt-4o-mini"
        mock_settings.LLM_BASE_URL = None
        mock_settings.LLM_TIMEOUT_SECONDS = 10.0

        assert generate_completion([{"role": "user", "content": "hi"}]) is None
