"""
Avenqra AI / MedLens — Hospital Digital Twin Discrete-Event Simulation Module (Phase 8)
Runs an isolated discrete-event simulation across OPD arrivals, consultation rooms,
IPD bed pools, and laboratory TAT queues using configurable scenario parameters.
Strictly read-only against live hospital operations; all outputs labeled SIMULATED.
"""

from __future__ import annotations

import heapq
import math
import random
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

try:
    from disease_prediction.api import database as db
    from disease_prediction.api import security as sec
except ImportError:
    try:
        from api import database as db
        from api import security as sec
    except ImportError:
        import database as db
        import security as sec


router = APIRouter(prefix="/api/twin", tags=["Hospital Digital Twin Simulation"])


class SimulationScenarioRequest(BaseModel):
    scenario_name: str = "Baseline Capacity Forecast"
    horizon_hours: int = Field(default=12, ge=1, le=72)
    opd_arrivals_per_hour: float = Field(default=12.0, ge=0.5, le=120.0)
    active_doctors: int = Field(default=4, ge=1, le=50)
    avg_consultation_mins: float = Field(default=12.0, ge=3.0, le=60.0)
    total_beds: int = Field(default=60, ge=5, le=1000)
    initial_occupied_beds: Optional[int] = Field(default=None, ge=0, le=1000)
    admission_rate_from_opd: float = Field(default=0.14, ge=0.0, le=0.9)
    avg_ipd_stay_hours: float = Field(default=36.0, ge=2.0, le=240.0)
    lab_requests_per_opd: float = Field(default=0.45, ge=0.0, le=3.0)
    lab_technicians: int = Field(default=3, ge=1, le=30)
    avg_lab_processing_mins: float = Field(default=28.0, ge=5.0, le=240.0)
    seed: int = Field(default=42, ge=1, le=999999)
    use_live_baseline_snapshot: bool = False


def run_discrete_event_simulation(req: SimulationScenarioRequest) -> Dict[str, Any]:
    """
    Executes a multi-server M/M/c discrete-event simulation for OPD consultations,
    laboratory processing, and IPD bed occupancy without touching operational state.
    """
    baseline_note = "Synthetic scenario parameters supplied directly."
    occupied_init = req.initial_occupied_beds
    if occupied_init is None:
        occupied_init = int(round(req.total_beds * 0.65))

    if req.use_live_baseline_snapshot:
        try:
            q = db.get_live_opd_queue(public_safe=True)
            cnt = q.get("counts", {}).get("waiting", 0)
            baseline_note = f"Read-only OPD queue snapshot observed ({cnt} waiting tokens); simulation remains isolated."
        except Exception:
            pass

    occupied_init = min(max(0, occupied_init), req.total_beds)
    rng = random.Random(req.seed)
    horizon_mins = float(req.horizon_hours) * 60.0

    # Generate Poisson OPD arrivals across the horizon
    arrival_rate_per_min = req.opd_arrivals_per_hour / 60.0
    arrivals: List[float] = []
    t = 0.0
    while True:
        t += rng.expovariate(arrival_rate_per_min)
        if t > horizon_mins:
            break
        arrivals.append(t)

    # Multi-server doctor desk heap: tracks next free minute of each doctor
    doctor_free_at = [0.0] * req.active_doctors
    heapq.heapify(doctor_free_at)

    opd_waits: List[float] = []
    opd_turnaround: List[float] = []
    doctor_busy_time = 0.0

    # Lab multi-server heap
    lab_free_at = [0.0] * req.lab_technicians
    heapq.heapify(lab_free_at)
    lab_tats: List[float] = []
    lab_orders_total = 0

    # Bed pool free timestamps (min-heap of discharge times in minutes)
    bed_release_times: List[float] = []
    for _ in range(occupied_init):
        rem_stay = min(horizon_mins * 2.0, rng.expovariate(1.0 / (req.avg_ipd_stay_hours * 60.0)))
        heapq.heappush(bed_release_times, rem_stay)

    admissions_requested = 0
    admissions_deferred_no_bed = 0
    peak_occupied_beds = occupied_init

    for arr_t in arrivals:
        next_doc = heapq.heappop(doctor_free_at)
        start_t = max(arr_t, next_doc)
        wait_mins = start_t - arr_t
        consult_dur = max(3.0, rng.expovariate(1.0 / req.avg_consultation_mins))
        end_t = start_t + consult_dur
        heapq.heappush(doctor_free_at, end_t)

        opd_waits.append(wait_mins)
        opd_turnaround.append(wait_mins + consult_dur)
        doctor_busy_time += min(consult_dur, max(0.0, horizon_mins - start_t))

        # Lab order branching
        if rng.random() < min(1.0, req.lab_requests_per_opd):
            lab_orders_total += 1
            next_tech = heapq.heappop(lab_free_at)
            lab_start = max(end_t, next_tech)
            proc_dur = max(5.0, rng.expovariate(1.0 / req.avg_lab_processing_mins))
            lab_end = lab_start + proc_dur
            heapq.heappush(lab_free_at, lab_end)
            lab_tats.append(lab_end - end_t)

        # IPD admission branching
        if rng.random() < req.admission_rate_from_opd:
            admissions_requested += 1
            while bed_release_times and bed_release_times[0] <= end_t:
                heapq.heappop(bed_release_times)
            if len(bed_release_times) < req.total_beds:
                stay_mins = rng.expovariate(1.0 / (req.avg_ipd_stay_hours * 60.0))
                heapq.heappush(bed_release_times, end_t + stay_mins)
                peak_occupied_beds = max(peak_occupied_beds, len(bed_release_times))
            else:
                admissions_deferred_no_bed += 1

    # End-of-horizon occupied beds
    while bed_release_times and bed_release_times[0] <= horizon_mins:
        heapq.heappop(bed_release_times)
    ending_occupied = len(bed_release_times)

    avg_wait = round(sum(opd_waits) / len(opd_waits), 2) if opd_waits else 0.0
    p95_wait = round(sorted(opd_waits)[max(0, int(0.95 * len(opd_waits)) - 1)], 2) if opd_waits else 0.0
    avg_lab_tat = round(sum(lab_tats) / len(lab_tats), 2) if lab_tats else 0.0
    total_doc_capacity_mins = req.active_doctors * horizon_mins
    doc_util = round(min(100.0, (doctor_busy_time / total_doc_capacity_mins) * 100.0), 1) if total_doc_capacity_mins > 0 else 0.0
    peak_occ_pct = round((peak_occupied_beds / req.total_beds) * 100.0, 1)

    bottlenecks: List[str] = []
    if avg_wait > 25.0:
        bottlenecks.append(f"OPD Doctor Queue Bottleneck: projected avg wait {avg_wait} min (utilization {doc_util}%).")
    if avg_lab_tat > 45.0:
        bottlenecks.append(f"Laboratory TAT Delay: projected mean lab turnaround {avg_lab_tat} min with {req.lab_technicians} technicians.")
    if admissions_deferred_no_bed > 0 or peak_occ_pct >= 90.0:
        bottlenecks.append(
            f"Bed Capacity Strain: peak occupancy {peak_occ_pct}%, {admissions_deferred_no_bed} projected IPD admissions deferred."
        )

    return {
        "is_simulated": True,
        "label": "SIMULATED DIGITAL TWIN FORECAST",
        "modifies_live_operations": False,
        "simulation_disclaimer": (
            "SIMULATED RESULT ONLY: Output is an isolated discrete-event mathematical projection based on stated "
            "arrival, service, and staffing assumptions. It does not reflect or alter live hospital operations."
        ),
        "scenario_name": req.scenario_name,
        "baseline_note": baseline_note,
        "assumptions": {
            "horizon_hours": req.horizon_hours,
            "opd_arrivals_per_hour": req.opd_arrivals_per_hour,
            "active_doctors": req.active_doctors,
            "avg_consultation_mins": req.avg_consultation_mins,
            "total_beds": req.total_beds,
            "initial_occupied_beds": occupied_init,
            "admission_rate_from_opd": req.admission_rate_from_opd,
            "avg_ipd_stay_hours": req.avg_ipd_stay_hours,
            "lab_technicians": req.lab_technicians,
            "avg_lab_processing_mins": req.avg_lab_processing_mins,
            "random_seed": req.seed,
            "model_type": "Poisson Arrivals + Exponential Service Multi-Server DES (M/M/c approximation)",
        },
        "projected_outcomes": {
            "simulated_opd_arrivals": len(arrivals),
            "avg_opd_wait_mins": avg_wait,
            "p95_opd_wait_mins": p95_wait,
            "doctor_utilization_pct": doc_util,
            "simulated_lab_orders": lab_orders_total,
            "avg_lab_turnaround_mins": avg_lab_tat,
            "simulated_ipd_admissions_requested": admissions_requested,
            "admissions_deferred_due_to_bed_full": admissions_deferred_no_bed,
            "peak_occupied_beds": peak_occupied_beds,
            "peak_bed_occupancy_pct": peak_occ_pct,
            "ending_occupied_beds": ending_occupied,
        },
        "bottlenecks": bottlenecks,
    }


@router.post("/simulate")
def simulate_digital_twin(
    req: SimulationScenarioRequest,
    auth: Dict[str, Any] = Depends(sec.require_roles({sec.ROLE_SUPER_ADMIN, sec.ROLE_HOSPITAL_ADMIN, sec.ROLE_DOCTOR, sec.ROLE_NURSE})),
):
    """Runs an isolated discrete-event hospital operations simulation for capacity planning."""
    return run_discrete_event_simulation(req)
