"""
Central configuration, loaded once from environment variables / .env file.
Every other module reads settings from here instead of calling
os.environ.get(...) directly, so all configurable values live in one place.
"""

import os
from dataclasses import dataclass
from datetime import timedelta

try:
    from dotenv import load_dotenv

    load_dotenv()  # reads a .env file in the current working directory, if present
except ImportError:
    # dotenv is optional at runtime if real environment variables are already set
    pass


def _get_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    # Which LLM backend powers the assessment report generator.
    # One of: "anthropic", "groq", "openrouter"
    llm_provider: str = os.environ.get("LLM_PROVIDER", "anthropic").strip().lower()

    # --- Anthropic ---
    anthropic_api_key: str = os.environ.get("ANTHROPIC_API_KEY", "")
    anthropic_model: str = os.environ.get("ANTHROPIC_MODEL", os.environ.get("REPORT_MODEL", "claude-sonnet-4-6"))

    # --- Groq ---
    groq_api_key: str = os.environ.get("GROQ_API_KEY", "")
    groq_model: str = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")

    # --- OpenRouter ---
    openrouter_api_key: str = os.environ.get("OPENROUTER_API_KEY", "")
    openrouter_model: str = os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini")
    # OpenRouter asks apps to identify themselves via these optional headers
    openrouter_site_url: str = os.environ.get("OPENROUTER_SITE_URL", "")
    openrouter_app_name: str = os.environ.get("OPENROUTER_APP_NAME", "Assessment Engine")

    cooldown_duration: timedelta = timedelta(days=_get_int("COOLDOWN_DURATION_DAYS", 14))
    question_timeout_seconds: int = _get_int("QUESTION_TIMEOUT_SECONDS", 60)

    # feature-specific: where the question bank JSON file lives on disk.
    # override with QUESTION_BANK_PATH if you want a different bank file.
    question_bank_path: str = os.environ.get("QUESTION_BANK_PATH", "")

    # API server
    api_host: str = os.environ.get("API_HOST", "0.0.0.0")
    api_port: int = _get_int("API_PORT", 8000)
    api_reload: bool = os.environ.get("API_RELOAD", "true").lower() == "true"


settings = Settings()
