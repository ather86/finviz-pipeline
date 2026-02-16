"""
LLM Provider abstraction layer.
Supports Ollama (local) and Google Gemini (cloud) backends.
Features ported from LTXI2V project:
  - Model fallback chains with fuzzy matching
  - Health checks for local providers
  - Classified error handling (auth, rate-limit, model-not-found)
  - Safe JSON parsing for LLM responses
  - Config persistence for API keys
"""
import asyncio
import json
import logging
import os
import re
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

import aiohttp

# Retry settings for rate-limited APIs
MAX_RETRIES = 3
RETRY_BASE_DELAY = 15  # seconds – Gemini free tier resets quickly

# ---------------------------------------------------------------------------
#  Config persistence (ported from LTXI2V)
# ---------------------------------------------------------------------------
CONFIG_FILE = Path(__file__).parent.parent / "config.json"


def load_config() -> dict:
    """Loads configuration from config.json."""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            logging.warning(f"Error loading {CONFIG_FILE}: {e}")
    return {}


def save_config(config_data: dict):
    """Saves configuration to config.json."""
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config_data, f, indent=4)
        logging.info(f"Configuration saved to {CONFIG_FILE}")
    except IOError as e:
        logging.error(f"Error saving {CONFIG_FILE}: {e}")


# ---------------------------------------------------------------------------
#  Safe JSON parsing (ported from LTXI2V)
# ---------------------------------------------------------------------------
def safely_parse_json(json_str: str) -> dict:
    """
    Parse JSON from LLM output while handling common issues:
    - Smart/curly quotes
    - Literal newlines in values
    - Control characters
    - Diagnostic error context on failure
    """
    sanitized = json_str.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    sanitized = sanitized.replace("\u201c", '"').replace("\u201d", '"')
    sanitized = sanitized.replace("\u2018", "'").replace("\u2019", "'")
    sanitized = re.sub(r"\s+", " ", sanitized)
    try:
        return json.loads(sanitized)
    except json.JSONDecodeError as e:
        error_pos = e.pos if hasattr(e, "pos") else 0
        start = max(0, error_pos - 80)
        end = min(len(sanitized), error_pos + 80)
        context = sanitized[start:end]
        logging.error(f"JSON parse failed at pos {error_pos}: {e.msg}")
        logging.error(f"Context: ...{context}...")
        raise ValueError(f"Failed to parse JSON from LLM: {e}") from e


class LLMProvider(ABC):
    """Abstract base class for LLM providers."""

    @abstractmethod
    async def generate(self, system_prompt: str, user_message: str,
                       json_mode: bool = False, temperature: float = 0.7) -> str:
        ...

    @property
    @abstractmethod
    def display_name(self) -> str:
        ...

    async def health_check(self) -> bool:
        """Check if the provider is reachable. Override in subclasses."""
        return True


class OllamaProvider(LLMProvider):
    """Ollama local LLM provider with health-check and model validation."""

    def __init__(self, model: str = "llama3.1",
                 url: str = "http://localhost:11434/api/chat"):
        self.model = model
        self.url = url
        self.base_url = url.rsplit("/api", 1)[0]
        self.logger = logging.getLogger(__name__)

    @property
    def display_name(self) -> str:
        return f"Ollama ({self.model})"

    async def health_check(self) -> bool:
        """Check if Ollama server is running."""
        try:
            timeout = aiohttp.ClientTimeout(total=5)
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self.base_url}/api/tags", timeout=timeout
                ) as resp:
                    return resp.status == 200
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        """List available Ollama models."""
        try:
            timeout = aiohttp.ClientTimeout(total=5)
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self.base_url}/api/tags", timeout=timeout
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return [m["name"] for m in data.get("models", [])]
        except Exception as e:
            self.logger.warning(f"Could not list Ollama models: {e}")
        return []

    async def generate(self, system_prompt: str, user_message: str,
                       json_mode: bool = False, temperature: float = 0.7) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"
        if temperature != 0.7:
            payload["options"] = {"temperature": temperature}

        timeout = aiohttp.ClientTimeout(total=300)
        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(self.url, json=payload,
                                        timeout=timeout) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        if "model" in error_text.lower() and "not found" in error_text.lower():
                            raise RuntimeError(
                                f"Ollama model '{self.model}' not found. "
                                f"Pull it with: ollama pull {self.model}"
                            )
                        raise RuntimeError(
                            f"Ollama API Error ({response.status}): {error_text}"
                        )
                    response_json = await response.json()
                    content = (response_json.get("message", {})
                               .get("content", "").strip())

                    if content.startswith("{") and content.endswith("}"):
                        try:
                            return json.dumps(json.loads(content))
                        except json.JSONDecodeError:
                            pass
                    return content

            except aiohttp.ClientConnectorError as e:
                self.logger.error(f"Ollama connection error: {e}")
                raise ConnectionError(
                    f"Cannot connect to Ollama at {self.url}. Is it running?\n"
                    f"Start it with: ollama serve"
                )
            except asyncio.TimeoutError:
                raise RuntimeError(
                    "Ollama request timed out (300s). The model may be too slow "
                    "or the task too complex. Try a smaller model."
                )


class GeminiProvider(LLMProvider):
    """
    Google Gemini API provider using the google-genai SDK.
    Features model fallback chain ported from LTXI2V.
    """

    # Fallback chain — tried in order if the requested model is unavailable
    MODEL_FALLBACK_CHAIN = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-1.5-pro",
        "gemini-pro",
    ]

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash"):
        self.api_key = api_key
        self.model = model
        self._resolved_model: Optional[str] = None
        self.logger = logging.getLogger(__name__)
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                from google import genai
                self._client = genai.Client(api_key=self.api_key)
            except ImportError:
                raise RuntimeError(
                    "google-genai package not installed. "
                    "Install it with: pip install google-genai"
                )
        return self._client

    def _resolve_model(self) -> str:
        """
        Resolve the model name using a fallback chain (ported from LTXI2V).
        Validates the requested model exists; if not, walks a fallback chain.
        """
        if self._resolved_model:
            return self._resolved_model

        client = self._get_client()
        try:
            available = []
            for m in client.models.list():
                name = m.name if hasattr(m, "name") else str(m)
                available.append(name)

            def normalize(name: str) -> str:
                return name.replace("models/", "").lower()

            # Check if requested model is available
            for avail in available:
                if normalize(self.model) in normalize(avail):
                    self._resolved_model = avail
                    return self._resolved_model

            # Walk fallback chain
            candidates = [self.model] + self.MODEL_FALLBACK_CHAIN
            for candidate in candidates:
                for avail in available:
                    if normalize(candidate) in normalize(avail):
                        self._resolved_model = avail
                        if normalize(candidate) != normalize(self.model):
                            self.logger.warning(
                                f"Model '{self.model}' unavailable. "
                                f"Using fallback: {self._resolved_model}"
                            )
                        return self._resolved_model

            # Last resort: use the first available model
            if available:
                self._resolved_model = available[0]
                self.logger.warning(
                    f"No fallback match. Using first available: {self._resolved_model}"
                )
                return self._resolved_model

        except Exception as e:
            self.logger.warning(f"Could not list models: {e}. Using '{self.model}' as-is.")

        self._resolved_model = self.model
        return self._resolved_model

    @property
    def display_name(self) -> str:
        resolved = self._resolved_model or self.model
        return f"Gemini ({resolved})"

    async def health_check(self) -> bool:
        try:
            self._get_client()
            return True
        except Exception:
            return False

    async def generate(self, system_prompt: str, user_message: str,
                       json_mode: bool = False, temperature: float = 0.7) -> str:
        client = self._get_client()
        model_name = self._resolve_model()
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
        )
        if json_mode:
            config.response_mime_type = "application/json"

        loop = asyncio.get_event_loop()
        last_error = None

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = await loop.run_in_executor(
                    None,
                    lambda: client.models.generate_content(
                        model=model_name,
                        contents=user_message,
                        config=config,
                    ),
                )
                content = response.text.strip() if response.text else ""
                if not content:
                    raise RuntimeError("Gemini returned an empty response.")
                return content

            except Exception as e:
                error_msg = str(e)
                error_upper = error_msg.upper()
                last_error = e

                # --- Non-retryable errors: raise immediately ---
                if "NOT_FOUND" in error_upper or "404" in error_msg:
                    self._resolved_model = None
                    raise RuntimeError(
                        f"Gemini model '{model_name}' not found. "
                        f"The app will try a fallback model on next attempt."
                    )
                elif any(kw in error_upper for kw in
                         ["API_KEY", "PERMISSION_DENIED", "UNAUTHENTICATED", "401"]):
                    raise ConnectionError(
                        "Gemini API key is invalid or expired.\n"
                        "Get a key from https://ai.google.dev/aistudio"
                    )

                # --- Retryable: rate limit ---
                is_rate_limit = (
                    "RESOURCE_EXHAUSTED" in error_upper
                    or "429" in error_msg
                    or "quota" in error_msg.lower()
                )
                if is_rate_limit and attempt < MAX_RETRIES:
                    delay = RETRY_BASE_DELAY * attempt  # 15s, 30s, 45s
                    self.logger.warning(
                        f"Gemini rate-limited (attempt {attempt}/{MAX_RETRIES}). "
                        f"Retrying in {delay}s..."
                    )
                    await asyncio.sleep(delay)
                    continue

                # Final attempt or non-rate-limit error
                self.logger.error(f"Gemini API error: {error_msg}")
                if is_rate_limit:
                    raise RuntimeError(
                        f"Gemini rate limit reached after {MAX_RETRIES} retries. "
                        f"Wait ~60s and try again, or switch to Ollama."
                    )
                raise RuntimeError(f"Gemini API error: {error_msg}")

        # Should not reach here, but safety net
        raise RuntimeError(f"Gemini failed after {MAX_RETRIES} attempts: {last_error}")


# ---------------------------------------------------------------------------
#  Dual-LLM Provider — routes diagram generation to Gemini, explanations to
#  whichever is configured. Falls back gracefully.
# ---------------------------------------------------------------------------
class DualProvider(LLMProvider):
    """
    Uses two LLM providers: a PRIMARY (cloud, e.g. Gemini) for complex tasks
    like Mermaid diagram generation, and a SECONDARY (local, e.g. Ollama)
    for simpler tasks like text explanations.

    If the primary fails, it falls back to the secondary automatically.
    """

    def __init__(self, primary: LLMProvider, secondary: LLMProvider):
        self.primary = primary
        self.secondary = secondary
        self.logger = logging.getLogger(__name__)
        self._primary_cooldown_until = 0.0  # timestamp when primary can be retried

    @property
    def display_name(self) -> str:
        return f"Dual ({self.primary.display_name} + {self.secondary.display_name})"

    async def health_check(self) -> bool:
        # At least one provider must be healthy
        results = await asyncio.gather(
            self.primary.health_check(),
            self.secondary.health_check(),
            return_exceptions=True,
        )
        return any(r is True for r in results)

    @property
    def _primary_available(self) -> bool:
        """Check if primary is past its cooldown period."""
        return time.time() >= self._primary_cooldown_until

    def _set_primary_cooldown(self, seconds: float = 90.0):
        """Put primary on cooldown (e.g. after rate limit)."""
        self._primary_cooldown_until = time.time() + seconds
        self.logger.info(
            f"Primary ({self.primary.display_name}) on cooldown for {seconds:.0f}s. "
            f"Using {self.secondary.display_name} in the meantime."
        )

    async def generate(self, system_prompt: str, user_message: str,
                       json_mode: bool = False, temperature: float = 0.7) -> str:
        """Try primary first, fall back to secondary on failure."""
        if self._primary_available:
            try:
                return await self.primary.generate(
                    system_prompt, user_message,
                    json_mode=json_mode, temperature=temperature
                )
            except Exception as e:
                err_str = str(e).upper()
                is_rate_limit = any(kw in err_str for kw in
                                    ["RESOURCE_EXHAUSTED", "429", "RATE", "QUOTA"])
                cooldown = 90.0 if is_rate_limit else 30.0
                self.logger.warning(
                    f"Primary ({self.primary.display_name}) failed: {e}. "
                    f"Falling back to {self.secondary.display_name} "
                    f"(cooldown {cooldown:.0f}s)."
                )
                self._set_primary_cooldown(cooldown)
        else:
            remaining = self._primary_cooldown_until - time.time()
            self.logger.info(
                f"Primary still on cooldown ({remaining:.0f}s left). "
                f"Using {self.secondary.display_name}."
            )

        return await self.secondary.generate(
            system_prompt, user_message,
            json_mode=json_mode, temperature=temperature
        )

    async def generate_with_primary(self, system_prompt: str, user_message: str,
                                     json_mode: bool = False,
                                     temperature: float = 0.7) -> str:
        """Force use of the primary (cloud) provider — for diagram generation.
        Respects cooldown: if primary is cooling down, uses secondary."""
        if self._primary_available:
            try:
                result = await self.primary.generate(
                    system_prompt, user_message,
                    json_mode=json_mode, temperature=temperature
                )
                # Success — clear any lingering cooldown
                self._primary_cooldown_until = 0.0
                return result
            except Exception as e:
                err_str = str(e).upper()
                is_rate_limit = any(kw in err_str for kw in
                                    ["RESOURCE_EXHAUSTED", "429", "RATE", "QUOTA"])
                cooldown = 90.0 if is_rate_limit else 30.0
                self.logger.warning(
                    f"Primary failed for forced call: {e}. "
                    f"Falling back (cooldown {cooldown:.0f}s)."
                )
                self._set_primary_cooldown(cooldown)
        else:
            remaining = self._primary_cooldown_until - time.time()
            self.logger.warning(
                f"Primary on cooldown ({remaining:.0f}s left). Using secondary."
            )

        return await self.secondary.generate(
            system_prompt, user_message,
            json_mode=json_mode, temperature=temperature
        )

    async def generate_with_secondary(self, system_prompt: str, user_message: str,
                                       json_mode: bool = False,
                                       temperature: float = 0.7) -> str:
        """Force use of the secondary (local) provider — for explanations."""
        try:
            return await self.secondary.generate(
                system_prompt, user_message,
                json_mode=json_mode, temperature=temperature
            )
        except Exception as e:
            self.logger.warning(
                f"Secondary failed for forced call: {e}. Falling back to primary."
            )
            return await self.primary.generate(
                system_prompt, user_message,
                json_mode=json_mode, temperature=temperature
            )


def create_provider(provider_name: str = "ollama", **kwargs) -> LLMProvider:
    """
    Factory function to create an LLM provider.

    Args:
        provider_name: "ollama", "gemini", or "dual".
        **kwargs: Provider-specific arguments.

    Returns:
        An LLMProvider instance.
    """
    if provider_name == "dual":
        gemini_key = kwargs.get("api_key")
        gemini_model = kwargs.get("gemini_model", "gemini-2.5-flash")
        ollama_model = kwargs.get("ollama_model", "llama3.1")
        ollama_url = kwargs.get("ollama_url", "http://localhost:11434/api/chat")

        primary = GeminiProvider(api_key=gemini_key, model=gemini_model)
        secondary = OllamaProvider(model=ollama_model, url=ollama_url)
        return DualProvider(primary=primary, secondary=secondary)

    elif provider_name == "gemini":
        api_key = kwargs.get("api_key")
        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY is required for the Gemini provider. "
                "Set it in your .env file or sidebar."
            )
        model = kwargs.get("model", "gemini-2.5-flash")
        return GeminiProvider(api_key=api_key, model=model)

    else:
        model = kwargs.get("model", "llama3.1")
        url = kwargs.get("url", "http://localhost:11434/api/chat")
        return OllamaProvider(model=model, url=url)
