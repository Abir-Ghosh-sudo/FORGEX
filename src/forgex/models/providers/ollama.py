"""Ollama local inference provider for FORGEX."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from typing import Any
from urllib import error, request

from forgex.models.base import (
    BaseModelProvider,
    GenerationResult,
    ModelCapabilities,
    ModelMessage,
    ModelProviderInfo,
)
from forgex.models.errors import ModelInferenceError, ModelNotFoundError

logger = logging.getLogger(__name__)


class OllamaProvider(BaseModelProvider):
    """Local model inference via Ollama (HTTP API with CLI fallback)."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        model_name: str = "default",
        base_url: str = "http://127.0.0.1:11434",
        num_threads: int = 4,
        num_batch: int = 64,
        keep_alive: str = "0",
        **kwargs: Any,
    ) -> None:
        super().__init__(model_name=model_name, **kwargs)
        self.base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        self.num_threads = max(1, int(num_threads))
        self.num_batch = max(1, int(num_batch))
        self.keep_alive = keep_alive

    @property
    def info(self) -> ModelProviderInfo:
        return ModelProviderInfo(
            name="ollama",
            display_name="Ollama",
            local=True,
            supports_download=False,
            description="Local model inference through Ollama runtime.",
        )

    @property
    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            streaming=False,
            tool_calling=False,
            json_mode=True,
            max_context_tokens=self.context_window,
            local_only=True,
        )

    def _generate_sync(
        self,
        messages: list[ModelMessage],
        **kwargs: Any,
    ) -> GenerationResult:
        payload = {
            "model": self.model_name,
            "messages": [m.to_dict() for m in messages],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": kwargs.get("temperature", self.temperature),
                "top_p": kwargs.get("top_p", self.top_p),
                "num_predict": kwargs.get("max_output_tokens", self.max_output_tokens),
                "num_ctx": kwargs.get("context_window", self.context_window),
                "num_thread": self.num_threads,
                "num_batch": self.num_batch,
            },
        }

        try:
            data = self._chat_http(payload)
            if data.get("error"):
                detail = str(data["error"])
                if "model" in detail.lower() and "not found" in detail.lower():
                    raise ModelNotFoundError(
                        detail, provider=self.provider_name, model=self.model_name
                    )
                raise ModelInferenceError(detail, provider=self.provider_name)
            message = data.get("message") or {}
            text = str(message.get("content", ""))
            if not text.strip():
                raise ModelInferenceError(
                    "Ollama returned an empty assistant response.",
                    provider=self.provider_name,
                )
            return GenerationResult(
                text=text,
                model=str(data.get("model", self.model_name)),
                provider=self.provider_name,
                finish_reason=str(data.get("done_reason", "stop"))
                if data.get("done_reason")
                else "stop",
                prompt_tokens=self._safe_int(data.get("prompt_eval_count")),
                completion_tokens=self._safe_int(data.get("eval_count")),
                total_tokens=self._safe_total(data),
                raw=data,
            )
        except ModelNotFoundError:
            raise
        except ModelInferenceError as http_exc:
            # Only fall back when the daemon cannot be reached. HTTP/model errors
            # should not trigger a second inference attempt.
            if "Cannot reach Ollama at " not in str(http_exc):
                raise
            logger.debug("Ollama HTTP endpoint unavailable; trying CLI: %s", http_exc)
        try:
            return self._chat_cli(messages, **kwargs)
        except ModelNotFoundError:
            raise
        except Exception as cli_exc:
            raise ModelInferenceError(
                f"Ollama inference failed for '{self.model_name}': {cli_exc}",
                provider=self.provider_name,
            ) from cli_exc

    def _chat_http(self, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = request.Request(
            url=f"{self.base_url}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.request_timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw) if raw else {}
                if not isinstance(data, dict):
                    raise ModelInferenceError(
                        "Invalid Ollama HTTP response (expected a JSON object).",
                        provider=self.provider_name,
                    )
                return data
        except error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = str(exc)
            lower = detail.lower()
            model_missing = "model" in lower and ("not found" in lower or "does not exist" in lower)
            if exc.code == 404 and model_missing:
                raise ModelNotFoundError(
                    (
                        f"Ollama model '{self.model_name}' is not installed. "
                        f"Run: forgex model pull {self.model_name} "
                        f"(or ollama pull {self.model_name}), then retry. "
                        "Use forgex model list to see installed models and "
                        "forgex model use ollama <model-name> to select one."
                    ),
                    provider=self.provider_name,
                    model=self.model_name,
                ) from exc
            raise ModelInferenceError(
                f"Ollama HTTP error {exc.code}: {detail or exc.reason}",
                provider=self.provider_name,
            ) from exc
        except error.URLError as exc:
            if isinstance(exc.reason, TimeoutError) or "timed out" in str(exc.reason).lower():
                raise ModelInferenceError(
                    f"Ollama request timed out at {self.base_url}: {exc}",
                    provider=self.provider_name,
                ) from exc
            raise ModelInferenceError(
                f"Cannot reach Ollama at {self.base_url}: {exc}",
                provider=self.provider_name,
            ) from exc
        except json.JSONDecodeError as exc:
            raise ModelInferenceError(
                "Invalid Ollama HTTP response (expected JSON).",
                provider=self.provider_name,
            ) from exc

    def _chat_cli(
        self,
        messages: list[ModelMessage],
        **kwargs: Any,
    ) -> GenerationResult:
        executable = shutil.which("ollama")
        if not executable:
            raise ModelInferenceError(
                "Ollama CLI not found in PATH.",
                provider=self.provider_name,
            )
        prompt = self._messages_to_prompt(messages)
        proc = subprocess.run(
            [executable, "run", self.model_name],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=max(10, int(self.request_timeout_seconds)),
            check=False,
            env={**os.environ, "OLLAMA_HOST": self.base_url},
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "Unknown Ollama error").strip()
            if "not found" in err.lower():
                raise ModelNotFoundError(
                    f"Ollama model not found: {self.model_name}",
                    provider=self.provider_name,
                    model=self.model_name,
                )
            raise ModelInferenceError(err, provider=self.provider_name)
        output = (proc.stdout or "").strip()
        if not output:
            raise ModelInferenceError(
                "Ollama CLI returned an empty assistant response.",
                provider=self.provider_name,
            )
        return GenerationResult(
            text=output,
            model=self.model_name,
            provider=self.provider_name,
            finish_reason="stop",
            raw={"stdout": proc.stdout, "stderr": proc.stderr},
        )

    @staticmethod
    def _messages_to_prompt(messages: list[ModelMessage]) -> str:
        parts: list[str] = []
        for msg in messages:
            role = msg.role.upper()
            parts.append(f"{role}:\n{msg.content}")
        parts.append("ASSISTANT:")
        return "\n\n".join(parts)

    @staticmethod
    def _safe_int(value: Any) -> int | None:
        try:
            if value is None:
                return None
            return int(value)
        except Exception:
            return None

    @staticmethod
    def _safe_total(data: dict[str, Any]) -> int | None:
        prompt = OllamaProvider._safe_int(data.get("prompt_eval_count"))
        completion = OllamaProvider._safe_int(data.get("eval_count"))
        if prompt is None or completion is None:
            return None
        return prompt + completion

    def is_available(self) -> bool:
        """Return whether the configured Ollama daemon responds to its API.

        Finding the CLI executable alone is not a health check: the daemon may
        be stopped, and FORGEX performs inference against the HTTP endpoint.
        """
        try:
            req = request.Request(url=f"{self.base_url}/api/version", method="GET")
            with request.urlopen(req, timeout=3) as resp:
                return 200 <= resp.status < 300
        except error.HTTPError as exc:
            # An HTTP response proves that the server is reachable, even when
            # it rejects this endpoint due to a proxy or older Ollama version.
            return 400 <= exc.code < 600
        except (error.URLError, OSError, TimeoutError):
            return False

    @staticmethod
    def list_local_models(base_url: str = "http://127.0.0.1:11434") -> list[str]:
        base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        try:
            req = request.Request(url=f"{base_url}/api/tags", method="GET")
            with request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
            models = data.get("models") or []
            names = [
                str(item["name"]) for item in models if isinstance(item, dict) and item.get("name")
            ]
            return names
        except Exception:
            pass

        executable = shutil.which("ollama")
        if not executable:
            raise ModelInferenceError(
                "Ollama is not available (API unreachable and CLI not found).",
                provider="ollama",
            )
        proc = subprocess.run(
            [executable, "list"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env={**os.environ, "OLLAMA_HOST": base_url},
        )
        if proc.returncode != 0:
            raise ModelInferenceError(
                (proc.stderr or "Failed to list Ollama models").strip(),
                provider="ollama",
            )
        return [
            parts[0] for line in (proc.stdout or "").splitlines()[1:] if (parts := line.split())
        ]

    @staticmethod
    def pull_model(
        model_name: str,
        base_url: str = "http://127.0.0.1:11434",
    ) -> tuple[bool, str]:
        """Pull a model from the configured Ollama daemon, with CLI fallback."""
        name = (model_name or "").strip()
        if not name:
            return False, "Model name cannot be empty."
        url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        body = json.dumps({"name": name, "stream": False}).encode("utf-8")
        req = request.Request(
            url=f"{url}/api/pull",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=3600) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
            if data.get("error"):
                return False, str(data["error"])
            return True, str(data.get("status") or f"Pulled {name}.")
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip()
            return False, detail or f"Ollama pull failed with HTTP {exc.code}."
        except error.URLError as api_exc:
            timed_out = isinstance(api_exc.reason, TimeoutError) or (
                "timed out" in str(api_exc.reason).lower()
            )
            if timed_out:
                return False, f"Ollama pull timed out at {url}: {api_exc}"
            executable = shutil.which("ollama")
            if not executable:
                return False, f"Cannot reach Ollama at {url}: {api_exc}"
            try:
                proc = subprocess.run(
                    [executable, "pull", name],
                    capture_output=True,
                    text=True,
                    timeout=3600,
                    check=False,
                    env={**os.environ, "OLLAMA_HOST": url},
                )
            except (OSError, subprocess.TimeoutExpired) as cli_exc:
                return False, str(cli_exc)
            output = (proc.stdout or proc.stderr or "").strip()
            if proc.returncode != 0:
                return False, output or "Ollama pull failed."
            return True, output or f"Pulled {name}."


__all__ = ["OllamaProvider"]
