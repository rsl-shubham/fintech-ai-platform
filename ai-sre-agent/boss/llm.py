from __future__ import annotations

import json
from typing import Any, Optional, Sequence, Type, TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from boss.config import BossConfig, load_boss_config

T = TypeVar("T", bound=BaseModel)


# Groq shut down llama-3.3-70b-versatile on 16 August 2026 and recommends this model instead
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


def create_boss_llm(cfg: Optional[BossConfig] = None) -> BaseChatModel:
    """Create the chat model for Boss synthesis and Critic evaluation."""
    config = cfg or load_boss_config()
    provider = config.llm_provider

    if provider == "groq":
        if not config.groq_api_key:
            raise RuntimeError("GROQ_API_KEY is required when llm_provider='groq'.")
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=config.llm_model or DEFAULT_GROQ_MODEL,
            api_key=config.groq_api_key,
            temperature=0,
        )

    if provider == "openai":
        if not config.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required when llm_provider='openai'.")
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=config.llm_model or "gpt-4o-mini",
            api_key=config.openai_api_key,
            temperature=0,
        )

    if provider == "gemini":
        if not config.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY or GOOGLE_API_KEY is required when llm_provider='gemini'.")
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=config.llm_model or "gemini-3.5-flash-lite",
            google_api_key=config.gemini_api_key,
        )

    raise RuntimeError(
        "No LLM provider configured for Boss Agent. Set GROQ_API_KEY, GEMINI_API_KEY, or OPENAI_API_KEY in .env."
    )


def _content_to_text(content: Any) -> str:
    """Normalize string or Gemini-style content blocks into plain text."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts).strip()
    return str(content).strip()


def _strip_code_fence(text: str) -> str:
    """Strip optional ```json ... ``` markdown fences around JSON text."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def invoke_structured_llm(
    llm: BaseChatModel,
    messages: Sequence[BaseMessage],
    schema_cls: Type[T],
) -> T:
    """Invoke an LLM with structured output, falling back to JSON parsing if needed."""
    try:
        structured = llm.with_structured_output(schema_cls)
        result = structured.invoke(list(messages))
        if isinstance(result, schema_cls):
            return result
        if isinstance(result, dict):
            return schema_cls.model_validate(result)
    except NotImplementedError:
        pass

    raw = llm.invoke(list(messages))
    text = _strip_code_fence(_content_to_text(getattr(raw, "content", raw)))
    payload = json.loads(text)
    return schema_cls.model_validate(payload)
