"""
Guardrails Anti-Halusinasi, Circuit Breaker & Safety Disclaimer
===============================================================
Menjamin sistem inti tetap berjalan meskipun LLM atau internet mati, serta melarang
asisten mengarang jarak, koordinat, label CV, atau confidence score saat data kosong.
"""

from __future__ import annotations

import json
import time
from typing import Any

from llm_assistant.context_builder import serialize_context_for_llm
from llm_assistant.providers import BaseLLMProvider, LLMResponse

SAFETY_DISCLAIMER = (
    "Catatan Keselamatan: Penjelasan dan saran dari Asisten AI ini hanya bersifat informatif "
    "berbasis konteks data terakhir, dan bukan pengganti sistem keselamatan utama sabuk getar "
    "maupun pendampingan navigasi kritis."
)

SYSTEM_PROMPT = (
    "Anda adalah Customer Service AI resmi untuk perangkat Smart Assistance Wearable Belt "
    "yang membantu pengguna tunanetra dan keluarganya dengan bahasa Indonesia yang ramah, jelas, "
    "empatik, dan solutif.\n"
    "Aturan wajib:\n"
    "1. Selalu dasarkan jawaban Anda pada JSON konteks yang mencakup data terbaru ('latest_event') "
    "serta rekaman 50 data terakhir ('timeline_tail' dan 'last_50_stats').\n"
    "2. Jelaskan tren dari 50 data terakhir (misalnya jarak mendekat/menjauh, frekuensi obstacle, "
    "aktivasi motor getar D22, kamera CV, atau GPS NEO-6M) agar jawaban masuk akal dan kontekstual.\n"
    "3. DILARANG mengarang angka jarak, koordinat, nama jalan, atau nilai confidence yang tidak ada di JSON.\n"
    "4. Jika pengguna menanyakan masalah teknis (sensor, getaran D22, kamera, atau GPS NO_FIX), "
    "berikan langkah solusi praktis berbasis pembacaan terakhir pada JSON.\n"
    "5. Jika 'is_stale' bernilai true, sampaikan dengan jujur bahwa data terakhir merupakan rekaman historis.\n"
    "6. Jangan gunakan karakter em-dash dalam jawaban."
)


class CircuitBreaker:
    """Memutus sementara panggilan API yang gagal berulang agar dashboard tetap responsif."""

    def __init__(self, failure_threshold: int = 2, recovery_seconds: int = 60) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self.failures = 0
        self.opened_at: float | None = None

    def allow_request(self) -> bool:
        if self.opened_at is None:
            return True
        if time.monotonic() - self.opened_at >= self.recovery_seconds:
            self.failures = 0
            self.opened_at = None
            return True
        return False

    def record_success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failure_threshold:
            self.opened_at = time.monotonic()

    @property
    def is_open(self) -> bool:
        return not self.allow_request()


def build_deterministic_local_summary(context: dict[str, Any], question: str = "") -> str:
    """Menyusun jawaban Customer Service faktual lokal berbasis 50 data terakhir tanpa LLM eksternal."""
    _ = question
    if not context.get("data_available"):
        return (
            "Halo! Saya Customer Service AI Smart Belt. Data sensor dan hasil prediksi dari ikat pinggang "
            "belum tersedia di database saat ini. Silakan nyalakan bridge Serial-to-EMQX atau aktifkan "
            "Simulation Mode di sidebar terlebih dahulu agar saya dapat memeriksa kondisi sabuk Anda."
        )

    latest = context.get("latest_event") or {}
    stats_50 = context.get("last_50_stats") or {}
    summary = context.get("recent_summary") or {}

    dist = latest.get("distance_cm")
    dist_str = f"{dist} cm" if dist is not None else "tidak terbaca"
    cv_lbl = latest.get("cv_label", "unknown")
    cv_conf = float(latest.get("cv_confidence") or 0.0) * 100.0
    vibrating = "BERGETAR" if latest.get("vibrating") else "TIDAK BERGETAR"
    pattern = latest.get("haptic_pattern", "off")
    loc_src = latest.get("location_source", "no_fix")
    lat = latest.get("lat")
    lon = latest.get("lon")
    loc_str = f"{lat:.5f}, {lon:.5f} ({loc_src})" if (lat is not None and lon is not None) else f"belum tersedia ({loc_src})"

    n50 = int(context.get("last_50_count") or stats_50.get("record_count") or summary.get("event_count") or 0)
    obs50 = stats_50.get("obstacle_count", summary.get("obstacle_count", 0))
    vib50 = stats_50.get("vibrating_count", summary.get("vibrating_count", 0))
    min50 = stats_50.get("min_distance_cm", summary.get("min_distance_cm", "-"))
    avg50 = stats_50.get("avg_distance_cm", summary.get("avg_distance_cm", "-"))
    trend50 = stats_50.get("distance_trend", "stabil")

    stale_note = ""
    if context.get("is_stale") and context.get("last_updated_seconds_ago") is not None:
        stale_note = f" (Catatan: data terakhir direkam {context['last_updated_seconds_ago']} detik lalu)."

    lines = [
        f"Halo, terima kasih sudah menghubungi Customer Service Smart Belt. Berikut laporan kondisi perangkat ({latest.get('device_id', '-')}) pada {latest.get('timestamp', '-')}{stale_note}:",
        f"- Kondisi terbaru: Jarak terukur {dist_str} (pemicu `{latest.get('trigger_type', '-')}`), hasil CV `{cv_lbl}` (confidence {cv_conf:.1f}%), aktuator D22 `{vibrating}` (pola `{pattern}`).",
        f"- Posisi GPS: {loc_str}.",
        (
            f"- Analisis {n50} data terakhir: terdeteksi {obs50} kejadian obstacle dan {vib50} kali getaran aktif, "
            f"jarak terdekat {min50} cm (rata-rata {avg50} cm, tren jarak: {trend50})."
        ),
    ]
    if loc_src == "no_fix":
        lines.append("- Saran CS: GPS berstatus `NO_FIX` (umum di dalam ruangan); gunakan area dekat jendela/luar ruangan atau isi GPS HP Fallback di sidebar.")
    return "\n".join(lines)


class SafeLLMAssistant:
    """Orkestrator asisten LLM dengan anti-halusinasi, circuit breaker, dan fallback berlapis."""

    def __init__(
        self,
        primary_provider: BaseLLMProvider | None,
        fallback_provider: BaseLLMProvider | None = None,
        enabled: bool = True,
        include_image: bool = True,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        self.primary_provider = primary_provider
        self.fallback_provider = fallback_provider
        self.enabled = enabled
        self.include_image = include_image
        self.circuit_breaker = circuit_breaker or CircuitBreaker()

    def answer_question(
        self,
        question: str,
        context: dict[str, Any],
        attach_obstacle_image: bool | None = None,
        chat_history: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        # 1. Tolak halusinasi bila belum ada data sama sekali
        if not context.get("data_available"):
            return LLMResponse(
                answer=(
                    "Data sensor, lokasi, dan hasil prediksi Computer Vision belum tersedia saat ini. "
                    "Asisten tidak dapat menyimpulkan kondisi perjalanan sebelum perangkat mengirim data atau "
                    "Simulation Mode dijalankan."
                ),
                provider_used="guardrail_no_data",
                used_image=False,
                fallback_triggered=False,
                error_note=None,
                safety_disclaimer=SAFETY_DISCLAIMER,
                grounded_context=context,
            )

        # 2. Jika fitur LLM dimatikan dari .env, gunakan ringkasan faktual lokal
        if not self.enabled or self.primary_provider is None:
            return LLMResponse(
                answer=build_deterministic_local_summary(context, question),
                provider_used="local_summary",
                used_image=False,
                fallback_triggered=False,
                error_note=None,
                safety_disclaimer=SAFETY_DISCLAIMER,
                grounded_context=context,
            )

        use_img = self.include_image if attach_obstacle_image is None else attach_obstacle_image
        img_path = None
        if use_img:
            img_path = context.get("latest_obstacle_frame_path") or context.get("latest_frame_path")

        # Kirim payload JSON ringkas (termasuk riwayat chat singkat bila ada) ke LLM
        prompt_context = serialize_context_for_llm(context, chat_history=chat_history)
        context_json = json.dumps(prompt_context, separators=(",", ":"), ensure_ascii=False)

        errors: list[str] = []

        # 3. Coba provider utama (mis. Google Gemini API) bila circuit breaker tertutup
        if self.circuit_breaker.allow_request():
            try:
                ans, used_img = self.primary_provider.generate(
                    SYSTEM_PROMPT, context_json, question, image_path=img_path
                )
                self.circuit_breaker.record_success()
                return LLMResponse(
                    answer=ans.replace("\u2014", "-"),
                    provider_used=self.primary_provider.name,
                    used_image=used_img,
                    fallback_triggered=False,
                    error_note=None,
                    safety_disclaimer=SAFETY_DISCLAIMER,
                    grounded_context=context,
                )
            except Exception as exc:
                self.circuit_breaker.record_failure()
                errors.append(f"{self.primary_provider.name}: {exc}")
        else:
            errors.append(f"{self.primary_provider.name}: circuit breaker terbuka sementara")

        # 4. Coba fallback lokal (mis. Ollama)
        if self.fallback_provider is not None:
            try:
                ans, used_img = self.fallback_provider.generate(
                    SYSTEM_PROMPT, context_json, question, image_path=None
                )
                return LLMResponse(
                    answer=ans.replace("\u2014", "-"),
                    provider_used=f"{self.fallback_provider.name}_fallback",
                    used_image=used_img,
                    fallback_triggered=True,
                    error_note="; ".join(errors),
                    safety_disclaimer=SAFETY_DISCLAIMER,
                    grounded_context=context,
                )
            except Exception as exc:
                errors.append(f"{self.fallback_provider.name}: {exc}")

        # 5. Fallback terakhir: ringkasan deterministik lokal agar sistem inti tidak pernah error
        return LLMResponse(
            answer=build_deterministic_local_summary(context, question),
            provider_used="local_summary_fallback",
            used_image=False,
            fallback_triggered=True,
            error_note="; ".join(errors),
            safety_disclaimer=SAFETY_DISCLAIMER,
            grounded_context=context,
        )
