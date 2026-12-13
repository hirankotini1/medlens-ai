# Avenqra AI / MedLens — Clinical ML Model Evaluation & Audit Report

**Evaluation Date:** 2026-12-13  
**Registry File:** [model_registry.json](file:///c:/Users/aashr/OneDrive/Desktop/learnathon%20medlens/FINAL%20MEDLENS%20(2)%20(1)/FINAL%20MEDLENS%20(2)/FINAL%20MEDLENS/MEDLENS%20AI/learnathon/disease_prediction/models/model_registry.json)  
**Audit Scripts:** [audit_models.py](file:///c:/Users/aashr/OneDrive/Desktop/learnathon%20medlens/FINAL%20MEDLENS%20(2)%20(1)/FINAL%20MEDLENS%20(2)/FINAL%20MEDLENS/MEDLENS%20AI/learnathon/disease_prediction/validation/audit_models.py) | [validation_results.csv](file:///c:/Users/aashr/OneDrive/Desktop/learnathon%20medlens/FINAL%20MEDLENS%20(2)%20(1)/FINAL%20MEDLENS%20(2)/FINAL%20MEDLENS/MEDLENS%20AI/learnathon/disease_prediction/validation/validation_results.csv)

> **IMPORTANT CLINICAL DISCLAIMER:**  
> High holdout accuracy on retrospective public datasets does **not** establish clinical readiness, prospective generalizability, or regulatory clearance (CDSCO / FDA / CE). All models are uncalibrated screening decision-support aids requiring physician verification.

---

## 1. Verified Holdout & Cross-Validation Summary

Metrics below were empirically re-computed directly against saved pipelines in `disease_prediction/models/*.joblib` on stratified 20% holdout splits (`random_state=42`) and the deduplicated malaria test folder (`datasets/malaria_simple/test`):

| Disease Panel | Model Architecture | Holdout `n` | Accuracy | Precision | Sensitivity (Recall) | Specificity | F1 | ROC-AUC | PR-AUC | Brier Score | 5-Bin ECE | 5-Fold CV Acc |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Anemia** | Logistic Regression (`anemia_pipeline.joblib`) | 71 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0148 | 0.0671 | `0.9549 +/- 0.0164` |
| **Dengue** | Random Forest (`dengue_pipeline.joblib`) | 198 | 0.9293 | 0.9323 | 0.9612 | 0.8696 | 0.9466 | 0.9047 | 0.9118 | 0.0722 | 0.0356 | `0.9130 +/- 0.0236` |
| **Liver (ILPD)** | Gradient Boosting (`liver_pipeline.joblib`) | 114 | 0.7368 | 0.7429 | 0.9630 | **0.1818** | 0.8387 | 0.7512 | 0.9057 | 0.1918 | 0.1442 | `0.6930 +/- 0.0294` |
| **Thyroid (3-class)** | Multinomial Logistic Regression (`thyroid_pipeline.joblib`) | 43 | 1.0000 | 1.0000 (wt) | 1.0000 (wt) | Per-class CM | 1.0000 (wt) | 1.0000 (OvR) | — | — | — | `0.9581 +/- 0.0309` |
| **Malaria (Image)** | Gradient Boosting on HSV/morph (`malaria_pipeline.joblib`) | 134 | 0.9403 | 0.9368 | 0.9780 | 0.8605 | 0.9570 | 0.9826 | 0.9927 | 0.0597 | 0.0573 | Fixed deduplicated split |

---

## 2. Critical Findings Resolved During Audit

1. **Liver Disease (ILPD) Specificity Hazard (`18.18%` Specificity / `81.8%` False Positive Rate)**:
   - Holdout confusion matrix: `[[6, 27], [3, 78]]` — 27 out of 33 non-liver control patients are misclassified as Liver Disease Pattern, with a Brier score of `0.1918` and ECE of `0.1442`.
   - Remediation implemented in `ml_bridge.py` & `main.py`:
     - Raised abstention threshold (`0.60`), downgraded `clinical_certainty` to `LOW_TO_MODERATE`, added automatic contradictory-evidence checks when core LFT markers (Total Bilirubin, ALT, AST, ALP, Albumin) are within normal reference bounds, and surfaced an explicit specificity warning on every positive Liver result.
2. **Malaria Documentation Discrepancy Fixed (`97.76%` -> `94.03%`)**:
   - `validation/audit_models.py:492` previously hardcoded `"97.76%"` in markdown template prose while actual `validation_results.csv` and saved `malaria_pipeline.joblib` produce `94.03%` accuracy (`[[37, 6], [2, 89]]` on 134 deduplicated test images). Updated `audit_models.py` to interpolate computed metrics dynamically.
3. **Eliminated Silent Missing-Value Fabrication**:
   - Previously `/api/reports/{id}/analyze-ml` substituted normal constants (`HGB=13.5`, `PLT=250.0`, `total_bilirubin=1.0`, `age=30`, `sex=Female`) whenever biomarkers or demographics were absent, producing confident-looking predictions on empty reports.
   - `feature_mapper.py`, `ml_bridge.py`, and `main.py` now strictly mark absent values `MISSING`, refuse to fabricate defaults, return `422` cleanly on incomplete report panels, and trigger explicit `ABSTAINED / INSUFFICIENT EVIDENCE` responses when key panel markers are absent or below abstention thresholds.
4. **Honest Calibration Labeling**:
   - Removed inaccurate `"Calibrated empirical probability"` wording across all endpoints; every response now sets `calibration_status = "uncalibrated_raw_classifier_probability"` paired with real linear log-odds or tree occlusion attributions (`feature_attributions`).
5. **External Validation Limitation**:
   - All five datasets originate from retrospective single-source datasets (`anemia_clean.csv`, `dengue_clean.csv`, `liver_clean.csv`, `thyroid_clean.csv`, `malaria_simple`). No external multi-hospital clinical validation cohort exists in this repository.
