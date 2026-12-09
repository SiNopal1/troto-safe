"""
Antarmuka Provider LLM (Google Gemini API Multimodal & Ollama Lokal)
====================================================================
Mengabstraksikan layanan LLM di belakang antarmuka BaseLLMProvider sehingga
provider cloud dan lokal dapat dipertukarkan tanpa mengubah UI dashboard.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests


@dataclass
class LLMResponse:
    answer: str
    provider_used: str
    used_image: bool
    fallback_triggered: bool
    error_note: str | None
    safety_disclaimer: str
    grounded_context: dict[str, Any] = field(default_factory=dict)


class BaseLLMProvider(ABC):
    """Kontrak dasar seluruh penyedia LLM."""

    name: str = "base"

    @abstractmethod
    def generate(
        self,
        system_prompt: str,
        context_json: str,
        question: str,
        image_path: str | None = None,
    ) -> tuple[str, bool]:
        """Menghasilkan teks jawaban dan boolean apakah gambar ikut dianalisis."""


class GeminiProvider(BaseLLMProvider):
    """Penyedia Google Gemini API (mendukung multimodal teks + foto obstacle JPEG)."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.6-flash",
        timeout_sec: int = 45,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.model = model
        self.timeout_sec = timeout_sec

    def generate(
        self,
        system_prompt: str,
        context_json: str,
        question: str,
        image_path: str | None = None,
    ) -> tuple[str, bool]:
        if not self.api_key or self.api_key == "your_gemini_api_key_here":
            raise RuntimeError("GEMINI_API_KEY belum dikonfigurasi.")

        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=max(15, int(self.timeout_sec)) * 1000),
        )
        prompt_text = (
            f"KONTEKS TELEMETRI NYATA (JSON):\n{context_json}\n\n"
            f"PERTANYAAN PENGGUNA:\n{question}\n\n"
            "Jawablah dalam Bahasa Indonesia secara ringkas, jelas, dan hanya berdasarkan data di atas."
        )

        contents: list[Any] = [prompt_text]
        used_image = False
        if image_path:
            img_file = Path(image_path)
            if img_file.exists() and img_file.is_file():
                contents.append(
                    types.Part.from_bytes(
                        data=img_file.read_bytes(),
                        mime_type="image/jpeg",
                    )
                )
                used_image = True

        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.2,
            max_output_tokens=10000,
            thinking_config=types.ThinkingConfig(
                thinking_level=types.ThinkingLevel.MINIMAL,
            ),
        )
        response = client.models.generate_content(
            model=self.model,
            contents=contents,
            config=config,
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise RuntimeError("Gemini mengembalikan respons kosong.")
        return text, used_image


class OllamaProvider(BaseLLMProvider):
    """Penyedia Ollama lokal untuk mode 100% offline tanpa kuota cloud."""

    name = "ollama"

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "llama3.2",
        timeout_sec: int = 12,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_sec = timeout_sec

    def generate(
        self,
        system_prompt: str,
        context_json: str,
        question: str,
        image_path: str | None = None,
    ) -> tuple[str, bool]:
        # Ollama fallback fokus pada konteks teks grounded agar kompatibel dengan model ringan lokal
        _ = image_path
        user_msg = (
            f"KONTEKS TELEMETRI NYATA (JSON):\n{context_json}\n\n"
            f"PERTANYAAN PENGGUNA:\n{question}\n\n"
            "Jawab dalam Bahasa Indonesia secara jujur hanya berdasarkan JSON konteks."
        )
        resp = requests.post(
            f"{self.base_url}/api/chat",
            json={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                "stream": False,
                "options": {"temperature": 0.2},
            },
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        data = resp.json()
        text = str((data.get("message") or {}).get("content", "")).strip()
        if not text:
            raise RuntimeError("Ollama mengembalikan respons kosong.")
        return text, False
