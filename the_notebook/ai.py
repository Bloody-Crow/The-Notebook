# ai.py — AI assistant module.
#
# Supports multiple providers via direct HTTP API calls (no per-provider SDK):
#   - Claude (Anthropic)
#   - OpenAI (GPT)
#   - Google Gemini
#   - Ollama (local, no API key needed)
#
# The API key is stored encrypted in config.json and decrypted at runtime.
# All calls are made directly from the user's machine to the provider —
# no middleman, no server.

import json
import logging
import urllib.request
import urllib.error
from typing import Optional

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# PROVIDER CONFIGURATION
# ─────────────────────────────────────────────
_PROVIDERS = {
    "claude": {
        "url": "https://api.anthropic.com/v1/messages",
        "default_model": "claude-sonnet-4-20250514",
        "header_key": "x-api-key",
        "extra_headers": {"anthropic-version": "2023-06-01", "content-type": "application/json"},
    },
    "openai": {
        "url": "https://api.openai.com/v1/chat/completions",
        "default_model": "gpt-4o",
        "header_key": "Authorization",
        "header_prefix": "Bearer ",
        "extra_headers": {"content-type": "application/json"},
    },
    "gemini": {
        "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        "default_model": "gemini-1.5-pro",
        "header_key": "x-goog-api-key",
        "extra_headers": {"content-type": "application/json"},
    },
    "ollama": {
        "url": "{base_url}/api/chat",
        "default_model": "llama3.2",
        "header_key": None,
        "extra_headers": {"content-type": "application/json"},
    },
}


def _get_api_key(config: dict) -> str:
    """Decrypt and return the AI API key from config."""
    from .crypto import crypto
    encrypted = config.get("ai_api_key")
    if not encrypted:
        return ""
    if crypto.is_unlocked():
        try:
            return crypto.decrypt(encrypted)
        except Exception:
            return ""
    return encrypted  # might be plaintext if no password set


def _call_provider(provider: str, api_key: str, model: str,
                   system_prompt: str, user_message: str,
                   base_url: str = None) -> str:
    """Make an HTTP API call to the specified provider. Returns the text response."""
    pconfig = _PROVIDERS.get(provider)
    if not pconfig:
        raise ValueError(f"Unknown provider: {provider}")

    model = model or pconfig["default_model"]

    # Build request URL.
    if provider == "gemini":
        url = pconfig["url"].format(model=model)
    elif provider == "ollama":
        url = pconfig["url"].format(base_url=base_url or "http://localhost:11434")
    else:
        url = pconfig["url"]

    # Build request body (provider-specific).
    if provider == "claude":
        body = json.dumps({
            "model": model,
            "max_tokens": 2000,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_message}],
        }).encode("utf-8")
    elif provider == "openai":
        body = json.dumps({
            "model": model,
            "max_tokens": 2000,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
        }).encode("utf-8")
    elif provider == "gemini":
        body = json.dumps({
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"parts": [{"text": user_message}]}],
            "generationConfig": {"maxOutputTokens": 2000},
        }).encode("utf-8")
    elif provider == "ollama":
        body = json.dumps({
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
        }).encode("utf-8")

    # Build headers.
    headers = dict(pconfig["extra_headers"])
    if pconfig["header_key"] and api_key:
        prefix = pconfig.get("header_prefix", "")
        headers[pconfig["header_key"]] = f"{prefix}{api_key}"

    # Make the request.
    logger.info("Calling AI provider %s (model=%s)", provider, model)
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8", errors="replace")
        logger.error("AI API error %d: %s", e.code, error_body[:500])
        raise RuntimeError(f"API error {e.code}: {error_body[:200]}")
    except urllib.error.URLError as e:
        logger.error("AI API connection error: %s", e)
        raise RuntimeError(f"Connection error: {e}")

    # Parse response (provider-specific).
    if provider == "claude":
        return data.get("content", [{}])[0].get("text", "")
    elif provider == "openai":
        return data.get("choices", [{}])[0].get("message", {}).get("content", "")
    elif provider == "gemini":
        return data.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    elif provider == "ollama":
        return data.get("message", {}).get("content", "")
    return ""


# ─────────────────────────────────────────────
# PUBLIC API
# ─────────────────────────────────────────────

def ask_journal(question: str, context_entries: list[str],
                config: dict) -> str:
    """
    Answer a question about the user's journal entries.

    Args:
        question: The user's question.
        context_entries: List of decrypted entry texts to use as context.
        config: The app config dict (must contain ai_provider, ai_api_key, etc.)

    Returns:
        HTML-formatted answer string.
    """
    provider = config.get("ai_provider")
    if not provider:
        raise RuntimeError("No AI provider configured.")

    api_key = _get_api_key(config)
    model = config.get("ai_model")
    base_url = config.get("ai_base_url")

    # Build context from entries (truncate to stay under token limits).
    context = "\n\n---\n\n".join(context_entries[:20])  # max 20 entries
    if len(context) > 8000:
        context = context[:8000] + "\n...(truncated)"

    system_prompt = (
        "You are a thoughtful journal assistant. The user will ask a question "
        "about their past journal entries. Use the provided context to answer. "
        "Be concise, warm, and insightful. If the context doesn't contain "
        "enough information, say so. Format your response in HTML.\n\n"
        f"Journal context:\n{context}"
    )

    response = _call_provider(provider, api_key, model,
                              system_prompt, question, base_url)
    return response


def generate_summary(entries: list[dict], config: dict,
                     period: str = "week") -> str:
    """
    Generate a summary of entries for a time period.

    Args:
        entries: List of {date, content} dicts.
        config: App config.
        period: 'week' or 'month'.

    Returns:
        Summary text.
    """
    provider = config.get("ai_provider")
    if not provider:
        raise RuntimeError("No AI provider configured.")

    api_key = _get_api_key(config)
    model = config.get("ai_model")
    base_url = config.get("ai_base_url")

    context = "\n\n".join(
        f"[{e.get('date', 'unknown')}]: {e.get('content', '')[:500]}"
        for e in entries[:50]
    )
    if len(context) > 8000:
        context = context[:8000] + "\n...(truncated)"

    system_prompt = (
        f"You are a journal summarizer. Summarize the user's {period} of "
        "journal entries. Highlight key themes, events, emotions, and "
        "patterns. Be warm and reflective. Format in HTML.\n\n"
        f"Entries:\n{context}"
    )

    return _call_provider(provider, api_key, model,
                          system_prompt, f"Summarize my {period}.", base_url)


def analyze_sentiment(text: str, config: dict) -> str:
    """
    Analyze the sentiment of a journal entry.

    Returns a short sentiment label: 'positive', 'negative', 'neutral',
    or 'mixed', with a brief explanation.
    """
    provider = config.get("ai_provider")
    if not provider:
        return "neutral"

    api_key = _get_api_key(config)
    model = config.get("ai_model")
    base_url = config.get("ai_base_url")

    system_prompt = (
        "Analyze the sentiment of this journal entry. Respond with EXACTLY "
        "one word (positive, negative, neutral, or mixed) followed by a "
        "brief one-sentence explanation."
    )

    try:
        return _call_provider(provider, api_key, model,
                              system_prompt, text[:2000], base_url)
    except Exception as e:
        logger.warning("Sentiment analysis failed: %s", e)
        return "neutral"


def suggest_tags(text: str, config: dict, existing_tags: list[str] = None) -> list[str]:
    """
    Suggest tags for a journal entry based on its content.

    Returns a list of suggested tag strings (max 5).
    """
    provider = config.get("ai_provider")
    if not provider:
        return []

    api_key = _get_api_key(config)
    model = config.get("ai_model")
    base_url = config.get("ai_base_url")

    existing = ", ".join(existing_tags or [])
    system_prompt = (
        "Suggest 1-5 short tags for this journal entry. Respond with ONLY "
        "a JSON array of strings, no other text. "
        f"Existing tags to consider reusing: {existing}"
    )

    try:
        response = _call_provider(provider, api_key, model,
                                  system_prompt, text[:2000], base_url)
        # Try to parse as JSON array.
        response = response.strip()
        if response.startswith("["):
            tags = json.loads(response)
            return [t.strip() for t in tags if isinstance(t, str)][:5]
        # Fallback: split by comma.
        return [t.strip() for t in response.split(",")][:5]
    except Exception as e:
        logger.warning("Tag suggestion failed: %s", e)
        return []


def is_configured(config: dict) -> bool:
    """Check if AI is properly configured."""
    provider = config.get("ai_provider")
    if not provider:
        return False
    if provider == "ollama":
        return True  # no API key needed
    return bool(_get_api_key(config))
