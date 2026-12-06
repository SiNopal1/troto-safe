"""
Loader Inferensi Model Scikit-learn Risk Fusion
===============================================
Memuat bundle risk_model.joblib jika tersedia. Jika model belum dilatih dari data nyata,
prediktor melaporkan status 'model_not_trained' secara jujur tanpa memalsukan AI dengan if-else manual.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from ml.src.train_risk_model import FEATURE_COLUMNS


class RiskPredictor:
    """Wrapper inferensi yang memprediksi tingkat risiko tabrakan (Aman / Waspada / Bahaya)."""

    def __init__(self, model_path: str | Path = "ml/artifacts/risk_model.joblib") -> None:
        self.model_path = Path(model_path)
        self._bundle: dict[str, Any] | None = None
        self.reload()

    def reload(self) -> bool:
        """Memuat ulang artefak model dari disk bila tersedia."""
        if self.model_path.exists():
            self._bundle = joblib.load(self.model_path)
            return True
        self._bundle = None
        return False

    @property
    def is_ready(self) -> bool:
        return self._bundle is not None

    @property
    def model_version(self) -> str:
        if not self._bundle:
            return "untrained"
        return str(self._bundle.get("model_version", "sklearn-v1"))

    def predict(self, features: dict[str, float]) -> dict[str, Any]:
        """Menjalankan prediksi ML dari kamus fitur numerik."""
        if not self._bundle:
            return {
                "risk_label": "untrained",
                "risk_confidence": 0.0,
                "risk_source": "model_not_trained",
                "model_version": "untrained",
                "probabilities": {},
            }

        feature_cols = self._bundle.get("feature_columns", FEATURE_COLUMNS)
        pipeline = self._bundle["pipeline"]
        row = {col: float(features.get(col, 0.0)) for col in feature_cols}
        X_df = pd.DataFrame([row], columns=feature_cols)

        pred_label = str(pipeline.predict(X_df)[0])
        probs_dict: dict[str, float] = {}
        confidence = 1.0

        if hasattr(pipeline, "predict_proba"):
            proba_arr = pipeline.predict_proba(X_df)[0]
            classes = [str(c) for c in pipeline.classes_]
            probs_dict = {cls: round(float(val), 4) for cls, val in zip(classes, proba_arr)}
            confidence = round(float(max(proba_arr)), 4)

        return {
            "risk_label": pred_label,
            "risk_confidence": confidence,
            "risk_source": "sklearn_model",
            "model_version": self.model_version,
            "probabilities": probs_dict,
        }
