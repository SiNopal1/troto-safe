"""
Pipeline Training & Evaluasi Model Scikit-learn Risk Fusion (SIC Batch 8)
========================================================================
Melatih model klasifikasi risiko 3 kelas (Aman, Waspada, Bahaya) dari dataset CSV nyata
hasil rekaman sensor ultrasonik + probabilitas Edge Impulse Vision.
Menghasilkan model_pipeline (.joblib), metrics.json (4 metrik wajib), dan confusion_matrix.png.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

FEATURE_COLUMNS: list[str] = [
    "distance_cm",
    "approach_speed_cm_s",
    "prob_obstacle",
    "prob_tangan",
    "prob_tongkat",
    "prob_clear",
]
PROB_COLUMNS: list[str] = [
    "prob_obstacle",
    "prob_tangan",
    "prob_tongkat",
    "prob_clear",
]
TARGET_COLUMN = "risk_label"


def load_and_clean_dataset(
    csv_path: str | Path,
    min_rows: int = 150,
    min_classes: int = 3,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Memuat, membersihkan, dan memvalidasi dataset CSV nyata sesuai standar SIC Batch 8."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Berkas dataset tidak ditemukan: {path}. "
            "Kumpulkan data sensor nyata terlebih dahulu dengan iot_bridge.dataset_logger."
        )

    raw_df = pd.read_csv(path)
    required_cols = FEATURE_COLUMNS + [TARGET_COLUMN]
    missing_cols = [col for col in required_cols if col not in raw_df.columns]
    if missing_cols:
        raise ValueError(f"Kolom wajib tidak ditemukan pada dataset: {missing_cols}")

    df = raw_df[required_cols].copy()
    initial_rows = len(df)

    # Konversi fitur numerik & buang NaN
    for col in FEATURE_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df[TARGET_COLUMN] = df[TARGET_COLUMN].astype(str).str.strip()
    df.loc[df[TARGET_COLUMN].isin(["", "nan", "None", "null"]), TARGET_COLUMN] = np.nan
    df = df.dropna(subset=required_cols)

    # Filter batas fisik wajar ultrasonik (2 cm s.d. 400 cm)
    df = df[(df["distance_cm"] >= 2.0) & (df["distance_cm"] <= 400.0)].copy()

    # Kliping probabilitas CV agar selalu pada rentang [0.0, 1.0]
    for p_col in PROB_COLUMNS:
        df[p_col] = df[p_col].clip(0.0, 1.0)

    df = df.reset_index(drop=True)
    cleaned_rows = len(df)
    unique_classes = sorted(df[TARGET_COLUMN].unique().tolist())

    if cleaned_rows < min_rows:
        raise ValueError(
            f"Jumlah baris bersih ({cleaned_rows}) kurang dari batas minimal wajib ({min_rows} baris)."
        )
    if len(unique_classes) < min_classes:
        raise ValueError(
            f"Jumlah kelas unik ({len(unique_classes)}: {unique_classes}) kurang dari minimal ({min_classes} kelas)."
        )

    cleaning_report = {
        "source_csv": str(path),
        "raw_rows": initial_rows,
        "cleaned_rows": cleaned_rows,
        "dropped_rows": initial_rows - cleaned_rows,
        "class_distribution": df[TARGET_COLUMN].value_counts().to_dict(),
    }
    return df, cleaning_report


def _build_candidate_models() -> dict[str, Any]:
    """Menyusun kandidat model klasifikasi ringan untuk dibandingkan secara objektif."""
    return {
        "RandomForest": RandomForestClassifier(n_estimators=100, max_depth=6, random_state=42),
        "DecisionTree": DecisionTreeClassifier(max_depth=5, random_state=42),
        "KNN": KNeighborsClassifier(n_neighbors=5),
        "LogisticRegression": LogisticRegression(max_iter=1000, random_state=42),
    }


def _save_confusion_matrix_plot(
    cm: np.ndarray,
    labels: list[str],
    model_name: str,
    out_path: Path,
) -> None:
    """Menyimpan gambar heatmap Confusion Matrix resolusi tinggi untuk laporan & dashboard."""
    fig, ax = plt.subplots(figsize=(6.2, 5.2), dpi=200)
    im = ax.imshow(cm, interpolation="nearest", cmap=plt.cm.Blues)
    ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

    ax.set(
        xticks=np.arange(len(labels)),
        yticks=np.arange(len(labels)),
        xticklabels=labels,
        yticklabels=labels,
        title=f"Confusion Matrix - {model_name}",
        ylabel="Label Sebenarnya",
        xlabel="Label Prediksi Model",
    )
    plt.setp(ax.get_xticklabels(), rotation=25, ha="right", rotation_mode="anchor")

    thresh = cm.max() / 2.0 if cm.size > 0 else 0.0
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(
                j,
                i,
                format(int(cm[i, j]), "d"),
                ha="center",
                va="center",
                color="white" if cm[i, j] > thresh else "#0F2744",
                fontsize=11,
                fontweight="bold",
            )

    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def train_and_evaluate(
    df: pd.DataFrame,
    artifacts_dir: str | Path = "ml/artifacts",
    cleaning_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Melatih seluruh kandidat model, memilih yang terbaik via Macro F1, dan mengekspor artefak."""
    out_dir = Path(artifacts_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    X = df[FEATURE_COLUMNS]
    y = df[TARGET_COLUMN]
    labels = sorted(y.unique().tolist())

    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=0.2,
        stratify=y,
        random_state=42,
    )

    candidates = _build_candidate_models()
    comparison: list[dict[str, Any]] = []
    best_name = ""
    best_f1 = -1.0
    best_pipeline: Pipeline | None = None
    best_pred: np.ndarray | None = None

    for name, estimator in candidates.items():
        pipe = Pipeline([("scaler", StandardScaler()), ("clf", estimator)])
        pipe.fit(X_train, y_train)
        y_pred = pipe.predict(X_test)

        acc = float(accuracy_score(y_test, y_pred))
        prec_m = float(precision_score(y_test, y_pred, average="macro", zero_division=0))
        rec_m = float(recall_score(y_test, y_pred, average="macro", zero_division=0))
        f1_m = float(f1_score(y_test, y_pred, average="macro", zero_division=0))

        comparison.append(
            {
                "model": name,
                "accuracy": round(acc, 4),
                "precision_macro": round(prec_m, 4),
                "recall_macro": round(rec_m, 4),
                "f1_macro": round(f1_m, 4),
            }
        )

        if f1_m > best_f1:
            best_f1 = f1_m
            best_name = name
            best_pipeline = pipe
            best_pred = y_pred

    assert best_pipeline is not None and best_pred is not None

    cm = confusion_matrix(y_test, best_pred, labels=labels)
    report = classification_report(y_test, best_pred, labels=labels, output_dict=True, zero_division=0)
    per_class = {
        lbl: {
            "precision": round(float(report[lbl]["precision"]), 4),
            "recall": round(float(report[lbl]["recall"]), 4),
            "f1_score": round(float(report[lbl]["f1-score"]), 4),
            "support": int(report[lbl]["support"]),
        }
        for lbl in labels
        if lbl in report
    }

    trained_at = datetime.now(timezone.utc).isoformat()
    model_version = f"risk-{best_name.lower()}-v1.0"

    bundle = {
        "pipeline": best_pipeline,
        "feature_columns": FEATURE_COLUMNS,
        "classes": labels,
        "model_name": best_name,
        "model_version": model_version,
        "trained_at": trained_at,
    }
    model_path = out_dir / "risk_model.joblib"
    joblib.dump(bundle, model_path)

    cm_path = out_dir / "confusion_matrix.png"
    _save_confusion_matrix_plot(cm, labels, best_name, cm_path)

    metrics = {
        "selected_model": best_name,
        "model_version": model_version,
        "trained_at": trained_at,
        "dataset_rows": int(len(df)),
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "feature_columns": FEATURE_COLUMNS,
        "labels": labels,
        "accuracy": round(float(accuracy_score(y_test, best_pred)), 4),
        "precision_macro": round(float(precision_score(y_test, best_pred, average="macro", zero_division=0)), 4),
        "precision_weighted": round(float(precision_score(y_test, best_pred, average="weighted", zero_division=0)), 4),
        "recall_macro": round(float(recall_score(y_test, best_pred, average="macro", zero_division=0)), 4),
        "recall_weighted": round(float(recall_score(y_test, best_pred, average="weighted", zero_division=0)), 4),
        "f1_macro": round(float(f1_score(y_test, best_pred, average="macro", zero_division=0)), 4),
        "f1_weighted": round(float(f1_score(y_test, best_pred, average="weighted", zero_division=0)), 4),
        "per_class": per_class,
        "confusion_matrix": cm.tolist(),
        "model_comparison": comparison,
        "cleaning_report": cleaning_report or {},
        "artifacts": {
            "model_path": str(model_path),
            "confusion_matrix_path": str(cm_path),
        },
    }

    metrics_path = out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Latih dan evaluasi model Scikit-learn Risk Fusion (Aman, Waspada, Bahaya)."
    )
    parser.add_argument(
        "--input",
        default="data/processed/risk_dataset_clean.csv",
        help="Path menuju dataset CSV nyata berlabel.",
    )
    parser.add_argument(
        "--artifacts",
        default="ml/artifacts",
        help="Direktori keluaran artefak (.joblib, metrics.json, confusion_matrix.png).",
    )
    parser.add_argument("--min-rows", type=int, default=150, help="Jumlah baris minimal dataset.")
    args = parser.parse_args()

    df, cleaning_report = load_and_clean_dataset(args.input, min_rows=args.min_rows, min_classes=3)
    metrics = train_and_evaluate(df, artifacts_dir=args.artifacts, cleaning_report=cleaning_report)
    print(json.dumps(metrics, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
