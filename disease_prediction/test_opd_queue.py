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
