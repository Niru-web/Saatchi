"""Checks that work without an API key: phone numbers, knowledge search, calendar and quotes."""
import json
from datetime import date, timedelta

from app import calendar_tool, config
from app.knowledge import KnowledgeStore
from app.phone import normalize_phone
from app.tools import ToolRunner


def test_phone():
    assert normalize_phone("whatsapp:+91 98765 43210") == "+919876543210"
    assert normalize_phone("9876543210") == "+919876543210"
    assert normalize_phone("09876543210") == "+919876543210"
    assert normalize_phone("+1 (415) 555-0100") == "+14155550100"


def test_knowledge():
    ks = KnowledgeStore()
    top = ks.search("fan install price")[0]
    assert "Fans" in top["text"], top
    assert "Warranty" in ks.search("warranty days")[0]["text"]


def test_calendar_and_quote(tmp_dir=None):
    worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
    cal = config.DATA_DIR / "calendar.json"
    backup = cal.read_text(encoding="utf-8") if cal.exists() else None
    try:
        cal.write_text("[]", encoding="utf-8")
        d = date.today() + timedelta(days=1)
        while d.strftime("%a") not in worker["working_hours"]["days"]:
            d += timedelta(days=1)
        ds = d.isoformat()
        slots = calendar_tool.free_slots(worker, ds)["slots"]
        assert slots and slots[0] == "09:00", slots
        record = {"_id": "+919000000009", "jobs": [], "address": None, "preferences": [], "notes": [], "open_tickets": []}
        runner = ToolRunner(worker, record)
        res = runner.run("book_job", {"date": ds, "start_time": "10:00", "service": "Fan install", "address": "Velachery"})
        assert res["booked"], res
        assert "10:00" not in calendar_tool.free_slots(worker, ds)["slots"]
        again = runner.run("book_job", {"date": ds, "start_time": "10:00", "service": "x", "address": "y"})
        assert again["booked"] is False
        q = runner.run("get_quote", {"items": [{"service_key": "fan_install", "quantity": 2}]})
        assert q["labour_total"] == 700 and not q["needs_worker_approval"]
        q2 = runner.run("get_quote", {"items": [{"service_key": "rewiring", "quantity": 1}]})
        assert q2["needs_worker_approval"]
    finally:
        cal.write_text(backup if backup is not None else "[]", encoding="utf-8")


if __name__ == "__main__":
    test_phone(); test_knowledge(); test_calendar_and_quote()
    print("All offline tests passed")
