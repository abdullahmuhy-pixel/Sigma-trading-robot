import os
import tempfile
import time

import pytest

from sigma import badges, db


@pytest.fixture(autouse=True)
def fresh():
    db.connect(os.path.join(tempfile.mkdtemp(), "b.db"))
    badges._cache.update(t=0)


def add(uid, r, closed_at, sigma_dir=0, status=None):
    db.insert("ideas", {"user_id": uid, "created_at": closed_at - 3600, "symbol": "EURUSD", "timeframe": "H1",
                        "direction": 1, "order_type": "MARKET", "entry": 1.1, "sl": 1.09, "tp": 1.12,
                        "expires_at": closed_at + 9e3, "status": status or ("won" if r > 0 else "lost"),
                        "r_multiple": r, "closed_at": closed_at, "sigma_dir": sigma_dir})


def ts(y, m, d=10):
    return time.mktime((y, m, d, 12, 0, 0, 0, 0, 0))


def test_streaks_follow_close_order():
    rows = [{"r_multiple": r, "closed_at": i} for i, r in enumerate([1, 2, -1, 1, 1, 1, 1, -1, 2])]
    assert badges.streaks(rows) == (4, 1)
    assert badges.streaks(list(reversed(rows))) == (4, 1)          # sorted by close time, not list order
    assert badges.streaks([]) == (0, 0)


def test_trader_of_the_month_needs_five_and_finished_month():
    for r in (2, 2, -1, 2, 1):
        add("ann", r, ts(2026, 10))           # 6R in October
    for r in (2, 2, 2, 2):
        add("bob", r, ts(2026, 10))           # 8R but only 4 trades
    for r in (1, 1, 1, 1, 1, 1):
        add("bob", r, ts(2026, 11))           # November winner
    for r in (3, 3, 3, 3, 3):
        add("cat", r, time.time())            # this month isn't finished yet
    totm = badges.traders_of_the_month()
    assert totm == {"ann": ["2026-10"], "bob": ["2026-11"]}


def test_badges_for_a_trader():
    t0 = ts(2026, 11)
    for i, r in enumerate([1.9, 1.9, 1.9, 1.9, 1.9, -1, 3.2, 1.9, -1, 1.9, 1.9, 1.9]):
        add("ann", r, t0 + i * 60, sigma_dir=1 if i < 10 else -1)
    b = {x["id"]: x for x in badges.for_user("ann", {"plan": "gold", "created_at": "2026-12-01", "role": "member"},
                                               owned_groups=[{"members": 140}], top10={"ann"})}
    got = {k for k, v in b.items() if v["earned"]}
    assert {"first_call", "graded_10", "streak_3", "streak_5", "home_run", "green_month", "in_sync",
            "group_founder", "community_builder", "early_member", "gold_member", "top_10",
            "trader_of_month"} <= got
    assert not b["streak_10"]["earned"] and b["streak_10"]["progress"] == "best 5/10"
    assert not b["sharpshooter"]["earned"] and "/20" in b["sharpshooter"]["progress"]   # only 12 graded
    assert b["trader_of_month"]["months"] == ["November 2026"]
    assert "platinum_member" not in b and "team" not in b      # plan/staff badges aren't shown as goals
    fresh = {x["id"]: x for x in badges.for_user("nobody", {"plan": "free", "created_at": "2027-06-01"})}
    assert not any(x["earned"] for x in fresh.values()) and fresh["graded_10"]["progress"] == "0/10"


def test_curve_is_cumulative():
    for i, r in enumerate([2, -1, 1.5]):
        add("ann", r, ts(2026, 11) + i)
    assert [p["r"] for p in badges.curve("ann")] == [2, 1, 2.5]
