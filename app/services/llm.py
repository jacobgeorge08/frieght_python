from __future__ import annotations

import logging

from app.config import settings

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(self):
        self._chat_model = None
        self._available = False

    async def initialize(self):
        if not settings.openai_api_key:
            logger.info("No OPENAI_API_KEY set. LLM features disabled.")
            return
        try:
            from langchain_openai import ChatOpenAI

            self._chat_model = ChatOpenAI(
                model=settings.llm_model,
                api_key=settings.openai_api_key,
                temperature=0.0,
                max_tokens=256,
            )
            self._available = True
            logger.info(f"LLM client initialized with model: {settings.llm_model}")
        except Exception as e:
            logger.warning(f"Failed to initialize LLM client: {e}")

    @property
    def available(self) -> bool:
        return self._available and self._chat_model is not None

    async def normalize_carrier_name(self, name: str, known_carriers: list[dict]) -> dict | None:
        if not self.available:
            return None

        names = [c["name"] for c in known_carriers]
        prompt = (
            f"Given the carrier name '{name}', find the best match from this list: {names}. "
            f"Return JSON: {{\"matched\": true|false, \"index\": <int>, \"confidence\": <0-1>}} "
            f"Only match if you're highly confident. Return {{}} if no good match."
        )
        try:
            response = await self._chat_model.ainvoke(prompt)
            import json

            content = response.content.strip()
            if "```" in content:
                content = content.split("```")[1]
                if content.startswith("json"):
                    content = content[4:]
            result = json.loads(content)
            if result.get("matched") and result.get("index") is not None:
                idx = int(result["index"])
                if 0 <= idx < len(known_carriers):
                    return {"carrier": known_carriers[idx], "llm_confidence": result.get("confidence", 0.5)}
        except Exception as e:
            logger.warning(f"LLM carrier normalization failed: {e}")
        return None

    async def generate_explanation(self, decision: str, evidence: list[str]) -> str:
        if not self.available:
            return ""
        prompt = (
            f"Write a 1-2 sentence explanation for this freight bill decision: {decision}. "
            f"Evidence: {'; '.join(evidence)}"
        )
        try:
            response = await self._chat_model.ainvoke(prompt)
            return response.content.strip()
        except Exception as e:
            logger.warning(f"LLM explanation generation failed: {e}")
            return ""


_llm_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _llm_client
    if _llm_client is None:
        _llm_client = LLMClient()
    return _llm_client
