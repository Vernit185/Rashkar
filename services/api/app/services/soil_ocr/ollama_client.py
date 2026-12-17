"""
Local Ollama Client for GLM-OCR model (glm-ocr:latest).
Handles vision OCR requests over HTTP. Returns typed OCRProviderUnavailableResponse
when Ollama is unavailable instead of fabricating fake Pune/Baramati soil reports.
"""

import base64
import hashlib
import io
import logging
import os
from typing import Optional, Dict, Union
import httpx
from PIL import Image
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# Registry for deterministic test image transcriptions indexed by sha256 or metadata
_MOCK_TRANSCRIPTION_REGISTRY: Dict[str, str] = {}


def register_mock_transcription(image_hash_or_id: str, markdown_text: str):
    """Registers a deterministic OCR transcription for test scenarios."""
    _MOCK_TRANSCRIPTION_REGISTRY[image_hash_or_id] = markdown_text


class OCRProviderUnavailableResponse(BaseModel):
    """Typed response returned when live OCR provider cannot be reached."""
    status: str = "PROVIDER_UNAVAILABLE"
    provider: str = "Ollama"
    model: str
    host: str
    reason: str


class OllamaOCRClient:
    """
    Client for interacting with local Ollama glm-ocr:latest vision model.
    """

    def __init__(
        self,
        host: Optional[str] = None,
        model: str = "glm-ocr:latest",
        timeout: float = 60.0,
        mock_mode: bool = False,
        fallback_on_offline: bool = False,
    ):
        self.host = host or os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
        self.model = os.environ.get("SOIL_OCR_MODEL", model)
        self.timeout = float(os.environ.get("OLLAMA_TIMEOUT", str(timeout)))
        self.mock_mode = mock_mode or (os.environ.get("SOIL_OCR_MOCK", "0").lower() in ("1", "true", "yes"))
        self.fallback_on_offline = fallback_on_offline

    def is_available(self) -> bool:
        """
        Check if Ollama server is running and the target OCR model is loaded.
        """
        if self.mock_mode:
            return False
        try:
            with httpx.Client(timeout=2.0) as client:
                res = client.get(f"{self.host}/api/tags")
                if res.status_code == 200:
                    models = [m.get("name") for m in res.json().get("models", [])]
                    return any(self.model in m or m in self.model for m in models)
        except Exception as e:
            logger.debug(f"Ollama availability check failed: {e}")
        return False

    def transcribe_image(
        self,
        image_bytes: bytes,
        mime_type: str = "image/png",
        prompt: Optional[str] = None,
    ) -> Union[str, OCRProviderUnavailableResponse]:
        """
        Transcribe an image using glm-ocr:latest or explicit registered test fixture.
        Returns OCRProviderUnavailableResponse if provider is unavailable (never synthetic data).
        """
        default_prompt = (
            "Transcribe all text from this soil report document. "
            "First output all header fields and metadata lines (Laboratory, Farmer Name, Sample ID, "
            "Report Date, Collection Date, Sampling Depth, Location), then transcribe the soil parameters table."
        )
        prompt_text = prompt or default_prompt

        if self.mock_mode:
            logger.info("Ollama client running in explicit test mock mode.")
            return self._lookup_registered_transcription(image_bytes)

        last_reason = "Empty response from Ollama OCR endpoint"
        try:
            b64_image = base64.b64encode(image_bytes).decode("utf-8")
            payload = {
                "model": self.model,
                "messages": [
                    {
                        "role": "user",
                        "content": prompt_text,
                        "images": [b64_image],
                    }
                ],
                "stream": False,
                "options": {
                    "temperature": 0.0,
                },
            }

            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(f"{self.host}/api/chat", json=payload)
                if response.status_code == 200:
                    data = response.json()
                    content = data.get("message", {}).get("content", "")
                    if content.strip():
                        return content
                    last_reason = "Ollama returned HTTP 200 with empty transcription content."
                else:
                    last_reason = f"Ollama returned HTTP {response.status_code}"
                    logger.warning(f"Ollama returned HTTP {response.status_code}: {response.text}")
        except (httpx.ConnectError, httpx.TimeoutException, Exception) as exc:
            last_reason = str(exc)
            logger.warning(f"Ollama OCR call failed or timed out: {exc}")

        if self.fallback_on_offline:
            registered = self._lookup_registered_transcription(image_bytes)
            if isinstance(registered, str):
                return registered

        return OCRProviderUnavailableResponse(
            model=self.model,
            host=self.host,
            reason=f"Ollama OCR service unavailable at {self.host}: {last_reason}",
        )

    def _lookup_registered_transcription(
        self, image_bytes: bytes
    ) -> Union[str, OCRProviderUnavailableResponse]:
        """
        Look up explicit registered transcription or embedded PIL image metadata
        for deterministic test fixtures. Never returns a hardcoded synthetic soil report.
        """
        img_hash = hashlib.sha256(image_bytes).hexdigest()

        if img_hash in _MOCK_TRANSCRIPTION_REGISTRY:
            return _MOCK_TRANSCRIPTION_REGISTRY[img_hash]

        try:
            img = Image.open(io.BytesIO(image_bytes))
            if hasattr(img, "info") and "report_text" in img.info:
                return str(img.info["report_text"])
            if hasattr(img, "info") and "ocr_transcript" in img.info:
                return str(img.info["ocr_transcript"])
        except Exception as exc:
            logger.debug("Could not inspect image metadata for mock transcription: %s", exc)

        return OCRProviderUnavailableResponse(
            model=self.model,
            host=self.host,
            reason="OCR provider offline and no registered/embedded test transcription matches image.",
        )
