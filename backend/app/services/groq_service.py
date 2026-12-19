"""Groq LLM client service configured from root .env."""

from typing import Any, Dict, List, Optional

from groq import Groq

from app.config import get_settings
from app.services.redaction_service import redact_credentials


class GroqService:
    """Thin, secure wrapper around the official Groq Python SDK."""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def is_configured(self) -> bool:
        return self.settings.groq_configured

    @property
    def model(self) -> str:
        return self.settings.GROQ_MODEL

    def _get_client(self) -> Groq:
        if not self.is_configured:
            raise RuntimeError(
                "Groq is not configured. Set GROQ_API_KEY in the root .env file."
            )
        return Groq(api_key=self.settings.GROQ_API_KEY.get_secret_value())

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 2048,
        response_format: Optional[Dict[str, str]] = None,
    ) -> str:
        """Execute a Groq chat completion request and return text content."""
        client = self._get_client()
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format is not None:
            kwargs["response_format"] = response_format

        completion = client.chat.completions.create(**kwargs)
        return completion.choices[0].message.content or ""

    def check_status(self, live: bool = False) -> Dict[str, Any]:
        """Return Groq configuration status and optionally verify live API access."""
        if not self.is_configured:
            return {
                "configured": False,
                "status": "not_configured",
                "details": {
                    "model": self.model,
                    "message": "Set GROQ_API_KEY in root .env to enable Groq LLM.",
                },
            }

        if not live:
            return {
                "configured": True,
                "status": "configured",
                "details": {
                    "model": self.model,
                    "note": "Pass ?live=true to verify live Groq API connectivity.",
                },
            }

        try:
            client = self._get_client()
            models_resp = client.models.list()
            available_ids = [m.id for m in getattr(models_resp, "data", [])]
            model_available = self.model in available_ids
            return {
                "configured": True,
                "status": "connected" if model_available else "error",
                "details": {
                    "model": self.model,
                    "model_available": model_available,
                    "available_models_count": len(available_ids),
                    **(
                        {}
                        if model_available
                        else {
                            "error": "ModelNotAvailable",
                            "detail": (
                                f"Configured model '{self.model}' is not available on this "
                                "Groq account."
                            ),
                        }
                    ),
                },
            }
        except Exception as exc:
            return {
                "configured": True,
                "status": "error",
                "details": {
                    "model": self.model,
                    "error": type(exc).__name__,
                    "detail": redact_credentials(str(exc)),
                },
            }


groq_service = GroqService()
