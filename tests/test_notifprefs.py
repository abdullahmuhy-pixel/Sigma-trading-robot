import os
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

from sigma import db, members, notifprefs, push


def test_prefs_and_quiet_hours(monkeypatch):
    db.connect(os.path.join(tempfile.mkdtemp(), "np.db"))
    lagos = ZoneInfo("Africa/Lagos")
    with members.run_as({"id": "m1", "owner": False}):
        assert notifprefs.allowed("signals")                       # everything on by default
        t = members.set_tz("Africa/Lagos")
        try:
            p = notifprefs.save({"kinds": {"groups": False}, "quiet": {"on": True, "from": "22:00", "to": "7:00"}})
        finally:
            members._tz.reset(t)
        assert p["quiet"] == {"on": True, "from": "22:00", "to": "07:00"} and p["tz"] == "Africa/Lagos"
        assert not notifprefs.allowed("groups")
        night, day = datetime(2026, 12, 8, 23, 30, tzinfo=lagos), datetime(2026, 12, 8, 12, 0, tzinfo=lagos)
        assert not notifprefs.allowed("signals", night) and notifprefs.allowed("signals", day)
        assert notifprefs.allowed("price", night)                   # price alerts come through
        early = datetime(2026, 12, 9, 6, 59, tzinfo=lagos)
        assert not notifprefs.allowed("watch", early)
        # the night window in Lagos time even when the server clock is elsewhere
        assert not notifprefs.allowed("signals", datetime(2026, 12, 8, 22, 30, tzinfo=ZoneInfo("UTC")))   # 23:30 Lagos
        assert notifprefs.save({"quiet": {"from": "bad"}})["quiet"]["from"] == "22:00"
    with members.run_as({"id": "m2", "owner": False}):
        assert notifprefs.allowed("groups")                         # someone else's settings
    sent = []
    monkeypatch.setattr(members, "spawn", lambda fn, *a: sent.append(1))
    with members.run_as({"id": "m1", "owner": False}):
        push.notify("t", "b", kind="groups")
        push.notify("t", "b", kind="price")
    assert sent == [1]
