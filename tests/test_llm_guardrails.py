"""Pengujian guardrails anti-halusinasi, multimodal image passing, dan fallback LLM."""

from __future__ import annotations

from pathlib import Path

from dashboard.simulator import WalkingSimulator
from iot_bridge.storage import BeltStorage
from llm_assistant.context_builder import build_grounded_context, serialize_context_for_llm
from llm_assistant.guardrails import SAFETY_DISCLAIMER, CircuitBreaker, SafeLLMAssistant
from llm_assistant.providers import BaseLLMProvider
from ml.src.risk_predictor import RiskPredictor


class _SpySuccessProvider(BaseLLMProvider):
    name = "gemini_spy"

    def __init__(self) -> None:
        self.called = False
        self.last_image_path: str | None = None
        self.last_context_json: str = ""

    def generate(
        self,
        system_prompt: str,
        context_json: str,
        question: str,
        image_path: str | None = None,
    ) -> tuple[str, bool]:
        self.called = True
        self.last_image_path = image_path
        self.last_context_json = context_json
        return "Terdeteksi obstacle pada jarak 62 cm, motor getar aktif.", bool(image_path)


class _AlwaysFailProvider(BaseLLMProvider):
    name = "gemini_failing"

    def generate(
        self,
        system_prompt: str,
        context_json: str,
        question: str,
        image_path: str | None = None,
    ) -> tuple[str, bool]:
        raise TimeoutError("Simulasi API timeout / kuota habis")


class _OllamaFallbackSpy(BaseLLMProvider):
    name = "ollama"

    def generate(
        self,
        system_prompt: str,
        context_json: str,
        question: str,
        image_path: str | None = None,
    ) -> tuple[str, bool]:
        return "Jawaban dari Ollama lokal berdasarkan data SQLite.", False


def test_no_data_blocks_llm_call_and_prevents_hallucination(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "empty.db", frames_dir=tmp_path / "frames")
    context = build_grounded_context(storage)
    assert context["data_available"] is False

    spy = _SpySuccessProvider()
    assistant = SafeLLMAssistant(primary_provider=spy, enabled=True)
    res = assistant.answer_question("Berapa jarak obstacle sekarang?", context)

    assert spy.called is False
    assert res.provider_used == "guardrail_no_data"
    assert "belum tersedia" in res.answer.lower()
    assert res.safety_disclaimer == SAFETY_DISCLAIMER


def test_multimodal_passes_obstacle_frame_when_available(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "sim.db", frames_dir=tmp_path / "frames")
    predictor = RiskPredictor(model_path=tmp_path / "missing.joblib")
    sim = WalkingSimulator(storage=storage, predictor=predictor)
    sid = sim.run_full_demo_session()

    context = build_grounded_context(storage, session_id=sid)
    assert context["data_available"] is True
    assert context["latest_obstacle_frame_path"] is not None

    spy = _SpySuccessProvider()
    assistant = SafeLLMAssistant(primary_provider=spy, enabled=True, include_image=True)
    res = assistant.answer_question("Apa isi foto obstacle terakhir?", context)

    assert spy.called is True
    assert res.used_image is True
    assert spy.last_image_path == context["latest_obstacle_frame_path"]


def test_circuit_breaker_and_layered_fallback_never_crash(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "sim.db", frames_dir=tmp_path / "frames")
    predictor = RiskPredictor(model_path=tmp_path / "missing.joblib")
    sim = WalkingSimulator(storage=storage, predictor=predictor)
    sid = sim.run_full_demo_session()
    context = build_grounded_context(storage, session_id=sid)

    cb = CircuitBreaker(failure_threshold=2, recovery_seconds=60)
    # Kasus 1: Primary gagal -> fallback ke Ollama sukses
    assistant_1 = SafeLLMAssistant(
        primary_provider=_AlwaysFailProvider(),
        fallback_provider=_OllamaFallbackSpy(),
        enabled=True,
        circuit_breaker=cb,
    )
    res_1 = assistant_1.answer_question("Ringkas perjalanan.", context)
    assert res_1.fallback_triggered is True
    assert res_1.provider_used == "ollama_fallback"

    # Kasus 2: Kedua provider gagal -> tetap aman lewat ringkasan deterministik lokal & circuit breaker terbuka
    assistant_2 = SafeLLMAssistant(
        primary_provider=_AlwaysFailProvider(),
        fallback_provider=_AlwaysFailProvider(),
        enabled=True,
        circuit_breaker=cb,
    )
    res_2 = assistant_2.answer_question("Ringkas perjalanan.", context)
    assert res_2.fallback_triggered is True
    assert res_2.provider_used == "local_summary_fallback"
    assert cb.is_open is True
    assert res_2.safety_disclaimer == SAFETY_DISCLAIMER


def test_context_serialization_and_chat_history_passed_to_gemini(tmp_path: Path) -> None:
    storage = BeltStorage(db_path=tmp_path / "sim.db", frames_dir=tmp_path / "frames")
    storage.update_device_status("belt-01", "online", {"rssi": -55})
    predictor = RiskPredictor(model_path=tmp_path / "missing.joblib")
    sim = WalkingSimulator(storage=storage, predictor=predictor, device_id="belt-01")
    sid = sim.run_full_demo_session()

    context = build_grounded_context(storage, session_id=sid, device_id="belt-01")
    assert context["device_status"] is not None

    history = [
        {"role": "user", "content": "Bagaimana kondisi sekarang?"},
        {"role": "assistant", "content": "Terdeteksi obstacle 62 cm."},
    ]
    serialized = serialize_context_for_llm(context, chat_history=history)
    assert "latest_frame_path" not in serialized
    assert "latest_obstacle_frame_path" not in serialized
    assert serialized["has_obstacle_image"] is True
    assert serialized["last_50_count"] == 16
    assert len(serialized["chat_history"]) == 2

    spy = _SpySuccessProvider()
    assistant = SafeLLMAssistant(primary_provider=spy, enabled=True, include_image=True)
    res = assistant.answer_question(
        "Apakah jaraknya makin dekat?",
        context,
        chat_history=history,
    )
    assert res.provider_used == "gemini_spy"
    assert '"chat_history"' in spy.last_context_json
    assert '"last_50_stats"' in spy.last_context_json
    assert '"timeline_tail"' in spy.last_context_json
