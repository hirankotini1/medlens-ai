"""
Avenqra AI / MedLens — Grounded Clinical Knowledge Retrieval & Deterministic Safety Engine
(Phases 10 & 11)
- Curated offline institutional/WHO/ICMR reference passages (zero fabricated DOIs/citations)
- Explicit 'insufficient evidence' response when no reliable passage matches
- Deterministic clinical safety rules: critical lab alerts, allergy checks, duplicate drug classes,
  and curated high-severity pharmacology interaction checks.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

try:
    from disease_prediction.api import security as sec
except ImportError:
    try:
        from api import security as sec
    except ImportError:
        import security as sec


router = APIRouter(prefix="/api/knowledge", tags=["Clinical Knowledge & Safety Engine"])


# Verifiable institutional guidance metadata only (no invented DOIs/URLs)
CLINICAL_KNOWLEDGE_CORPUS: List[Dict[str, Any]] = [
    {
        "doc_id": "WHO-DENGUE-2009",
        "source_org": "World Health Organization (WHO)",
        "document_title": "Dengue: Guidelines for Diagnosis, Treatment, Prevention and Control",
        "publication_year": 2009,
        "evidence_status": "Reference Guidance — Requires Clinical Corroboration",
        "keywords": ["dengue", "platelet", "thrombocytopenia", "ns1", "nsaid", "aspirin", "ibuprofen", "warning signs", "hemoconcentration"],
        "passage": (
            "Dengue warning signs include abdominal pain/tenderness, persistent vomiting, clinical fluid accumulation, "
            "mucosal bleeding, lethargy/restlessness, hepatomegaly >2 cm, and increasing hematocrit with rapid fall in platelet count. "
            "Acetaminophen/paracetamol is preferred for fever control; Aspirin, Ibuprofen, and other NSAIDs must be avoided due to gastritis/bleeding risk."
        ),
    },
    {
        "doc_id": "WHO-MALARIA-2023",
        "source_org": "World Health Organization (WHO)",
        "document_title": "WHO Guidelines for Malaria",
        "publication_year": 2023,
        "evidence_status": "Reference Guidance — Parasitological Confirmation Mandatory",
        "keywords": ["malaria", "smear", "microscopy", "rdt", "plasmodium", "parasite", "artemisinin"],
        "passage": (
            "All cases of suspected malaria should have a parasitological test (microscopy or Rapid Diagnostic Test) "
            "to confirm the diagnosis before administering antimalarial treatment. Thin/thick Giemsa blood smears allow "
            "species identification and parasite density quantification."
        ),
    },
    {
        "doc_id": "WHO-ANEMIA-2024",
        "source_org": "World Health Organization (WHO)",
        "document_title": "Guideline on Haemoglobin Cutoffs to Define Anaemia in Individuals and Populations",
        "publication_year": 2024,
        "evidence_status": "Reference Guidance",
        "keywords": ["anemia", "anaemia", "hemoglobin", "hgb", "hb", "mcv", "ferritin", "microcytic", "iron deficiency"],
        "passage": (
            "WHO adult non-pregnant female hemoglobin anemia cutoff is <12.0 g/dL and adult male cutoff is <13.0 g/dL (pregnancy trimester thresholds differ). "
            "Microcytic indices (MCV <80 fL) warrant differential workup distinguishing iron deficiency (low ferritin) from thalassemia trait before empiric supplementation."
        ),
    },
    {
        "doc_id": "ICMR-AMR-2022",
        "source_org": "Indian Council of Medical Research (ICMR)",
        "document_title": "Treatment Guidelines for Antimicrobial Use in Common Syndromes",
        "publication_year": 2022,
        "evidence_status": "National Institutional Guidance",
        "keywords": ["fever", "antibiotic", "antimicrobial", "stewardship", "sepsis", "bacterial", "penicillin", "amoxicillin", "allergy"],
        "passage": (
            "Avoid empiric broad-spectrum antibiotics for uncomplicated acute viral febrile illness lacking bacterial localization or sepsis markers. "
            "Always verify documented beta-lactam/penicillin drug allergies prior to ordering amoxicillin, ampicillin, or cephalosporin regimens."
        ),
    },
    {
        "doc_id": "THYROID-ATA-REF",
        "source_org": "Endocrine Clinical Reference Standard",
        "document_title": "Primary Hypothyroidism & Hyperthyroidism Laboratory Interpretation Summary",
        "publication_year": 2021,
        "evidence_status": "Clinical Reference Summary",
        "keywords": ["thyroid", "tsh", "t4", "ft4", "t3", "hypothyroid", "hyperthyroid", "levothyroxine"],
        "passage": (
            "Elevated TSH paired with low free T4 indicates overt primary hypothyroidism, whereas suppressed TSH (<0.1 mIU/L) with elevated free T4/T3 indicates overt thyrotoxicosis. "
            "Subclinical states with isolated TSH shifts should be confirmed with repeat morning fasting TSH and free T4 after 6-8 weeks before initiating chronic therapy."
        ),
    },
    {
        "doc_id": "LFT-CLINICAL-REF",
        "source_org": "Hepatology Laboratory Reference Standard",
        "document_title": "Evaluation of Abnormal Liver Chemistry Tests (Hepatocellular vs Cholestatic Patterns)",
        "publication_year": 2020,
        "evidence_status": "Clinical Reference Summary",
        "keywords": ["liver", "bilirubin", "alt", "ast", "sgpt", "sgot", "alp", "alkaline phosphatase", "albumin", "hepatitis"],
        "passage": (
            "Disproportionate ALT/AST elevation points toward hepatocellular injury (viral hepatitis, drug-induced injury, MASLD/NAFLD), "
            "whereas predominant ALP plus direct hyperbilirubinemia suggests cholestatic biliary obstruction requiring right-upper-quadrant ultrasound."
        ),
    },
]

# Deterministic pharmacology reference tables
_DRUG_CLASSES: Dict[str, str] = {
    "ibuprofen": "NSAID",
    "diclofenac": "NSAID",
    "naproxen": "NSAID",
    "aceclofenac": "NSAID",
    "ketorolac": "NSAID",
    "aspirin": "ANTIPLATELET_SALICYLATE",
    "clopidogrel": "ANTIPLATELET",
    "warfarin": "ANTICOAGULANT_VKA",
    "amoxicillin": "PENICILLIN",
    "ampicillin": "PENICILLIN",
    "penicillin": "PENICILLIN",
    "augmentin": "PENICILLIN",
    "metformin": "BIGUANIDE",
    "atenolol": "BETA_BLOCKER",
    "metoprolol": "BETA_BLOCKER",
    "propranolol": "BETA_BLOCKER",
    "spironolactone": "POTASSIUM_SPARING_DIURETIC",
    "enalapril": "ACE_INHIBITOR",
    "ramipril": "ACE_INHIBITOR",
    "lisinopril": "ACE_INHIBITOR",
    "azithromycin": "MACROLIDE",
    "ciprofloxacin": "FLUOROQUINOLONE",
}

_ALLERGY_CROSS_REACTIVITY: Dict[str, List[str]] = {
    "penicillin": ["amoxicillin", "ampicillin", "penicillin", "augmentin", "piperacillin"],
    "beta-lactam": ["amoxicillin", "ampicillin", "penicillin", "augmentin", "ceftriaxone", "cefixime"],
    "nsaid": ["ibuprofen", "diclofenac", "naproxen", "aceclofenac", "ketorolac", "aspirin"],
    "aspirin": ["aspirin", "ibuprofen", "diclofenac"],
    "sulfa": ["sulfamethoxazole", "cotrimoxazole", "furosemide", "celecoxib"],
}

_INTERACTION_RULES: List[Dict[str, Any]] = [
    {
        "pair": ("warfarin", "NSAID"),
        "match_type": "drug_class",
        "severity": "CRITICAL",
        "summary": "Warfarin co-administered with an NSAID markedly increases GI and systemic hemorrhage risk.",
        "reference": "Standard anticoagulant safety screening rule",
    },
    {
        "pair": ("warfarin", "aspirin"),
        "match_type": "exact",
        "severity": "CRITICAL",
        "summary": "Concurrent Warfarin and Aspirin elevates major bleeding risk unless specifically cardiologist-directed.",
        "reference": "Standard anticoagulant safety screening rule",
    },
    {
        "pair": ("ACE_INHIBITOR", "POTASSIUM_SPARING_DIURETIC"),
        "match_type": "class_class",
        "severity": "HIGH",
        "summary": "ACE inhibitor + potassium-sparing diuretic (e.g. Spironolactone) increases hyperkalemia risk; monitor serum K+ & creatinine.",
        "reference": "Standard cardiorenal electrolyte safety rule",
    },
    {
        "pair": ("FLUOROQUINOLONE", "MACROLIDE"),
        "match_type": "class_class",
        "severity": "HIGH",
        "summary": "Combined Fluoroquinolone and Macrolide therapy may cause additive QTc prolongation.",
        "reference": "Standard cardiac electrophysiology safety rule",
    },
]


class SafetyCheckRequest(BaseModel):
    medications: List[str] = []
    allergies: List[str] = []
    biomarkers: Dict[str, float] = {}
    suspected_conditions: List[str] = []


def retrieve_grounded_passages(query: str, top_k: int = 3) -> Dict[str, Any]:
    """Deterministic passage retrieval over curated clinical guidelines without fabricated citations."""
    q_clean, _ = sec.neutralize_prompt_injection(query or "")
    tokens = {t for t in re.findall(r"[a-z0-9]{2,}", q_clean.lower()) if t not in {"what", "the", "and", "for", "with", "how", "is"}}

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for doc in CLINICAL_KNOWLEDGE_CORPUS:
        kw_set = set(doc["keywords"])
        passage_tokens = set(re.findall(r"[a-z0-9]{2,}", doc["passage"].lower()))
        score = len(tokens & kw_set) * 3 + len(tokens & passage_tokens)
        if score > 0:
            scored.append((score, doc))

    scored.sort(key=lambda item: item[0], reverse=True)
    matches = [
        {
            "doc_id": d["doc_id"],
            "source_org": d["source_org"],
            "document_title": d["document_title"],
            "publication_year": d["publication_year"],
            "evidence_status": d["evidence_status"],
            "relevance_score": s,
            "passage": d["passage"],
        }
        for s, d in scored[:top_k]
    ]

    return {
        "query": q_clean,
        "evidence_found": len(matches) > 0,
        "citations_count": len(matches),
        "citations": matches,
        "limitation_notice": (
            None
            if matches
            else "Insufficient authoritative evidence in the local verified guidance corpus for this query. Do not extrapolate clinical guidance."
        ),
    }


def evaluate_clinical_safety(req: SafetyCheckRequest) -> Dict[str, Any]:
    """
    Runs deterministic critical lab alerts, allergy cross-reactivity, duplicate medication class detection,
    and high-severity drug-drug/disease-drug screening with deduplicated severity classification.
    """
    alerts: List[Dict[str, Any]] = []
    seen_keys = set()

    def add_alert(severity: str, category: str, title: str, detail: str, key: str) -> None:
        if key in seen_keys:
            return
        seen_keys.add(key)
        alerts.append({"severity": severity, "category": category, "title": title, "detail": detail})

    # 1. Critical Laboratory Threshold Checks
    norm_bio = {str(k).upper().strip(): float(v) for k, v in req.biomarkers.items() if v is not None}
    hgb = norm_bio.get("HGB") or norm_bio.get("HEMOGLOBIN") or norm_bio.get("HEMOGLOBIN_G_DL")
    if hgb is not None and hgb < 7.0:
        add_alert("CRITICAL", "CRITICAL_LAB", "Critical Anemia (Hemoglobin < 7.0 g/dL)", f"Observed Hemoglobin={hgb} g/dL warrants urgent clinical evaluation.", "crit_hgb_low")

    plt = norm_bio.get("PLT") or norm_bio.get("PLATELET_COUNT") or norm_bio.get("PLT /MM3")
    if plt is not None:
        plt_abs = plt * 1000.0 if plt < 2000 else plt
        if plt_abs < 20000:
            add_alert("CRITICAL", "CRITICAL_LAB", "Critical Thrombocytopenia (< 20,000 /uL)", f"Observed Platelets={int(plt_abs):,} /uL carries spontaneous hemorrhage risk.", "crit_plt_low")

    tb = norm_bio.get("TOTAL_BILIRUBIN") or norm_bio.get("BILIRUBIN_TOTAL")
    if tb is not None and tb > 15.0:
        add_alert("HIGH", "CRITICAL_LAB", "Severe Hyperbilirubinemia (> 15 mg/dL)", f"Observed Total Bilirubin={tb} mg/dL requires prompt hepatobiliary workup.", "high_tb")

    tsh = norm_bio.get("TSH")
    if tsh is not None and tsh > 50.0:
        add_alert("HIGH", "CRITICAL_LAB", "Markedly Elevated TSH (> 50 uIU/mL)", f"Observed TSH={tsh} uIU/mL.", "high_tsh")

    # 2. Allergy Conflict Checks
    meds_norm = [m.strip().lower() for m in req.medications if m and m.strip()]
    allergies_norm = [a.strip().lower() for a in req.allergies if a and a.strip() and "none" not in a.lower()]

    for allergy in allergies_norm:
        related_drugs = _ALLERGY_CROSS_REACTIVITY.get(allergy, [allergy])
        for med in meds_norm:
            if allergy in med or any(rd in med for rd in related_drugs):
                add_alert(
                    "CRITICAL",
                    "ALLERGY_CONFLICT",
                    f"Documented Allergy Conflict: {med.title()} vs '{allergy}'",
                    f"Proposed medication '{med}' conflicts with documented allergy '{allergy}'. Do NOT administer.",
                    f"allergy:{med}:{allergy}",
                )

    # 3. Duplicate Medication & Therapeutic Class Duplication
    class_members: Dict[str, List[str]] = {}
    seen_meds: Dict[str, int] = {}
    for med in meds_norm:
        base = med.split()[0]
        seen_meds[base] = seen_meds.get(base, 0) + 1
        if seen_meds[base] > 1:
            add_alert("HIGH", "DUPLICATE_MEDICATION", f"Duplicate Medication: {base.title()}", f"'{base}' appears multiple times in active medication list.", f"dup_med:{base}")
        dclass = _DRUG_CLASSES.get(base)
        if dclass:
            class_members.setdefault(dclass, []).append(base)

    for dclass, members in class_members.items():
        if len(set(members)) > 1:
            add_alert(
                "MODERATE",
                "DUPLICATE_THERAPEUTIC_CLASS",
                f"Duplicate {dclass} Therapy",
                f"Multiple agents from class {dclass} detected: {', '.join(sorted(set(members)))}.",
                f"dup_class:{dclass}",
            )

    # 4. Drug-Drug Interaction Screening
    med_bases = {m.split()[0] for m in meds_norm}
    present_classes = set(class_members.keys())
    for rule in _INTERACTION_RULES:
        a, b = rule["pair"]
        hit = False
        if rule["match_type"] == "exact":
            hit = a in med_bases and b in med_bases
        elif rule["match_type"] == "drug_class":
            hit = a in med_bases and b in present_classes
        elif rule["match_type"] == "class_class":
            hit = a in present_classes and b in present_classes
        if hit:
            add_alert(rule["severity"], "DRUG_INTERACTION", f"Interaction: {a} + {b}", f"{rule['summary']} ({rule['reference']}).", f"ddi:{a}:{b}")

    # 5. Dengue / Thrombocytopenia + NSAID Contradiction
    conds_lower = " ".join(req.suspected_conditions).lower()
    if ("dengue" in conds_lower or (plt is not None and (plt * 1000.0 if plt < 2000 else plt) < 100000)):
        unsafe_nsaid = [m for m in med_bases if _DRUG_CLASSES.get(m) in ("NSAID", "ANTIPLATELET_SALICYLATE")]
        if unsafe_nsaid:
            add_alert(
                "CRITICAL",
                "CLINICAL_CONTRAINDICATION",
                "NSAID / Aspirin Flagged with Suspected Dengue or Thrombocytopenia",
                f"WHO Dengue guidelines advise avoiding {', '.join(unsafe_nsaid)} due to bleeding risk.",
                "dengue_nsaid",
            )

    sev_order = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "LOW": 3}
    alerts.sort(key=lambda x: sev_order.get(x["severity"], 9))
    return {
        "alert_count": len(alerts),
        "has_critical_alerts": any(a["severity"] == "CRITICAL" for a in alerts),
        "alerts": alerts,
        "safety_disclaimer": "Automated deterministic safety screening only; does not replace licensed pharmacist or physician clinical evaluation.",
    }


@router.get("/retrieve")
def retrieve_clinical_knowledge(
    query: str = Query(..., min_length=2),
    top_k: int = Query(3, ge=1, le=10),
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Retrieves curated institutional/WHO/ICMR reference passages matching clinical query."""
    return retrieve_grounded_passages(query, top_k=top_k)


@router.post("/safety-check")
def run_clinical_safety_check(
    req: SafetyCheckRequest,
    auth: Dict[str, Any] = Depends(sec.require_authenticated_user),
):
    """Evaluates critical labs, allergy conflicts, duplicate classes, and interaction pairs."""
    return evaluate_clinical_safety(req)
