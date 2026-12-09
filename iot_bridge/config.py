"""
Konfigurasi Terpusat & Pembangun Topik EMQX
===========================================
Memuat variabel lingkungan dari .env dan memvalidasi nama topik serta event_id
agar aman terhadap karakter ilegal atau path traversal saat menyimpan frame JPEG.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
TOPIC_PREFIX = "smartbelt"


def _resolve_project_path(raw: str | Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


def _parse_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def sanitize_identifier(value: str, field_name: str = "identifier") -> str:
    """Memvalidasi identifier agar hanya berisi huruf, angka, garis bawah, atau hubung."""
    cleaned = (value or "").strip()
    if not SAFE_ID_PATTERN.match(cleaned):
        raise ValueError(
            f"{field_name} tidak valid ('{value}'): hanya boleh berisi [A-Za-z0-9_-] (1-64 karakter)."
        )
    return cleaned


@dataclass(frozen=True)
class Settings:
    device_id: str = "belt-01"
    detection_max_cm: float = 180.0
    close_range_cm: float = 80.0
    event_cooldown_ms: int = 500
    heartbeat_sec: int = 3
    cv_confidence_min: float = 0.60

    emqx_host: str = "localhost"
    emqx_port: int = 1883
    emqx_username: str = ""
    emqx_password: str = ""
    emqx_use_tls: bool = False
    emqx_ca_cert: str = ""

    serial_port: str = "COM3"
    serial_baudrate: int = 115200

    sqlite_db_path: Path = PROJECT_ROOT / "data/runtime/telemetry.db"
    frames_dir: Path = PROJECT_ROOT / "data/runtime/frames"
    risk_model_path: Path = PROJECT_ROOT / "ml/artifacts/risk_model.joblib"

    llm_enabled: bool = False
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.6-flash"
    llm_include_image: bool = True
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    llm_timeout_seconds: int = 45


def load_settings(env_file: str | Path | None = None) -> Settings:
    """Memuat konfigurasi dari berkas .env (jika ada) dan environment variables."""
    if env_file:
        load_dotenv(dotenv_path=env_file, override=False)
    else:
        load_dotenv(override=False)

    return Settings(
        device_id=os.getenv("DEVICE_ID", "belt-01"),
        detection_max_cm=float(os.getenv("DETECTION_MAX_CM", "180")),
        close_range_cm=float(os.getenv("CLOSE_RANGE_CM", "80")),
        event_cooldown_ms=int(os.getenv("EVENT_COOLDOWN_MS", "500")),
        heartbeat_sec=int(os.getenv("HEARTBEAT_SEC", "3")),
        cv_confidence_min=float(os.getenv("CV_CONFIDENCE_MIN", "0.60")),
        emqx_host=os.getenv("EMQX_HOST", "localhost"),
        emqx_port=int(os.getenv("EMQX_PORT", "1883")),
        emqx_username=os.getenv("EMQX_USERNAME", ""),
        emqx_password=os.getenv("EMQX_PASSWORD", ""),
        emqx_use_tls=_parse_bool(os.getenv("EMQX_USE_TLS"), default=False),
        emqx_ca_cert=os.getenv("EMQX_CA_CERT", ""),
        serial_port=os.getenv("SERIAL_PORT", "COM3"),
        serial_baudrate=int(os.getenv("SERIAL_BAUDRATE", "115200")),
        sqlite_db_path=_resolve_project_path(os.getenv("SQLITE_DB_PATH", "data/runtime/telemetry.db")),
        frames_dir=_resolve_project_path(os.getenv("FRAMES_DIR", "data/runtime/frames")),
        risk_model_path=_resolve_project_path(os.getenv("RISK_MODEL_PATH", "ml/artifacts/risk_model.joblib")),
        llm_enabled=_parse_bool(os.getenv("LLM_ENABLED"), default=False),
        llm_provider=os.getenv("LLM_PROVIDER", "gemini").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.6-flash").strip(),
        llm_include_image=_parse_bool(os.getenv("LLM_INCLUDE_IMAGE"), default=True),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip(),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2").strip(),
        llm_timeout_seconds=int(os.getenv("LLM_TIMEOUT_SECONDS", "45")),
    )


def topic_telemetry(device_id: str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/telemetry"


def topic_frame(device_id: str, event_id: str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/frame/{event_id}"


def topic_phone_gps(device_id: str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/phone_gps"


def topic_status(device_id: str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/status"


def parse_frame_topic(topic: str) -> tuple[str, str] | None:
    """Memecah topik smartbelt/{device_id}/frame/{event_id} dan memvalidasi ID-nya."""
    parts = topic.strip().split("/")
    if len(parts) != 4 or parts[0] != TOPIC_PREFIX or parts[2] != "frame":
        return None
    try:
        device_id = sanitize_identifier(parts[1], "device_id")
        event_id = sanitize_identifier(parts[3], "event_id")
    except ValueError:
        return None
    return device_id, event_id


def parse_device_topic(topic: str) -> tuple[str, str] | None:
    """Memecah topik smartbelt/{device_id}/{channel} (telemetry, phone_gps, status)."""
    parts = topic.strip().split("/")
    if len(parts) != 3 or parts[0] != TOPIC_PREFIX:
        return None
    try:
        device_id = sanitize_identifier(parts[1], "device_id")
    except ValueError:
        return None
    return device_id, parts[2]
