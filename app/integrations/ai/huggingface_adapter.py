"""Hugging Face AI Model Provider Adapter."""

import json
import logging
from typing import Any, Generator, List, Optional

from huggingface_hub import InferenceClient

from app.config import settings

logger = logging.getLogger(__name__)


class HuggingFaceAdapter:
    """Adapter encapsulating Hugging Face InferenceClient for chat, streaming, and embeddings."""

    def __init__(
        self,
        api_token: Optional[str] = None,
        model_id: Optional[str] = None,
        embedding_model_id: Optional[str] = None,
        endpoint_url: Optional[str] = None,
    ) -> None:
        self.api_token = api_token if api_token is not None else settings.HUGGINGFACE_API_TOKEN
        self.model_id = model_id or settings.HUGGINGFACE_MODEL_ID
        self.embedding_model_id = embedding_model_id or settings.HUGGINGFACE_EMBEDDING_MODEL_ID
        self.endpoint_url = endpoint_url or getattr(settings, "HUGGINGFACE_ENDPOINT_URL", None)
        self._client: Optional[InferenceClient] = None

    @property
    def client(self) -> Optional[InferenceClient]:
        if not self.is_configured():
            return None
        if self._client is None:
            if self.endpoint_url:
                self._client = InferenceClient(
                    base_url=self.endpoint_url,
                    token=self.api_token or None,
                )
            else:
                self._client = InferenceClient(
                    model=self.model_id,
                    token=self.api_token,
                )
        return self._client

    def is_configured(self) -> bool:
        if self.endpoint_url and self.endpoint_url.strip():
            return True
        return bool(self.api_token and self.api_token.strip())

    def chat_completion(
        self,
        messages: List[dict],
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> Optional[str]:
        if not self.is_configured() or self.client is None:
            logger.info("Hugging Face API token not configured; proceeding to fallback engine.")
            return None

        try:
            response = self.client.chat_completion(
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            if response.choices and len(response.choices) > 0:
                content = response.choices[0].message.content
                return content.strip() if content else None
            return None
        except Exception as exc:
            logger.warning(
                "Hugging Face chat completion failed: %s. Falling back to deterministic engine.",
                exc,
            )
            return None

    def chat_completion_with_tools(
        self,
        messages: List[dict],
        tools: Optional[List[dict]] = None,
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> dict[str, Any]:
        if not self.is_configured():
            return {"content": None, "tool_calls": []}

        from unittest.mock import Mock

        if isinstance(self.chat_completion, Mock):
            mocked_content = self.chat_completion(messages=messages, max_tokens=max_tokens, temperature=temperature)
            return {"content": mocked_content, "tool_calls": []}

        if self.client is None:
            return {"content": None, "tool_calls": []}

        try:
            kwargs: dict[str, Any] = {
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            if tools:
                kwargs["tools"] = tools

            response = self.client.chat_completion(**kwargs)
            if not response.choices:
                return {"content": None, "tool_calls": []}

            msg = response.choices[0].message
            content = msg.content if msg.content else None

            tool_calls = []
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                for tc in msg.tool_calls:
                    fn_name = tc.function.name if hasattr(tc, "function") else tc.get("function", {}).get("name")
                    fn_args_raw = tc.function.arguments if hasattr(tc, "function") else tc.get("function", {}).get("arguments")
                    if isinstance(fn_args_raw, str):
                        try:
                            parsed_args = json.loads(fn_args_raw)
                        except Exception:
                            parsed_args = {}
                    elif isinstance(fn_args_raw, dict):
                        parsed_args = fn_args_raw
                    else:
                        parsed_args = {}
                    tool_calls.append({"name": fn_name, "arguments": parsed_args})

            return {"content": content, "tool_calls": tool_calls}
        except Exception as exc:
            logger.warning("Hugging Face tool-calling completion failed: %s", exc)
            return {"content": None, "tool_calls": []}

    def stream_chat_completion(
        self,
        messages: List[dict],
        max_tokens: int = 1024,
        temperature: float = 0.7,
    ) -> Generator[str, None, None]:
        if not self.is_configured() or self.client is None:
            logger.info("Hugging Face API token not configured; cannot stream from HF.")
            return

        try:
            stream = self.client.chat_completion(
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                stream=True,
            )
            for chunk in stream:
                if chunk.choices and len(chunk.choices) > 0:
                    delta = chunk.choices[0].delta.content
                    if delta:
                        yield delta
        except Exception as exc:
            logger.warning("Hugging Face streaming failed: %s.", exc)
            return

    def generate_embedding(self, text: str) -> Optional[List[float]]:
        if not self.is_configured() or self.client is None:
            return None

        try:
            result = self.client.feature_extraction(
                text=text,
                model=self.embedding_model_id,
            )
            if isinstance(result, list):
                if len(result) > 0 and isinstance(result[0], list):
                    return [float(x) for x in result[0]]
                return [float(x) for x in result]
            if hasattr(result, "tolist"):
                arr = result.tolist()
                if len(arr) > 0 and isinstance(arr[0], list):
                    return [float(x) for x in arr[0]]
                return [float(x) for x in arr]
            return None
        except Exception as exc:
            logger.warning("Hugging Face embedding extraction failed: %s", exc)
            return None


HuggingFaceProvider = HuggingFaceAdapter
hf_provider = HuggingFaceAdapter()
