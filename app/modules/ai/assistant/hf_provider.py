"""Compatibility re-export for the shared HuggingFace AI integration adapter."""

from app.integrations.ai import HuggingFaceAdapter, HuggingFaceProvider, hf_provider

__all__ = ["HuggingFaceAdapter", "HuggingFaceProvider", "hf_provider"]
