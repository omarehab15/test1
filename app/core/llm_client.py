"""
Provider-agnostic LLM client for text generation.

Reads `LLM_PROVIDER` from settings (see core/config.py) and dispatches to
the right backend. This is the ONLY place that knows about provider-specific
request/response shapes — callers (e.g. assessment/service.py) just call
`generate_text(system_prompt, user_content)` and get plain text back,
regardless of which provider is configured.

Supported providers:
    - "anthropic"  -> Anthropic Messages API (via the `anthropic` SDK)
    - "groq"       -> Groq's OpenAI-compatible chat completions endpoint
    - "openrouter" -> OpenRouter's OpenAI-compatible chat completions endpoint

Switch providers purely via .env (LLM_PROVIDER=anthropic|groq|openrouter),
no code changes needed.
"""

import httpx

from app.core.config import settings

try:
    import anthropic
except ImportError:
    anthropic = None


class LLMConfigError(RuntimeError):
    """Raised when the selected provider is missing required configuration,
    or the provider API call itself fails. Callers can turn this into a
    503 at the HTTP layer."""


GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENROUTER_CHAT_COMPLETIONS_URL = "https://openrouter.ai/api/v1/chat/completions"


def generate_text(system_prompt: str, user_content: str, max_tokens: int = 2000) -> str:
    """Generate text with the currently configured LLM_PROVIDER."""
    provider = settings.llm_provider

    if provider == "anthropic":
        return _generate_anthropic(system_prompt, user_content, max_tokens)
    elif provider == "groq":
        return _generate_openai_compatible(
            url=GROQ_CHAT_COMPLETIONS_URL,
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            system_prompt=system_prompt,
            user_content=user_content,
            max_tokens=max_tokens,
            provider_name="Groq",
            missing_key_hint="GROQ_API_KEY",
        )
    elif provider == "openrouter":
        extra_headers = {}
        if settings.openrouter_site_url:
            extra_headers["HTTP-Referer"] = settings.openrouter_site_url
        if settings.openrouter_app_name:
            extra_headers["X-Title"] = settings.openrouter_app_name
        return _generate_openai_compatible(
            url=OPENROUTER_CHAT_COMPLETIONS_URL,
            api_key=settings.openrouter_api_key,
            model=settings.openrouter_model,
            system_prompt=system_prompt,
            user_content=user_content,
            max_tokens=max_tokens,
            provider_name="OpenRouter",
            missing_key_hint="OPENROUTER_API_KEY",
            extra_headers=extra_headers,
        )
    else:
        raise LLMConfigError(
            f"Unknown LLM_PROVIDER={settings.llm_provider!r}. "
            f"Set it to 'anthropic', 'groq', or 'openrouter' in .env."
        )


# ---------------------------------------------------------------------------
# Anthropic backend
# ---------------------------------------------------------------------------
def _generate_anthropic(system_prompt: str, user_content: str, max_tokens: int) -> str:
    if anthropic is None:
        raise LLMConfigError("The 'anthropic' package is not installed (pip install anthropic).")
    if not settings.anthropic_api_key:
        raise LLMConfigError(
            "LLM_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set. "
            "Copy .env.example to .env and fill it in."
        )

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    response = client.messages.create(
        model=settings.anthropic_model,
        max_tokens=max_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_content}],
    )
    return "".join(block.text for block in response.content if block.type == "text")


# ---------------------------------------------------------------------------
# Groq / OpenRouter — both speak the OpenAI chat-completions wire format
# ---------------------------------------------------------------------------
def _generate_openai_compatible(
    *,
    url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_content: str,
    max_tokens: int,
    provider_name: str,
    missing_key_hint: str,
    extra_headers: dict | None = None,
) -> str:
    if not api_key:
        raise LLMConfigError(
            f"LLM_PROVIDER={settings.llm_provider} but {missing_key_hint} is not set. "
            f"Copy .env.example to .env and fill it in."
        )

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)

    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    }

    try:
        response = httpx.post(url, headers=headers, json=payload, timeout=60.0)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise LLMConfigError(
            f"{provider_name} API error ({exc.response.status_code}): {exc.response.text}"
        ) from exc
    except httpx.HTTPError as exc:
        raise LLMConfigError(f"{provider_name} request failed: {exc}") from exc

    data = response.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise LLMConfigError(f"{provider_name} returned an unexpected response shape: {data}") from exc
