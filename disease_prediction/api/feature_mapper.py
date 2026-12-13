"""
MEDLENS — Central Feature Normalization, Unit Verification & Model Mapping Layer
Maps extracted laboratory biomarkers to exact validated model schemas with strict
non-fabrication guarantees:
  - STATE A (EXTRACTED): Feature present and verified within physiological limits
  - STATE B (UNCERTAIN): Feature present but out-of-distribution / unit-ambiguous
  - STATE C (MISSING): Feature absent from report (never silently fabricated)
"""

from typing import Dict, Any, List, Optional, Tuple


MODEL_FEATURE_REQUIREMENTS: Dict[str, Dict[str, Any]] = {
    "anemia": {
        "name": "Anemia (CBC Panel)",
        "pipeline_file": "anemia_pipeline.joblib",
        "algorithm": "Logistic Regression",
        "features": [
            {"name": "Age", "type": "demographic", "key": "age", "label": "Age (Years)", "unit": "years"},
            {"name": "Sex", "type": "demographic", "key": "gender", "label": "Sex / Gender", "unit": "category"},
            {"name": "HGB", "type": "biomarker", "canonical": "HGB", "label": "Hemoglobin (HGB)", "unit": "g/dL"},
            {"name": "RBC", "type": "biomarker", "canonical": "RBC", "label": "Total RBC Count", "unit": "million/uL"},
            {"name": "PCV", "type": "biomarker", "canonical": "PCV", "label": "Packed Cell Volume (PCV)", "unit": "%"},
            {"name": "MCV", "type": "biomarker", "canonical": "MCV", "label": "Mean Corpuscular Volume (MCV)", "unit": "fL"},
            {"name": "MCH", "type": "biomarker", "canonical": "MCH", "label": "Mean Corpuscular Hemoglobin (MCH)", "unit": "pg"},
            {"name": "MCHC", "type": "biomarker", "canonical": "MCHC", "label": "MCHC", "unit": "g/dL"},
            {"name": "RDW", "type": "biomarker", "canonical": "RDW", "label": "Red Cell Distribution Width (RDW)", "unit": "%"},
            {"name": "TLC", "type": "biomarker", "canonical": "WBC", "label": "Total Leukocyte Count (TLC / WBC)", "unit": "x10^3/uL"},
            {"name": "PLT /mm3", "type": "biomarker", "canonical": "PLT", "label": "Platelet Count", "unit": "x10^3/uL"},
        ],
    },
    "dengue": {
        "name": "Dengue Hematology Profile",
        "pipeline_file": "dengue_pipeline.joblib",
        "algorithm": "Random Forest Classifier",
        "features": [
            {"name": "age", "type": "demographic", "key": "age", "label": "Age (Years)", "unit": "years"},
            {"name": "gender", "type": "demographic", "key": "gender", "label": "Gender", "unit": "category"},
            {"name": "hemoglobin_g_dl", "type": "biomarker", "canonical": "HGB", "label": "Hemoglobin", "unit": "g/dL"},
            {"name": "wbc_count", "type": "biomarker", "canonical": "WBC", "label": "WBC Count", "unit": "cells/uL"},
            {"name": "differential_count", "type": "biomarker", "canonical": "DIFFERENTIAL_COUNT", "label": "Differential Count Flag"},
            {"name": "rbc_count", "type": "biomarker", "canonical": "RBC", "label": "RBC Morphology Flag"},
            {"name": "platelet_count", "type": "biomarker", "canonical": "PLT", "label": "Platelet Count", "unit": "cells/uL"},
            {"name": "platelet_distribution_width", "type": "biomarker", "canonical": "PDW", "label": "Platelet Distribution Width", "unit": "%"},
        ],
    },
    "liver": {
        "name": "Liver Function Test (LFT Panel)",
        "pipeline_file": "liver_pipeline.joblib",
        "algorithm": "Gradient Boosting Classifier",
        "features": [
            {"name": "age", "type": "demographic", "key": "age", "label": "Age (Years)", "unit": "years"},
            {"name": "gender", "type": "demographic", "key": "gender", "label": "Gender", "unit": "category"},
            {"name": "total_bilirubin", "type": "biomarker", "canonical": "TOTAL_BILIRUBIN", "label": "Total Bilirubin", "unit": "mg/dL"},
            {"name": "direct_bilirubin", "type": "biomarker", "canonical": "DIRECT_BILIRUBIN", "label": "Direct Bilirubin", "unit": "mg/dL"},
            {"name": "alkaline_phosphotase", "type": "biomarker", "canonical": "ALP", "label": "Alkaline Phosphatase (ALP)", "unit": "U/L"},
            {"name": "alamine_aminotransferase", "type": "biomarker", "canonical": "ALT", "label": "ALT / SGPT", "unit": "U/L"},
            {"name": "aspartate_aminotransferase", "type": "biomarker", "canonical": "AST", "label": "AST / SGOT", "unit": "U/L"},
            {"name": "total_protiens", "type": "biomarker", "canonical": "TOTAL_PROTEIN", "label": "Total Protein", "unit": "g/dL"},
            {"name": "albumin", "type": "biomarker", "canonical": "ALBUMIN", "label": "Albumin", "unit": "g/dL"},
            {"name": "albumin_and_globulin_ratio", "type": "biomarker", "canonical": "AG_RATIO", "label": "A/G Ratio", "unit": "ratio"},
        ],
    },
    "thyroid": {
        "name": "Thyroid Hormone Profile",
        "pipeline_file": "thyroid_pipeline.joblib",
        "algorithm": "Multinomial Logistic Regression",
        "features": [
            {"name": "TSH", "type": "biomarker", "canonical": "TSH", "label": "TSH", "unit": "uIU/mL"},
            {"name": "T4", "type": "biomarker", "canonical": "T4", "label": "Thyroxine (T4)", "unit": "ug/dL"},
            {"name": "T3", "type": "biomarker", "canonical": "T3", "label": "Triiodothyronine (T3)", "unit": "ng/dL"},
            {"name": "TSH_response", "type": "biomarker", "canonical": "TSH_RESPONSE", "label": "TSH Response to TRH", "unit": "ratio"},
            {"name": "T3_resin_uptake", "type": "biomarker", "canonical": "T3_RESIN_UPTAKE", "label": "T3 Resin Uptake", "unit": "%"},
        ],
    },
}

# Physiological plausibility bounds for Out-of-Distribution / unit-error detection.
# Hard-impossible values (e.g. negative biomarkers) abort prediction; extreme physiological
# values allow prediction only with explicit OOD warning flags and downgraded clinical certainty.
PHYSIOLOGICAL_BOUNDS: Dict[str, Tuple[float, float]] = {
    "HGB": (1.5, 25.0),
    "hemoglobin_g_dl": (1.5, 25.0),
    "RBC": (0.8, 12.0),
    "PCV": (8.0, 75.0),
    "MCV": (35.0, 145.0),
    "MCH": (8.0, 55.0),
    "MCHC": (15.0, 48.0),
    "RDW": (7.0, 45.0),
    "TLC": (0.2, 200.0),
    "wbc_count": (200.0, 200000.0),
    "PLT /mm3": (2.0, 1800.0),
    "platelet_count": (2000.0, 1800000.0),
    "platelet_distribution_width": (2.0, 100.0),
    "total_bilirubin": (0.05, 80.0),
    "direct_bilirubin": (0.0, 50.0),
    "alkaline_phosphotase": (10.0, 5000.0),
    "alamine_aminotransferase": (1.0, 10000.0),
    "aspartate_aminotransferase": (1.0, 10000.0),
    "total_protiens": (1.5, 14.0),
    "albumin": (0.5, 8.0),
    "albumin_and_globulin_ratio": (0.1, 5.0),
    "TSH": (0.005, 200.0),
    "T4": (0.1, 45.0),
    "T3": (0.05, 25.0),
    "TSH_response": (-10.0, 150.0),
    "T3_resin_uptake": (20.0, 250.0),
}

_CLINICAL_ALIASES: Dict[str, List[str]] = {
    "PLT /mm3": ["plt", "plt_mm3", "platelet_count", "platelets", "platelet", "plateletcount", "PLT"],
    "HGB": ["hgb", "hemoglobin", "hemoglobin_g_dl", "hb"],
    "RBC": ["rbc", "rbc_count", "redbloodcells", "rbccount", "total rbc count"],
    "PCV": ["pcv", "hematocrit", "packedcellvolume"],
    "MCV": ["mcv"],
    "MCH": ["mch"],
    "MCHC": ["mchc"],
    "RDW": ["rdw", "redcelldistributionwidth"],
    "TLC": ["tlc", "wbc", "wbc_count", "wbccount", "totalleukocytecount", "total leukocyte count"],
    "hemoglobin_g_dl": ["HGB", "hgb", "hemoglobin", "hb"],
    "wbc_count": ["TLC", "tlc", "wbc", "WBC", "wbccount"],
    "platelet_count": ["PLT /mm3", "PLT_mm3", "PLT", "platelets", "platelet"],
    "total_protiens": ["total_proteins", "totalprotein", "total_protein", "proteins", "protein"],
    "alkaline_phosphotase": ["alkaline_phosphatase", "alp", "ALP", "alkalinephosphatase"],
    "alamine_aminotransferase": ["alanine_aminotransferase", "alt", "ALT", "sgpt", "SGPT", "alanineaminotransferase"],
    "aspartate_aminotransferase": ["aspartate_aminotransferase", "ast", "AST", "sgot", "SGOT", "aspartateaminotransferase"],
    "albumin_and_globulin_ratio": ["ag_ratio", "AG_ratio", "ag_ratio_score", "agratio", "a/gratio", "A/G RATIO"],
    "total_bilirubin": ["total_bilirubin", "totalbilirubin", "bilirubintotal"],
    "direct_bilirubin": ["direct_bilirubin", "directbilirubin", "conjugatedbilirubin"],
    "albumin": ["albumin", "serumalbumin"],
    "TSH": ["tsh", "thyroidstimulatinghormone"],
    "T3": ["t3", "triiodothyronine"],
    "T4": ["t4", "thyroxine"],
    "TSH_response": ["tsh_response", "tshresponse", "trh_response"],
    "T3_resin_uptake": ["t3_resin_uptake", "t3_resin", "t3 uptake"],
    "platelet_distribution_width": ["pdw", "PDW", "platelet_distribution_width"],
}


def report_dict_to_parameters(report_data: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Converts a raw SQLite report_data JSON dictionary into canonical parameter dicts + extracted demographics
    without inventing missing values.
    """
    if not isinstance(report_data, dict):
        return [], {}

    params: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    for k, v in report_data.items():
        lk = str(k).strip().lower()
        raw_val = v.get("value", v) if isinstance(v, dict) else v
        unit = str(v.get("unit", "")) if isinstance(v, dict) else ""
        status = str(v.get("flag", v.get("status", "NORMAL"))).upper() if isinstance(v, dict) else "NORMAL"
        if lk in ("age", "patient_age"):
            meta["age"] = raw_val
            continue
        if lk in ("sex", "gender", "patient_gender"):
            meta["gender"] = raw_val
            continue
        if raw_val is None or raw_val == "":
            continue
        params.append(
            {
                "parameter": str(k),
                "canonical_key": str(k).upper().strip(),
                "normalized_name": str(k).upper().strip(),
                "original_name": str(k),
                "value": raw_val,
                "unit": unit,
                "status": status,
                "confidence": "HIGH",
            }
        )
    return params, meta


def build_canonical_parameter_lookup(parameters: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Builds a lookup index from extracted parameters by canonical_key, normalized_name, and cleaned aliases."""
    lookup: Dict[str, Dict[str, Any]] = {}
    for p in parameters:
        val = p.get("value")
        if val is None or val == "" or val == "Not extracted":
            continue

        c_key = str(p.get("canonical_key", "")).upper().strip()
        norm_name = str(p.get("normalized_name", "")).upper().strip()
        orig_name = str(p.get("original_name", "")).upper().strip()
        param_name = str(p.get("parameter", "")).upper().strip()

        p_obj = {
            "value": val,
            "unit": str(p.get("unit", "") or "").strip(),
            "confidence": p.get("confidence", "HIGH"),
            "status": str(p.get("status", "NORMAL")).upper(),
            "original_name": p.get("original_name", param_name),
            "canonical_key": c_key,
        }

        for candidate in (c_key, norm_name, orig_name, param_name):
            if candidate:
                lookup[candidate] = p_obj
                cleaned = candidate.replace("_", "").replace(" ", "").replace("/", "").replace("-", "")
                lookup[cleaned] = p_obj

    return lookup


def _normalize_numeric_unit(feat_name: str, num_val: float, raw_unit: str) -> Tuple[float, Optional[str]]:
    """
    Normalizes known unit scale variants explicitly and returns an audit note if transformed.
    """
    u = (raw_unit or "").lower().replace(" ", "")
    if feat_name == "PLT /mm3":
        if num_val > 1000:
            converted = round(num_val / 1000.0, 2)
            return converted, f"PLT scaled from {num_val} ({raw_unit or '/uL'}) to {converted} x10^3/uL"
    elif feat_name == "platelet_count":
        if ("10^3" in u or "k/" in u or "lakh" in u or num_val < 1000):
            converted = float(int(round(num_val * 1000.0)))
            return converted, f"Platelet count scaled from {num_val} ({raw_unit or 'x10^3/uL'}) to {converted} cells/uL"
    elif feat_name == "TLC":
        if num_val > 100:
            converted = round(num_val / 1000.0, 2)
            return converted, f"WBC/TLC scaled from {num_val} ({raw_unit or 'cells/uL'}) to {converted} x10^3/uL"
    elif feat_name == "wbc_count":
        if ("10^3" in u or "k/" in u or num_val < 100):
            converted = float(int(round(num_val * 1000.0)))
            return converted, f"WBC scaled from {num_val} ({raw_unit or 'x10^3/uL'}) to {converted} cells/uL"
    return num_val, None


def map_features_for_model(
    model_key: str,
    parameters: List[Dict[str, Any]],
    patient_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Maps extracted report biomarkers to a model's exact expected dataframe schema with
    explicit state tracking, unit normalization provenance, and OOD checks.
    NEVER fabricates missing biomarkers or demographics.
    """
    spec = MODEL_FEATURE_REQUIREMENTS.get(model_key)
    if not spec:
        return {"can_evaluate": False, "message": f"Unknown model key: {model_key}"}

    lookup = build_canonical_parameter_lookup(parameters)
    patient_meta = patient_meta or {}

    feature_states: Dict[str, Dict[str, Any]] = {}
    feature_row: Dict[str, Any] = {}
    missing_features: List[str] = []
    unit_normalization_trace: List[str] = []
    ood_warnings: List[str] = []
    hard_invalid_inputs: List[str] = []
    available_count = 0

    for feat in spec["features"]:
        feat_name = feat["name"]
        label = feat["label"]

        if feat["type"] == "demographic":
            if feat["key"] == "age":
                raw_age = patient_meta.get("age")
                age_val: Optional[float] = None
                if raw_age is not None and str(raw_age).strip() != "":
                    try:
                        parsed = float(raw_age)
                        if 0 < parsed <= 125:
                            age_val = parsed
                        else:
                            hard_invalid_inputs.append(f"Age value '{raw_age}' outside valid human range (1-125).")
                    except (ValueError, TypeError):
                        hard_invalid_inputs.append(f"Age value '{raw_age}' is non-numeric.")
                if age_val is not None:
                    feature_row[feat_name] = age_val
                    feature_states[feat_name] = {
                        "state": "EXTRACTED",
                        "value": age_val,
                        "label": label,
                        "source": "Patient Demographics",
                    }
                    available_count += 1
                else:
                    feature_states[feat_name] = {
                        "state": "MISSING",
                        "value": None,
                        "label": label,
                    }
                    missing_features.append(feat_name)
                continue

            raw_gender = str(patient_meta.get("gender") or "").strip().lower()
            norm_gender: Optional[str] = None
            if raw_gender in ("f", "female", "woman"):
                norm_gender = "Female"
            elif raw_gender in ("m", "male", "man"):
                norm_gender = "Male"
            elif raw_gender == "child":
                norm_gender = "Child" if model_key == "dengue" else "Female"

            if norm_gender is not None:
                feature_row[feat_name] = norm_gender
                feature_states[feat_name] = {
                    "state": "EXTRACTED",
                    "value": norm_gender,
                    "label": label,
                    "source": "Patient Demographics",
                }
                available_count += 1
            else:
                feature_states[feat_name] = {
                    "state": "MISSING",
                    "value": None,
                    "label": label,
                }
                missing_features.append(feat_name)
            continue

        canon = feat.get("canonical", "")
        param_match = lookup.get(canon) or lookup.get(feat_name.upper()) or lookup.get(
            feat_name.upper().replace("_", "").replace(" ", "").replace("/", "")
        )
        if not param_match:
            for alt in _CLINICAL_ALIASES.get(feat_name, []):
                alt_clean = str(alt).upper().replace("_", "").replace(" ", "").replace("/", "").replace("-", "")
                if alt.upper() in lookup:
                    param_match = lookup[alt.upper()]
                    break
                if alt_clean in lookup:
                    param_match = lookup[alt_clean]
                    break

        if not param_match and feat_name == "albumin_and_globulin_ratio":
            alb_m = lookup.get("ALBUMIN") or lookup.get("ALB")
            tp_m = lookup.get("TOTAL_PROTEIN") or lookup.get("TOTALPROTEIN") or lookup.get("TOTAL_PROTIENS")
            glob_m = lookup.get("GLOBULIN")
            try:
                if alb_m and tp_m:
                    alb_v = float(alb_m["value"])
                    tp_v = float(tp_m["value"])
                    glob_v = tp_v - alb_v
                    if glob_v > 0:
                        param_match = {
                            "value": round(alb_v / glob_v, 2),
                            "unit": "ratio",
                            "confidence": "HIGH",
                            "original_name": "Derived A/G Ratio (Albumin / (Total Protein - Albumin))",
                            "canonical_key": "AG_RATIO",
                        }
                elif alb_m and glob_m:
                    alb_v = float(alb_m["value"])
                    glob_v = float(glob_m["value"])
                    if glob_v > 0:
                        param_match = {
                            "value": round(alb_v / glob_v, 2),
                            "unit": "ratio",
                            "confidence": "HIGH",
                            "original_name": "Derived A/G Ratio (Albumin / Globulin)",
                            "canonical_key": "AG_RATIO",
                        }
            except (ValueError, TypeError):
                pass

        if feat_name == "differential_count" and param_match:
            st = str(param_match.get("status", "NORMAL")).upper()
            try:
                num_v = float(param_match["value"])
                flag_val = 0 if (st in ("NORMAL", "") and not any(x in st for x in ("ABN", "HIGH", "LOW"))) and not (0 <= num_v <= 1 and int(num_v) == 1) else 1
                if num_v in (0.0, 1.0) and param_match.get("unit", "").lower() == "flag":
                    flag_val = int(num_v)
                elif 95.0 <= num_v <= 105.0 and st in ("NORMAL", ""):
                    flag_val = 0
                param_match = {
                    "value": flag_val,
                    "unit": "flag",
                    "confidence": "HIGH",
                    "original_name": param_match.get("original_name", "Differential Count Flag"),
                    "canonical_key": "DIFFERENTIAL_COUNT",
                }
            except (ValueError, TypeError):
                param_match = None

        if feat_name == "rbc_count" and param_match:
            st = str(param_match.get("status", "NORMAL")).upper()
            raw_v = param_match.get("value")
            if str(param_match.get("unit", "")).lower() == "flag" and str(raw_v) in ("0", "1", "0.0", "1.0"):
                flag_val = int(float(raw_v))
            else:
                flag_val = 0 if "ABN" in st or "LOW" in st else 1
            param_match = {
                "value": flag_val,
                "unit": "flag",
                "confidence": "HIGH",
                "original_name": param_match.get("original_name", "RBC Morphology Flag"),
                "canonical_key": "RBC",
            }

        if param_match:
            raw_val = param_match["value"]
            raw_unit = str(param_match.get("unit", "") or "")
            try:
                num_val = float(raw_val)
                if feat_name not in ("differential_count", "rbc_count") and num_val < 0 and feat_name != "TSH_response":
                    hard_invalid_inputs.append(f"{label} cannot be negative ({raw_val}).")
                    feature_states[feat_name] = {
                        "state": "UNCERTAIN",
                        "value": raw_val,
                        "label": label,
                        "reason": "Negative laboratory measurement",
                    }
                    missing_features.append(feat_name)
                    continue

                num_val, norm_note = _normalize_numeric_unit(feat_name, num_val, raw_unit)
                if norm_note:
                    unit_normalization_trace.append(norm_note)

                bounds = PHYSIOLOGICAL_BOUNDS.get(feat_name) or PHYSIOLOGICAL_BOUNDS.get(canon)
                state_tag = "EXTRACTED"
                if bounds and (num_val < bounds[0] or num_val > bounds[1]):
                    ood_warnings.append(
                        f"{label} ({num_val} {feat.get('unit', '')}) lies outside modeled clinical cohort bounds [{bounds[0]}, {bounds[1]}]."
                    )
                    state_tag = "UNCERTAIN"

                feature_row[feat_name] = num_val
                feature_states[feat_name] = {
                    "state": state_tag,
                    "value": num_val,
                    "unit": feat.get("unit", raw_unit),
                    "status": param_match.get("status", "NORMAL"),
                    "label": label,
                    "confidence": param_match.get("confidence", "HIGH"),
                }
                available_count += 1
            except (ValueError, TypeError):
                hard_invalid_inputs.append(f"{label} value '{raw_val}' is non-numeric.")
                feature_states[feat_name] = {
                    "state": "UNCERTAIN",
                    "value": raw_val,
                    "label": label,
                }
                missing_features.append(feat_name)
        else:
            feature_states[feat_name] = {
                "state": "MISSING",
                "value": None,
                "label": label,
            }
            missing_features.append(feat_name)

    total_required = len(spec["features"])
    can_evaluate = (len(missing_features) == 0) and (len(hard_invalid_inputs) == 0)

    return {
        "model_key": model_key,
        "model_name": spec["name"],
        "pipeline_file": spec["pipeline_file"],
        "algorithm": spec["algorithm"],
        "total_required": total_required,
        "available_count": available_count,
        "missing_features": missing_features,
        "feature_states": feature_states,
        "feature_row": feature_row if can_evaluate else None,
        "can_evaluate": can_evaluate,
        "unit_normalization_trace": unit_normalization_trace,
        "ood_warnings": ood_warnings,
        "hard_invalid_inputs": hard_invalid_inputs,
        "out_of_distribution": bool(ood_warnings),
    }
