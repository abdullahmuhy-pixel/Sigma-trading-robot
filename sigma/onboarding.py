"""Getting started: four first steps for a new member, ticked off from what they've actually done
(so it works across devices). Hidden once they're all done or the member dismisses it."""
from __future__ import annotations

from . import db

STEPS = [
    ("chart", "Open the live chart", "Pick a market and add an indicator or draw a line.", "#chart"),
    ("analysis", "Ask Sigma to analyse a chart", "Sigma draws its entry, stop and targets on your chart.", "#chart"),
    ("practice", "Place a paper trade", "Practise with paper money - your record starts with your first closed trade.", "#paper"),
    ("alerts", "Set a price alert or turn on notifications", "Get told when price reaches your level or Sigma finds a setup.", "#chart"),
]


def status(uid: str) -> dict:
    seen = db.kv_get(f"onboard:{uid}") or {}
    if seen.get("dismissed"):
        return {"show": False, "steps": [], "tour_done": bool(seen.get("tour"))}
    done = {
        "chart": bool(seen.get("chart")),
        "analysis": bool(db.q1("SELECT 1 x FROM analyses WHERE user_id=? AND source!='manual' LIMIT 1", (uid,))),
        "practice": bool(db.q1("SELECT 1 x FROM trades WHERE user_id=? AND source='practice' LIMIT 1", (uid,))),
        "alerts": bool(db.q1("SELECT 1 x FROM price_alerts WHERE user_id=? LIMIT 1", (uid,))
                       or db.q1("SELECT 1 x FROM push_subs WHERE user_id=? LIMIT 1", (uid,))),
    }
    steps = [{"id": k, "title": t, "text": x, "go": go, "done": done[k]} for k, t, x, go in STEPS]
    return {"show": not all(done.values()), "steps": steps, "done": sum(done.values()), "total": len(steps),
            "tour_done": bool(seen.get("tour"))}


def mark(uid: str, what: str) -> dict:
    seen = db.kv_get(f"onboard:{uid}") or {}
    if what in ("chart", "dismissed", "tour"):
        seen[what] = True
        db.kv_set(f"onboard:{uid}", seen)
    return status(uid)
