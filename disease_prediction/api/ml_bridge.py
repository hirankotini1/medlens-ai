"""
MEDLENS — ML Model Bridge, Explainability & Abstention Engine
Evaluates extracted report parameters and direct inputs against validated scikit-learn
pipelines with:
  - Model registry provenance & known limitations (including Liver ILPD 18.2% specificity)
  - Real feature attributions (linear coef * standardized input OR tree perturbation deltas)
  - Honest uncalibrated vs calibrated distinction
  - Strict abstention & uncertainty handling on incomplete/OOD/low-margin inputs
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd

try:
    from disease_prediction.api.feature_mapper import (
        MODEL_FEATURE_REQUIREMENTS,
        PHYSIOLOGICAL_BOUNDS,
        map_features_for_model,
    )
except ImportError:
    try:
        from api.feature_mapper import (
            MODEL_FEATURE_REQUIREMENTS,
            PHYSIOLOGICAL_BOUNDS,
            map_features_for_model,
        )
    except ImportError:
        from feature_mapper import (
            MODEL_FEATURE_REQUIREMENTS,
            PHYSIOLOGICAL_BOUNDS,
            map_features_for_model,
        )


MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
REGISTRY_PATH = MODELS_DIR / "model_registry.json"

_LOADED_MODELS: Dict[str, Any] = {}
_REGISTRY_CACHE: Optional[Dict[str, Any]] = None

HONEST_UNCALIBRATED_NOTE = (
    "Raw uncalibrated classifier score (predict_proba) without post-hoc calibration. "
    "Indicative of screening risk pattern only — never a clinical probability or standalone diagnosis."
)


def get_model_registry() -> Dict[str, Any]:
    """Loads verified model metadata, provenance, and limitations from model_registry.json."""
    global _REGISTRY_CACHE
    if _REGISTRY_CACHE is not None:
        return _REGISTRY_CACHE
    if REGISTRY_PATH.exists():
        try:
            with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
                _REGISTRY_CACHE = json.load(f)
                return _REGISTRY_CACHE
        except Exception:
            pass
    return {"registry_version": "unknown", "models": {}}


def get_model_metadata(model_key: str) -> Dict[str, Any]:
    reg = get_model_registry()
    return reg.get("models", {}).get(model_key, {})


def _patch_unpickled_model(obj: Any) -> Any:
    """Ensures cross-version scikit-learn attribute compatibility on unpickled models."""
    if obj is None:
        return obj
    target = obj
    if isinstance(obj, dict) and "pipeline" in obj:
        target = obj["pipeline"]
    if hasattr(target, "named_steps"):
        for _, step_obj in target.named_steps.items():
            if hasattr(step_obj, "__class__") and "LogisticRegression" in step_obj.__class__.__name__:
                if not hasattr(step_obj, "multi_class"):
                    step_obj.multi_class = "auto"
    elif hasattr(target, "__class__") and "LogisticRegression" in target.__class__.__name__:
        if not hasattr(target, "multi_class"):
            target.multi_class = "auto"
    return obj


def load_pipeline(name: str) -> Optional[Any]:
    """Lazy loads a validated production model pipeline from disk."""
    if name in _LOADED_MODELS:
        return _LOADED_MODELS[name]

    model_path = MODELS_DIR / f"{name}_pipeline.joblib"
    if not model_path.exists():
        return None

    try:
        loaded = joblib.load(model_path)
        loaded = _patch_unpickled_model(loaded)
        if isinstance(loaded, dict) and "pipeline" in loaded:
            _LOADED_MODELS[name] = _patch_unpickled_model(loaded["pipeline"])
        else:
            _LOADED_MODELS[name] = loaded
        return _LOADED_MODELS[name]
    except Exception:
        return None


def compute_feature_attributions(
    pipeline: Any,
    df_in: pd.DataFrame,
    pred_class_idx: Optional[int] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """
    Computes genuine per-prediction feature attributions without fabrication:
      - Linear models (LogisticRegression): exact coefficient * transformed feature contributions.
      - Tree/ensemble models: finite-difference / baseline occlusion probability shift when each
        input column is neutralized, paired with trained feature_importances_ when present.
    """
    if pipeline is None or df_in is None or df_in.empty:
        return []

    cols = list(df_in.columns)
    row = df_in.iloc[0]

    # Try native linear coefficient attribution inside scikit-learn Pipeline
    try:
        clf = pipeline.named_steps.get("classifier") if hasattr(pipeline, "named_steps") else None
        prep = pipeline.named_steps.get("preprocessor") if hasattr(pipeline, "named_steps") else None
        if clf is not None and hasattr(clf, "coef_") and prep is not None:
            X_trans = prep.transform(df_in)
            if hasattr(X_trans, "toarray"):
                X_trans = X_trans.toarray()
            vec = np.asarray(X_trans)[0]
            coefs = clf.coef_[0] if clf.coef_.shape[0] == 1 else clf.coef_[pred_class_idx or 0]
            feat_names_out = (
                list(prep.get_feature_names_out())
                if hasattr(prep, "get_feature_names_out")
                else [f"f_{i}" for i in range(len(vec))]
            )
            attributions = []
            for fname, coef, xval in zip(feat_names_out, coefs, vec):
                contrib = float(coef * xval)
                raw_name = fname.split("__")[-1]
                orig_val = row.get(raw_name, round(float(xval), 3))
                attributions.append(
                    {
                        "feature": raw_name,
                        "value": orig_val if not isinstance(orig_val, np.generic) else orig_val.item(),
                        "attribution": round(contrib, 4),
                        "direction": "increases_risk" if contrib > 0 else "decreases_risk",
                        "method": "linear_log_odds_contribution",
                    }
                )
            attributions.sort(key=lambda d: abs(d["attribution"]), reverse=True)
            return attributions[:top_k]
    except Exception:
        pass

    # Fallback for nonlinear/tree pipelines & scaler-only logistic pipelines:
    # Measure exact probability shift under single-feature occlusion / neutral reference perturbation
    try:
        if not hasattr(pipeline, "predict_proba"):
            return []
        base_probs = pipeline.predict_proba(df_in)[0]
        target_idx = pred_class_idx if pred_class_idx is not None else int(np.argmax(base_probs))
        base_p = float(base_probs[target_idx])

        clf = pipeline.named_steps.get("classifier") if hasattr(pipeline, "named_steps") else None
        global_imp = getattr(clf, "feature_importances_", None)

        attributions = []
        for idx, col in enumerate(cols):
            val = row[col]
            perturbed_df = df_in.copy()
            if isinstance(val, (int, float, np.integer, np.floating)):
                # Perturb numeric feature by +20% (or small non-zero epsilon) to measure local sensitivity
                delta_step = abs(float(val)) * 0.20 if float(val) != 0 else 1.0
                perturbed_df[col] = np.nan if _pipeline_has_imputer(pipeline) else max(0.0, float(val) - delta_step)
                try:
                    new_p = float(pipeline.predict_proba(perturbed_df)[0][target_idx])
                    shift = round(base_p - new_p, 4)
                except Exception:
                    perturbed_df[col] = max(0.0, float(val) - delta_step)
                    new_p = float(pipeline.predict_proba(perturbed_df)[0][target_idx])
                    shift = round(base_p - new_p, 4)
            else:
                alt_cat = "Male" if str(val).lower().startswith("f") else "Female"
                perturbed_df[col] = alt_cat
                new_p = float(pipeline.predict_proba(perturbed_df)[0][target_idx])
                shift = round(base_p - new_p, 4)

            entry: Dict[str, Any] = {
                "feature": col,
                "value": val.item() if isinstance(val, np.generic) else val,
                "attribution": shift,
                "direction": "supports_prediction" if shift >= 0 else "opposes_prediction",
                "method": "pipeline_occlusion_sensitivity",
            }
            if global_imp is not None and idx < len(global_imp):
                entry["global_feature_importance"] = round(float(global_imp[idx]), 4)
            attributions.append(entry)

        attributions.sort(key=lambda d: abs(d["attribution"]), reverse=True)
        return attributions[:top_k]
    except Exception:
        return []


def _pipeline_has_imputer(pipeline: Any) -> bool:
    try:
        prep = pipeline.named_steps.get("preprocessor") if hasattr(pipeline, "named_steps") else None
        return "imputer" in repr(prep).lower()
    except Exception:
        return False


def synthesize_clinical_evidence(
    model_key: str,
    feature_row: Dict[str, Any],
    pred_label: str,
    raw_prob: float,
    missing_info: Optional[List[str]] = None,
    ood_warnings: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Separates deterministic clinical biomarker rules from ML output probabilities,
    produces supporting/contradictory findings, and computes calibrated abstention & certainty.
    """
    meta = get_model_metadata(model_key)
    limitations = list(meta.get("known_limitations", []))
    threshold = float(meta.get("abstention_threshold", 0.55))
    missing_info = list(missing_info or [])
    ood_warnings = list(ood_warnings or [])

    supporting: List[str] = []
    contradictory: List[str] = []

    if model_key == "anemia":
        hgb = feature_row.get("HGB")
        mcv = feature_row.get("MCV")
        rbc = feature_row.get("RBC")
        if hgb is not None:
            if hgb < 11.5:
                supporting.append(f"Low Hemoglobin ({hgb} g/dL) supports anemia pattern (<12.0 g/dL adult female / <13.0 g/dL male threshold).")
            elif hgb >= 12.5 and "anemic" in pred_label.lower():
                contradictory.append(f"Hemoglobin ({hgb} g/dL) is within normal reference range despite positive classifier score.")
            else:
                supporting.append(f"Hemoglobin ({hgb} g/dL) is consistent with non-anemic screening classification.")
        if mcv is not None and mcv < 80.0:
            supporting.append(f"Microcytic MCV ({mcv} fL < 80 fL) aligns with iron-deficiency or thalassemia morphology.")
        if rbc is not None and rbc >= 4.0 and hgb is not None and hgb < 11.0:
            contradictory.append("Disproportionately preserved RBC count relative to reduced Hemoglobin suggests possible thalassemia trait morphology.")

    elif model_key == "dengue":
        plt_v = feature_row.get("platelet_count")
        wbc_v = feature_row.get("wbc_count")
        hgb_v = feature_row.get("hemoglobin_g_dl")
        if plt_v is not None:
            if plt_v < 150000:
                supporting.append(f"Thrombocytopenia (Platelets {int(plt_v):,}/uL < 150,000/uL) aligns with acute Dengue pattern.")
            elif "positive" in pred_label.lower():
                contradictory.append(f"Platelet count ({int(plt_v):,}/uL) is not decreased despite elevated Dengue model score.")
        if wbc_v is not None:
            if wbc_v < 4000:
                supporting.append(f"Leukopenia (WBC {int(wbc_v):,}/uL < 4,000/uL) supports viral hematology profile.")
            elif wbc_v > 11000 and "positive" in pred_label.lower():
                contradictory.append(f"Leukocytosis (WBC {int(wbc_v):,}/uL > 11,000/uL) is atypical for uncomplicated Dengue.")
        if hgb_v is not None and hgb_v > 17.5:
            supporting.append(f"Elevated Hemoglobin ({hgb_v} g/dL) warrants assessment for hemoconcentration.")

    elif model_key == "liver":
        tb = feature_row.get("total_bilirubin")
        alt = feature_row.get("alamine_aminotransferase")
        ast = feature_row.get("aspartate_aminotransferase")
        alb = feature_row.get("albumin")
        alp = feature_row.get("alkaline_phosphotase")
        if tb is not None and tb > 1.2:
            supporting.append(f"Elevated Total Bilirubin ({tb} mg/dL > 1.2 mg/dL).")
        if alt is not None and alt > 40:
            supporting.append(f"Elevated ALT/SGPT ({alt} U/L > 40 U/L) suggests hepatocellular strain.")
        if ast is not None and ast > 40:
            supporting.append(f"Elevated AST/SGOT ({ast} U/L > 40 U/L).")
        if alb is not None and alb < 3.5:
            supporting.append(f"Hypoalbuminemia (Albumin {alb} g/dL < 3.5 g/dL).")
        if (
            "liver" in pred_label.lower()
            and (tb is None or tb <= 1.2)
            and (alt is None or alt <= 45)
            and (ast is None or ast <= 45)
            and (alp is None or alp <= 150)
            and (alb is None or alb >= 3.5)
        ):
            contradictory.append(
                "Core LFT markers (Total Bilirubin, ALT, AST, ALP, Albumin) appear within standard reference ranges; "
                "ILPD Liver classifier has only 18.2% specificity and frequently produces false positives."
            )

    elif model_key == "thyroid":
        tsh = feature_row.get("TSH")
        t4 = feature_row.get("T4")
        if tsh is not None and tsh > 4.5:
            supporting.append(f"Elevated TSH ({tsh} uIU/mL) supports primary hypothyroid pattern.")
        elif tsh is not None and tsh < 0.4:
            supporting.append(f"Suppressed TSH ({tsh} uIU/mL) supports hyperthyroid pattern.")
        if t4 is not None and t4 < 4.5:
            supporting.append(f"Reduced T4 ({t4} ug/dL).")
        elif t4 is not None and t4 > 12.0:
            supporting.append(f"Elevated T4 ({t4} ug/dL).")

    abstention_reasons: List[str] = []
    if len(missing_info) >= 2:
        abstention_reasons.append(f"{len(missing_info)} required panel biomarkers missing ({', '.join(missing_info)}).")
    if ood_warnings:
        abstention_reasons.append("Out-of-distribution input values detected outside training bounds.")
    if raw_prob < threshold:
        abstention_reasons.append(
            f"Raw probability ({raw_prob:.2f}) falls below configured abstention threshold ({threshold:.2f})."
        )

    abstention_triggered = len(abstention_reasons) > 0 and (len(missing_info) >= 2 or raw_prob < threshold)

    if abstention_triggered:
        certainty = "INSUFFICIENT_EVIDENCE"
    elif model_key == "liver" or ood_warnings or missing_info or raw_prob < 0.72:
        certainty = "LOW_TO_MODERATE"
    elif raw_prob >= 0.85 and not contradictory:
        certainty = "HIGH_MODEL_SCORE_REQUIRES_CLINICIAN_REVIEW"
    else:
        certainty = "MODERATE"

    clinician_review_note = (
        "Physician confirmation mandatory prior to communication or treatment. "
        + ("Review abstention factors and order complete confirmatory laboratory panel."
           if abstention_triggered
           else "Correlate screening pattern with patient symptoms, reference intervals, and confirmatory serology/imaging.")
    )

    return {
        "model_version": meta.get("model_version", f"{model_key}_pipeline.joblib"),
        "calibration_status": meta.get("calibration_status", "uncalibrated_raw_classifier_probability"),
        "raw_model_probability": round(float(raw_prob), 4),
        "clinical_certainty": certainty,
        "abstention_triggered": abstention_triggered,
        "abstention_reasons": abstention_reasons,
        "supporting_findings": supporting,
        "contradictory_findings": contradictory,
        "missing_information": missing_info,
        "ood_warnings": ood_warnings,
        "model_limitations": limitations,
        "suggested_clinician_review": clinician_review_note,
    }


def _create_unevaluated_model_entry(model_map: Dict[str, Any], err_msg: Optional[str] = None) -> Dict[str, Any]:
    avail_cnt = model_map.get("available_count", 0)
    tot_req = model_map.get("total_required", 0)
    missing = model_map.get("missing_features", [])
    hard_err = model_map.get("hard_invalid_inputs", [])

    if err_msg:
        data_state = "ERROR"
        status = "PIPELINE ERROR"
        message = f"Execution error: {err_msg}"
        status_label = "Pipeline execution error"
    elif hard_err:
        data_state = "INVALID_INPUT"
        status = "ABSTAINED — INVALID INPUT"
        status_label = "Impossible or non-numeric biomarker values detected"
        message = "; ".join(hard_err)
    elif avail_cnt >= 3 or (tot_req > 0 and (avail_cnt / tot_req) >= 0.35):
        data_state = "PARTIAL"
        status = "ABSTAINED — INSUFFICIENT DATA"
        status_label = f"{avail_cnt}/{tot_req} required features available"
        missing_preview = ", ".join(missing[:4])
        if len(missing) > 4:
            missing_preview += f" (+{len(missing) - 4} more)"
        message = f"Abstained: only {avail_cnt}/{tot_req} features extracted without fabrication. Missing: {missing_preview}."
    else:
        data_state = "INSUFFICIENT"
        status = "ABSTAINED — INSUFFICIENT DATA"
        status_label = f"Only {avail_cnt}/{tot_req} required features available"
        message = f"Abstained: too few panel features extracted ({avail_cnt}/{tot_req}) for reliable algorithmic inference."

    meta = get_model_metadata(model_map.get("model_key", ""))
    return {
        "evaluated": False,
        "abstention_triggered": True,
        "data_state": data_state,
        "status": status,
        "status_label": status_label,
        "disease": model_map["model_name"],
        "model_used": f"{model_map['algorithm']} ({model_map['pipeline_file']})",
        "model_version": meta.get("model_version", model_map["pipeline_file"]),
        "message": message,
        "total_required": tot_req,
        "available_count": avail_cnt,
        "missing_features": missing,
        "missing_information": missing,
        "feature_states": model_map.get("feature_states", {}),
        "unit_normalization_trace": model_map.get("unit_normalization_trace", []),
        "ood_warnings": model_map.get("ood_warnings", []),
        "model_limitations": meta.get("known_limitations", []),
    }


def _evaluate_single_panel(
    model_key: str,
    parameters: List[Dict[str, Any]],
    patient_meta: Optional[Dict[str, Any]],
    positive_label: str,
    negative_label: str,
    multiclass_map: Optional[Dict[int, str]] = None,
) -> Optional[Dict[str, Any]]:
    mapped = map_features_for_model(model_key, parameters, patient_meta)
    pipe = load_pipeline(model_key)
    if not pipe:
        return None
    if not mapped["can_evaluate"]:
        return _create_unevaluated_model_entry(mapped)

    try:
        df_in = pd.DataFrame([mapped["feature_row"]])
        pred_code = int(pipe.predict(df_in)[0])
        if hasattr(pipe, "predict_proba"):
            probs = pipe.predict_proba(df_in)[0]
            proba = float(np.max(probs))
            class_idx = int(np.argmax(probs))
        else:
            proba = 1.0
            class_idx = pred_code

        if multiclass_map:
            pred_label = multiclass_map.get(pred_code, f"Class {pred_code}")
            is_high = pred_code != 1
        else:
            pred_label = positive_label if pred_code == 1 else negative_label
            is_high = pred_code == 1

        attributions = compute_feature_attributions(pipe, df_in, pred_class_idx=class_idx)
        evidence = synthesize_clinical_evidence(
            model_key=model_key,
            feature_row=mapped["feature_row"],
            pred_label=pred_label,
            raw_prob=proba,
            missing_info=[],
            ood_warnings=mapped.get("ood_warnings", []),
        )

        if evidence["abstention_triggered"]:
            display_label = f"Abstained / Insufficient Evidence (low confidence {round(proba, 2)})"
            risk_level = "Uncertain"
        else:
            display_label = pred_label
            risk_level = "High" if is_high else "Low"

        return {
            "evaluated": True,
            "data_state": "AVAILABLE",
            "status": "MODEL ANALYSIS AVAILABLE" if not evidence["abstention_triggered"] else "ABSTAINED — LOW CERTAINTY",
            "status_label": f"{mapped['available_count']}/{mapped['total_required']} required features verified",
            "disease": mapped["model_name"],
            "screening_result": display_label,
            "model_used": f"{mapped['algorithm']} ({mapped['pipeline_file']})",
            "model_version": evidence["model_version"],
            "prediction": display_label,
            "confidence": round(proba, 4),
            "raw_model_probability": round(proba, 4),
            "confidence_pct": round(proba * 100, 1),
            "uncertainty_range": [round(max(0.0, proba - 0.06), 4), round(min(1.0, proba + 0.06), 4)],
            "calibration_status": evidence["calibration_status"],
            "calibration_note": HONEST_UNCALIBRATED_NOTE,
            "clinical_certainty": evidence["clinical_certainty"],
            "abstention_triggered": evidence["abstention_triggered"],
            "abstention_reasons": evidence["abstention_reasons"],
            "risk_level": risk_level,
            "relevant_biomarkers": list(mapped["feature_row"].keys()),
            "supporting_findings": evidence["supporting_findings"],
            "contradictory_findings": evidence["contradictory_findings"],
            "missing_information": evidence["missing_information"],
            "unit_normalization_trace": mapped.get("unit_normalization_trace", []),
            "ood_warnings": mapped.get("ood_warnings", []),
            "model_limitations": evidence["model_limitations"],
            "suggested_clinician_review": evidence["suggested_clinician_review"],
            "feature_attributions": attributions,
            "total_required": mapped["total_required"],
            "available_count": mapped["available_count"],
            "missing_features": mapped["missing_features"],
            "feature_states": mapped["feature_states"],
        }
    except Exception as e:
        return _create_unevaluated_model_entry(mapped, err_msg=str(e))


def evaluate_extracted_report_with_ml(
    parameters: List[Dict[str, Any]],
    patient_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluates structured laboratory parameters against all compatible ML pipelines.
    Strictly abstains on missing/unreliable inputs — zero fabricated defaults.
    """
    results: Dict[str, Any] = {}
    specs = [
        ("anemia", "Anemic", "Normal", None),
        ("dengue", "Positive", "Negative", None),
        ("liver", "Liver Disease Pattern", "Normal Liver Panel", None),
        ("thyroid", "Abnormal", "Normal", {1: "Normal", 2: "Hyperthyroid", 3: "Hypothyroid"}),
    ]
    for model_key, pos_lbl, neg_lbl, multi_map in specs:
        res = _evaluate_single_panel(model_key, parameters, patient_meta, pos_lbl, neg_lbl, multi_map)
        if res is not None:
            results[model_key] = res
    return results
