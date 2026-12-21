"""Queue lifecycle using a dedicated temporary SQLite database."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from disease_prediction.api import database as db


@pytest.fixture
def queue_db(tmp_path, monkeypatch):
    monkeypatch.setenv("AVENQRA_SEED_DEMO", "false")
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "queue.db"))
    db.init_db()
    return db


def test_queue_date_privacy_and_order(queue_db):
    def book(day, name):
        return queue_db.register_patient_appointment({
            "full_name": name, "age": 40, "gender": "Female",
            "appointment_date": day, "department": "Cardiology",
        })

    future = book("2099-01-01", "Future Visitor")
    book("2001-01-01", "Past Visitor")
    first = book(db.opd_today(), "First Visitor")
    second = book(db.opd_today(), "Second Visitor")
    public = db.get_live_opd_queue(public_safe=True)
    assert "Visitor" not in str(public)
    assert public["counts"]["total"] == 2
    assert not public["can_manage"]
    mine = db.get_live_opd_queue(public_safe=True, viewer_patient_id=second["patient_id"])
    assert mine["patient_status"]["queue_position"] == 2
    assert "First Visitor" not in str(mine)

    def call(_):
        try:
            return db.call_next_opd_patient("104")["called"]["appointment_id"]
        except ValueError:
            return None

    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(call, range(2))) == {first["appointment_id"], None}
    current = db.get_live_opd_queue()["rooms"]["104"]["now_serving"]
    assert current["appointment_id"] == first["appointment_id"]
    db.update_appointment_status(first["appointment_id"], "Completed")
    assert call(None) == second["appointment_id"]
    assert db.get_patient_appointment(future["appointment_id"])["status"] == "Confirmed"


def test_walk_in_and_empty_room(queue_db):
    walk = queue_db.issue_walkin_opd_token("Visitor", room_number="202", age=58)
    assert walk["appointment"]["age"] == 58
    assert walk["queue"]["rooms"]["202"]["waiting_count"] == 1
    with pytest.raises(ValueError):
        db.call_next_opd_patient("305")


def test_repeat_booking_keeps_verified_identity_and_pin(queue_db):
    from fastapi.testclient import TestClient
    from disease_prediction.api.main import app
    from disease_prediction.api.security import generate_signed_token

    client = TestClient(app)
    initial = queue_db.register_patient_appointment({"full_name": "Test Visitor", "age": 27})
    pid = initial["patient_id"]
    token = generate_signed_token({"sub": pid, "patient_id": pid, "role": "patient"})
    headers = {"Authorization": f"Bearer {token}"}
    data = {"patient_id": pid, "full_name": "Test Visitor", "age": 27, "appointment_date": "2099-04-05"}
    url = "/api/appointments/mine"
    assert client.post(url, json=data).status_code in (401, 403)
    assert client.post("/api/appointments/register", json=data).status_code == 403
    assert client.post(url, headers=headers, json={**data, "patient_id": "OTHER"}).status_code == 403
    result = client.post(url, headers=headers, json=data)
    assert result.status_code == 200, result.text
    visit = result.json()["appointment"]
    assert visit["patient_id"] == pid and visit["appointment_id"] != initial["appointment_id"]
    assert "pin" not in visit and "access_pin" not in visit
    assert queue_db.authenticate_patient(pid, initial["pin"])
    assert len(queue_db.list_patient_appointments(patient_id=pid)) == 2


def test_visit_changes_schedule_and_queue(queue_db):
    from fastapi.testclient import TestClient
    from disease_prediction.api.main import app
    from disease_prediction.api.security import generate_signed_token

    def headers(pid, role="patient"):
        token = generate_signed_token({"sub": pid, "patient_id": pid, "role": role})
        return {"Authorization": f"Bearer {token}"}

    client = TestClient(app)
    initial = queue_db.register_patient_appointment({"full_name": "Test Visitor", "age": 27})
    pid, aid = initial["patient_id"], initial["appointment_id"]
    url = f"/api/appointments/{aid}/mine"
    req = {"action": "reschedule", "expected_date": initial["appointment_date"],
           "expected_slot": initial["time_slot"], "date": "2099-03-05", "slot": db.VISIT_SLOTS[1]}
    schedule = "/api/opd/schedule?day=2099-03-05"
    assert client.get(schedule, headers=headers(pid)).status_code == 403
    assert client.patch(url, headers=headers("another"), json=req).status_code == 404
    assert client.patch(url, headers=headers(pid), json={**req, "date": "2000-01-01"}).status_code == 409
    assert client.patch(url, headers=headers(pid), json={**req, "slot": "invalid"}).status_code == 409
    result = client.patch(url, headers=headers(pid), json=req)
    assert result.status_code == 200, result.text
    updated = result.json()["appointment"]
    assert updated["appointment_id"] == aid and updated["patient_id"] == pid
    assert updated["appointment_date"] == req["date"] and updated["token_number"] == initial["token_number"]
    assert "access_pin_hash" not in updated
    assert client.patch(url, headers=headers(pid), json=req).status_code == 409
    assert not queue_db.get_live_opd_queue()["queue"]
    desk = client.get(schedule, headers=headers("desk", "receptionist")).json()["visits"]
    assert len(desk) == 1 and desk[0]["appointment_id"] == aid
    assert not {"phone", "access_pin", "access_pin_hash", "doctor_notes"}.intersection(desk[0])
    cancel = {"action": "cancel", "expected_date": req["date"], "expected_slot": req["slot"]}
    assert client.patch(url, headers=headers(pid), json=cancel).status_code == 200
    assert db.get_patient_appointment(aid)["status"] == "Cancelled"
    with pytest.raises(ValueError):
        db.update_appointment_status(aid, "Completed")


def test_attendance_and_encounter_identity(queue_db):
    first = db.register_patient_appointment({"full_name":"First"})
    second = db.register_patient_appointment({"full_name":"Second"})
    pid, aid = first["patient_id"], first["appointment_id"]
    db.update_appointment_status(aid, "No Show", expected_status="Confirmed")
    assert len(db.get_live_opd_queue()["queue"]) == 1
    with pytest.raises(ValueError):
        db.update_appointment_status(aid, "Confirmed", expected_status="Completed")
    db.update_appointment_status(aid, "Confirmed", expected_status="No Show")
    assert db.call_next_opd_patient("101")["called"]["appointment_id"] == aid
    with pytest.raises(ValueError):
        db.change_patient_visit(pid, aid, {"action":"cancel", "expected_date":first["appointment_date"],
                                          "expected_slot":first["time_slot"]})
    for save in (db.create_patient_prescription, db.save_teleconsult_session):
        with pytest.raises(ValueError):
            save({"patient_id":second["patient_id"], "appointment_id":aid, "mark_completed":True})
        with pytest.raises(ValueError):
            save({"patient_id":pid, "mark_completed":True})
    saved = db.save_teleconsult_session({"patient_id":pid, "appointment_id":aid, "soap_s":"Example"})
    with pytest.raises(ValueError):
        db.save_teleconsult_session({"patient_id":second["patient_id"], "session_id":saved["session_id"]})
    assert db.get_patient_appointment(aid)["status"] == "In Consultation"
    db.create_patient_prescription({"patient_id":pid,"appointment_id":aid,"mark_completed":True})
    assert db.get_patient_appointment(aid)["status"] == "Completed"
    assert db.get_patient_appointment(second["appointment_id"])["status"] == "Confirmed"


def test_duplicate_slot_rejected(queue_db):
    data = {"full_name":"Test", "appointment_date":"2099-04-01", "time_slot":db.VISIT_SLOTS[2]}
    first = db.register_patient_appointment(data)
    with pytest.raises(ValueError):
        db.register_patient_appointment({**data, "patient_id":first["patient_id"]})
    another = db.register_patient_appointment({**data, "patient_id":first["patient_id"], "time_slot":db.VISIT_SLOTS[3]})
    with pytest.raises(ValueError):
        db.change_patient_visit(first["patient_id"], another["appointment_id"], {
            "action":"reschedule", "expected_date":another["appointment_date"], "expected_slot":another["time_slot"],
            "date":data["appointment_date"], "slot":data["time_slot"]})
