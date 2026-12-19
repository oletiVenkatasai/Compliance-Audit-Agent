"""Hindsight Cloud persistent memory integration via hindsight-client."""

import asyncio
from typing import Any, Dict, Optional

from hindsight_client import Hindsight

from app.config import get_settings
from app.services.redaction_service import redact_credentials, redact_mapping


class HindsightService:
    """Wrapper around Hindsight Cloud providing real Retain, Recall, and Reflect operations."""

    def __init__(self) -> None:
        self.settings = get_settings()

    @property
    def is_configured(self) -> bool:
        return self.settings.hindsight_configured

    @property
    def bank_id(self) -> str:
        return self.settings.HINDSIGHT_BANK_ID

    def _get_client(self) -> Hindsight:
        if not self.is_configured:
            raise RuntimeError(
                "Hindsight Cloud is not configured. Set HINDSIGHT_API_KEY in the root .env file."
            )
        return Hindsight(
            base_url=self.settings.HINDSIGHT_BASE_URL,
            api_key=self.settings.HINDSIGHT_API_KEY.get_secret_value(),
        )

    def ensure_bank(self, name: Optional[str] = None) -> Dict[str, Any]:
        """Ensure the configured compliance memory bank exists in Hindsight Cloud."""
        client = self._get_client()
        try:
            bank_name = name or f"Compliance Audit Memory ({self.bank_id})"
            result = client.create_bank(bank_id=self.bank_id, name=bank_name)
            return {"status": "ready", "bank_id": self.bank_id, "result": str(result)}
        finally:
            client.close()

    def retain_memory(
        self,
        content: str,
        context: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        document_id: Optional[str] = None,
        tags: Optional[list[str]] = None,
        update_mode: Optional[str] = None,
        retain_async: bool = False,
        operation_id: Optional[str] = None,
    ) -> Any:
        """Persist a redacted compliance fact or milestone into Hindsight Cloud."""
        safe_content = redact_credentials(content)
        safe_context = redact_credentials(context) if context else None
        safe_metadata = redact_mapping(metadata)

        client = self._get_client()
        try:
            kwargs: Dict[str, Any] = {
                "bank_id": self.bank_id,
                "content": safe_content,
            }
            if safe_context:
                kwargs["context"] = safe_context
            if safe_metadata:
                kwargs["metadata"] = safe_metadata
            if document_id:
                kwargs["document_id"] = document_id
            if tags:
                kwargs["tags"] = [
                    redact_credentials(str(tag).strip())
                    for tag in tags
                    if str(tag).strip()
                ]
            if update_mode:
                kwargs["update_mode"] = update_mode
            if retain_async:
                kwargs["retain_async"] = True
                if operation_id:
                    kwargs["operation_id"] = operation_id
            return client.retain(**kwargs)
        finally:
            client.close()

    def get_operation_status(self, operation_id: str) -> Any:
        """Return the status of an async Retain operation using the SDK's async API."""
        if not operation_id:
            raise ValueError("operation_id is required.")

        async def fetch_status() -> Any:
            client = self._get_client()
            try:
                return await client.operations.get_operation_status(
                    bank_id=self.bank_id,
                    operation_id=operation_id,
                    include_payload=False,
                )
            finally:
                await client.aclose()

        return asyncio.run(fetch_status())

    def retry_operation(self, operation_id: str) -> Any:
        """Requeue a failed or cancelled async Retain operation in Hindsight Cloud."""
        if not operation_id:
            raise ValueError("operation_id is required.")

        async def retry() -> Any:
            client = self._get_client()
            try:
                return await client.operations.retry_operation(
                    bank_id=self.bank_id,
                    operation_id=operation_id,
                )
            finally:
                await client.aclose()

        return asyncio.run(retry())

    def document_exists(self, document_id: str) -> bool:
        """Check whether a memory document_id already exists in Hindsight Cloud."""
        if not document_id or not self.is_configured:
            return False

        client = self._get_client()
        try:
            memories = client.list_memories(
                bank_id=self.bank_id,
                document_id=document_id,
                limit=5,
            )
            items = getattr(memories, "items", None) or []
            total = getattr(memories, "total", None)
            if items or (isinstance(total, int) and total > 0):
                return True

            docs = client.list_documents(bank_id=self.bank_id, q=document_id, limit=25)
            for doc in getattr(docs, "items", None) or []:
                if getattr(doc, "id", None) == document_id:
                    return True
            return False
        finally:
            client.close()

    def recall_memory(
        self,
        query: str,
        max_tokens: int = 4096,
        budget: str = "mid",
        tags: Optional[list[str]] = None,
    ) -> Any:
        """Retrieve relevant historical compliance memories using Hindsight Recall."""
        safe_query = redact_credentials(query)
        client = self._get_client()
        try:
            kwargs: Dict[str, Any] = {
                "bank_id": self.bank_id,
                "query": safe_query,
                "max_tokens": max_tokens,
                "budget": budget,
            }
            if tags:
                kwargs["tags"] = [
                    redact_credentials(str(tag).strip())
                    for tag in tags
                    if str(tag).strip()
                ]
            return client.recall(**kwargs)
        finally:
            client.close()

    def reflect_memory(self, query: str, context: Optional[str] = None) -> Any:
        """Synthesize longitudinal audit patterns and risk insights via Hindsight Reflect."""
        safe_query = redact_credentials(query)
        safe_context = redact_credentials(context) if context else None
        client = self._get_client()
        try:
            kwargs: Dict[str, Any] = {"bank_id": self.bank_id, "query": safe_query}
            if safe_context:
                kwargs["context"] = safe_context
            return client.reflect(**kwargs)
        finally:
            client.close()

    def check_status(self, live: bool = False) -> Dict[str, Any]:
        """Check Hindsight Cloud configuration and optionally verify live API connectivity."""
        if not self.is_configured:
            return {
                "configured": False,
                "status": "not_configured",
                "details": {
                    "base_url": self.settings.HINDSIGHT_BASE_URL,
                    "bank_id": self.bank_id,
                    "message": "Set HINDSIGHT_API_KEY in root .env to enable Hindsight Cloud.",
                },
            }

        if not live:
            return {
                "configured": True,
                "status": "configured",
                "details": {
                    "base_url": self.settings.HINDSIGHT_BASE_URL,
                    "bank_id": self.bank_id,
                    "note": "Pass ?live=true to verify live Hindsight Cloud connectivity.",
                },
            }

        client = self._get_client()
        try:
            client.create_bank(
                bank_id=self.bank_id,
                name=f"Compliance Audit Memory ({self.bank_id})",
            )
            return {
                "configured": True,
                "status": "connected",
                "details": {
                    "base_url": self.settings.HINDSIGHT_BASE_URL,
                    "bank_id": self.bank_id,
                },
            }
        except Exception as exc:
            return {
                "configured": True,
                "status": "error",
                "details": {
                    "base_url": self.settings.HINDSIGHT_BASE_URL,
                    "bank_id": self.bank_id,
                    "error": type(exc).__name__,
                    "detail": redact_credentials(str(exc)),
                },
            }
        finally:
            client.close()


hindsight_service = HindsightService()
