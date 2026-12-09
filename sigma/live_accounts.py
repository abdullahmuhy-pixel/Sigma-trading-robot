"""Verified live MT5 accounts (Platinum): a member connects an MT5 account with its INVESTOR (read-only)
password and PipsTribe shows the real, closed trades on their profile - like Myfxbook.

Rules that keep this safe and honest:
- read-only only: if the connection turns out to allow trading (master password), it is refused and removed;
  PipsTribe can never place a trade on a member's account. The password goes straight to MetaApi, never stored.
- returns are shown in % (time-weighted, deposits and withdrawals don't count as profit), never money amounts;
- the account type (real / demo) comes from the broker, and is always shown;
- the account is only switched on while syncing (once a day) to keep the MetaApi cost low."""
from __future__ import annotations

import json
import logging
import time
from collections import defaultdict

from . import db, metaapi, plans

log = logging.getLogger("sigma.live")

HISTORY_DAYS = 365          # how far back the record goes from the first sync
SYNC_EVERY = 24 * 3600   # each switch-on carries a MetaApi fee, so once a day keeps the cost per member low
MIN_RANKED = 10             # closed trades to appear on the live leaderboard


class LiveError(ValueError):
    pass


def row(uid: str) -> dict | None:
    r = db.q1("SELECT * FROM live_accounts WHERE user_id=?", (uid,))
    if r and r.get("stats"):
        try:
            r["stats"] = json.loads(r["stats"])
        except Exception:
            r["stats"] = None
    return r


def public(uid: str) -> dict | None:
    """What other people see on a profile: no login, no balance, no money amounts."""
    r = row(uid)
    if not r or r["status"] not in ("active", "syncing") or not r.get("stats"):
        return None
    s = r["stats"]
    return {"account_type": r.get("account_type"), "broker": r.get("broker"), "since": s.get("since"),
            "last_sync": r.get("last_sync"), "currency": r.get("currency"),
            **{k: s.get(k) for k in ("trades", "wins", "win_rate", "return_pct", "max_drawdown_pct", "profit_factor",
                                     "best_trade_pct", "worst_trade_pct", "monthly", "avg_hold_hours", "top_symbols")}}


def connect(user: dict, login: str, password: str, server: str) -> dict:
    if not metaapi.enabled():
        raise LiveError("Verified accounts aren't switched on yet.")
    staff = user.get("owner") or user.get("role") in ("admin", "moderator")
    if not staff and plans.effective(user) != "platinum":
        raise plans.PlanLimit("Verified live MT5 accounts are part of Platinum.", "platinum")
    login, server = str(login or "").strip(), str(server or "").strip()
    if not login.isdigit() or not server or not password:
        raise LiveError("Enter your MT5 login (numbers only), investor password and server name.")
    if row(user["id"]):
        raise LiveError("You already have a connected account - disconnect it first.")
    try:
        acc = metaapi.create_account(f"pipdesk-{user.get('username') or user['id'][:8]}", login, password, server,
                                     read_only=True)
    except metaapi.MetaApiError as e:
        raise LiveError(f"MetaApi couldn't add the account: {e}")
    now = time.time()
    db.insert("live_accounts", {"user_id": user["id"], "metaapi_id": acc["id"], "login": login[-4:], "server": server,
                                "status": "connecting", "created_at": now, "updated_at": now})
    from . import members
    members.spawn(sync_safe, user["id"])
    return status(user["id"])


def disconnect(uid: str) -> None:
    r = row(uid)
    if not r:
        return
    try:
        metaapi.delete_account(r["metaapi_id"])
    except Exception as e:
        log.warning("delete metaapi account %s: %s", r["metaapi_id"], e)
    db.execute("DELETE FROM live_trades WHERE user_id=?", (uid,))
    db.execute("DELETE FROM live_accounts WHERE user_id=?", (uid,))


def status(uid: str) -> dict | None:
    r = row(uid)
    if not r:
        return None
    return {k: r.get(k) for k in ("status", "error", "server", "broker", "account_type", "currency", "last_sync",
                                  "created_at", "stats")} | {"login_end": r.get("login")}


# ---------------------------------------------------------------- syncing

def trades_from_deals(deals: list[dict]) -> list[dict]:
    """Closed positions from MT5 deals: direction and open time/price from the entry deal, close time/price
    from the last exit deal, result = profit + swap + commission of all its deals."""
    by: dict[str, list] = defaultdict(list)
    for d in deals:
        if d.get("positionId") and d.get("type") in ("DEAL_TYPE_BUY", "DEAL_TYPE_SELL"):
            by[str(d["positionId"])].append(d)
    out = []
    for pid, ds in by.items():
        ds.sort(key=lambda d: _ts(d.get("time")))
        ins = [d for d in ds if d.get("entryType") == "DEAL_ENTRY_IN"]
        outs = [d for d in ds if d.get("entryType") in ("DEAL_ENTRY_OUT", "DEAL_ENTRY_OUT_BY", "DEAL_ENTRY_INOUT")]
        if not ins or not outs:
            continue                    # still open, or history cut in the middle
        first, last = ins[0], outs[-1]
        out.append({"position_id": pid, "symbol": first.get("symbol"),
                    "direction": 1 if first.get("type") == "DEAL_TYPE_BUY" else -1,
                    "volume": sum(float(d.get("volume") or 0) for d in ins),
                    "open_time": _ts(first.get("time")), "close_time": _ts(last.get("time")),
                    "open_price": float(first.get("price") or 0), "close_price": float(last.get("price") or 0),
                    "profit": round(sum(float(d.get("profit") or 0) + float(d.get("swap") or 0) +
                                        float(d.get("commission") or 0) for d in ds), 2)})
    return sorted(out, key=lambda t: t["close_time"])


def _ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    if not v:
        return 0.0
    import datetime as dt
    s = str(v).replace("Z", "+00:00")
    try:
        return dt.datetime.fromisoformat(s).timestamp()
    except ValueError:
        return dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()


def statistics(trades: list[dict], deals: list[dict], balance_now: float) -> dict:
    """Time-weighted returns: each trade's result divided by the balance just before it closed (balance is
    rebuilt backwards from today's balance through every deal, deposits and withdrawals included), then
    compounded - so adding money doesn't look like profit."""
    events = []
    for d in deals:
        trading = d.get("type") in ("DEAL_TYPE_BUY", "DEAL_TYPE_SELL")
        amt = float(d.get("profit") or 0) + (float(d.get("swap") or 0) + float(d.get("commission") or 0) if trading else 0)
        closes = str(d.get("positionId")) if trading and d.get("entryType") in (
            "DEAL_ENTRY_OUT", "DEAL_ENTRY_OUT_BY", "DEAL_ENTRY_INOUT") else None
        if amt or closes:
            events.append((_ts(d.get("time")), amt, closes))
    events.sort(key=lambda e: e[0])
    running = balance_now - sum(e[1] for e in events)       # the balance before the first deal in the window
    before_close: dict[str, float] = {}
    for _, amt, closes in events:
        if closes and closes not in before_close:
            before_close[closes] = running
        running += amt
    pct_list, equity, peak, max_dd = [], 1.0, 1.0, 0.0
    monthly: dict[str, float] = defaultdict(lambda: 1.0)
    for tr in trades:
        before = before_close.get(str(tr["position_id"]), 0)
        pct = tr["profit"] / before if before > 0 else 0.0
        tr["pct"] = round(pct * 100, 3)
        pct_list.append(pct)
        equity *= 1 + pct
        peak = max(peak, equity)
        max_dd = max(max_dd, 1 - equity / peak)
        m = time.strftime("%Y-%m", time.gmtime(tr["close_time"]))
        monthly[m] *= 1 + pct
    wins = [t for t in trades if t["profit"] > 0]
    gross_win = sum(t["profit"] for t in wins)
    gross_loss = -sum(t["profit"] for t in trades if t["profit"] < 0)
    syms: dict[str, int] = defaultdict(int)
    for t in trades:
        syms[t["symbol"]] += 1
    return {"trades": len(trades), "wins": len(wins),
            "win_rate": round(len(wins) / len(trades), 3) if trades else None,
            "return_pct": round((equity - 1) * 100, 2), "max_drawdown_pct": round(max_dd * 100, 2),
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
            "best_trade_pct": round(max(pct_list) * 100, 2) if pct_list else None,
            "worst_trade_pct": round(min(pct_list) * 100, 2) if pct_list else None,
            "avg_hold_hours": round(sum(t["close_time"] - t["open_time"] for t in trades) / len(trades) / 3600, 1) if trades else None,
            "monthly": {m: round((v - 1) * 100, 2) for m, v in sorted(monthly.items())},
            "top_symbols": [s for s, _ in sorted(syms.items(), key=lambda x: -x[1])[:3]],
            "since": min((t["open_time"] for t in trades), default=None)}


def sync(uid: str) -> dict:
    r = row(uid)
    if not r:
        raise LiveError("No connected account.")
    acc_id = r["metaapi_id"]
    db.execute("UPDATE live_accounts SET status='syncing', updated_at=? WHERE user_id=?", (time.time(), uid))
    try:
        meta = metaapi.wait_connected(acc_id)
        region = meta.get("region")
        info = metaapi.account_information(acc_id, region)
        if info.get("tradeAllowed") is True:      # a master password: PipsTribe must never hold trading access
            disconnect(uid)
            raise LiveError("That's the master (trading) password. Please reconnect with the INVESTOR "
                            "(read-only) password - PipsTribe never accepts trading access.")
        now = time.time()
        deals = metaapi.deals_between(acc_id, now - HISTORY_DAYS * 86400, now, region)
        trades = trades_from_deals(deals)
        stats = statistics(trades, deals, float(info.get("balance") or 0))
        db.execute("DELETE FROM live_trades WHERE user_id=?", (uid,))
        for t in trades[-1000:]:
            db.insert("live_trades", {"user_id": uid, **{k: t[k] for k in ("position_id", "symbol", "direction",
                                     "volume", "open_time", "close_time", "open_price", "close_price")},
                                      "pct": t.get("pct")})
        kind = str(info.get("type") or "")
        db.execute("UPDATE live_accounts SET status='active', error=NULL, broker=?, currency=?, account_type=?, "
                   "stats=?, last_sync=?, updated_at=? WHERE user_id=?",
                   (info.get("broker"), info.get("currency"),
                    "real" if "REAL" in kind else "demo" if "DEMO" in kind else "contest" if "CONTEST" in kind else "unknown",
                    json.dumps(stats), now, now, uid))
        return stats
    except LiveError:
        raise
    except Exception as e:
        db.execute("UPDATE live_accounts SET status='error', error=?, updated_at=? WHERE user_id=?",
                   (str(e)[:300], time.time(), uid))
        raise LiveError(str(e))
    finally:
        try:
            if row(uid):
                metaapi.undeploy(acc_id)       # only switched on while syncing - keeps the cost down
        except Exception:
            pass


def sync_safe(uid: str) -> None:
    try:
        sync(uid)
    except Exception as e:
        log.info("live sync %s: %s", uid, e)


def sync_due() -> None:
    """Called from the monitor loop: re-sync accounts older than a day, one at a time."""
    if not metaapi.enabled():
        return
    due = db.q("SELECT user_id FROM live_accounts WHERE status IN ('active','error') AND "
               "(last_sync IS NULL OR last_sync < ?) ORDER BY last_sync LIMIT 1", (time.time() - SYNC_EVERY,))
    for r in due:
        from . import members
        members.spawn(sync_safe, r["user_id"])


def leaderboard() -> list[dict]:
    """Real-money accounts only, ranked by time-weighted return, at least MIN_RANKED closed trades."""
    from . import ideas
    rows = [r for r in db.q("SELECT * FROM live_accounts WHERE status IN ('active','syncing') AND account_type='real'")]
    out = []
    for r in rows:
        try:
            s = json.loads(r["stats"] or "{}")
        except Exception:
            continue
        if (s.get("trades") or 0) >= MIN_RANKED:
            out.append({"user_id": r["user_id"], "broker": r.get("broker"), **{k: s.get(k) for k in
                        ("trades", "win_rate", "return_pct", "max_drawdown_pct", "profit_factor")}})
    out.sort(key=lambda x: x["return_pct"] or 0, reverse=True)
    people = ideas.profiles(x["user_id"] for x in out)
    for i, x in enumerate(out[:50], 1):
        p = people.get(x["user_id"]) or {}
        x.update(rank=i, username=p.get("username") or "trader", display_name=p.get("display_name"),
                 avatar_url=p.get("avatar_url"), country=p.get("country"), plan=p.get("plan"))
    return out[:50]
