"""Trade ideas: members publish a call (pair, direction, entry, stop, target), Sigma adds its own read,
and every idea is graded automatically against real prices - the same way Sigma grades its own paper trades.

Honesty rules (they make the track records worth something):
- an idea "at market" opens at the live price when it is posted, never at a price the author types;
- a pending idea (limit/stop) only counts once price actually reaches its entry; unfilled ideas are cancelled;
- once an idea is live it can't be withdrawn or edited - wins and losses both stay on the record;
- both SL and TP inside one candle count as a loss (conservative), and the spread is charged."""
from __future__ import annotations

import logging
import re
import time
from collections import defaultdict

from . import config, db
from .data import market
from .symbols import resolve, tf_seconds

log = logging.getLogger("sigma.ideas")

TIMEFRAMES = ("M15", "H1", "H4", "D1")
CLOSED = ("won", "lost", "expired", "closed")      # closed = closed by hand at the live price
GROUP_PER_DAY = 20
FILL_BARS = 24                 # a pending idea has this many bars of its timeframe to fill
MAX_PER_DAY = 10
MAX_BODY = 2000


class IdeaError(ValueError):
    pass


def markets() -> list[dict]:
    """What members can post ideas on: every JPY/USD/EUR/GBP pair Sigma knows, metals and major crypto."""
    from . import watchlist
    out, seen = [], set()
    for s in watchlist.currency_pairs() + ["XAUUSD", "XAGUSD", "BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]:
        try:
            i = resolve(s)
        except Exception:
            continue
        if i.name not in seen:
            seen.add(i.name)
            out.append({"name": i.name, "display": i.display, "class": i.asset_class})
    return out


def _f(x) -> float | None:
    if x in (None, ""):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise IdeaError("Prices must be numbers.")
    if v != v or v <= 0:
        raise IdeaError("Prices must be positive numbers.")
    return v


def validate(d: int, entry: float, sl: float, tp: float, price: float, cost: float, crypto: bool = False) -> float:
    """Checks one idea's levels; returns its reward-to-risk ratio."""
    if d > 0 and not (sl < entry < tp):
        raise IdeaError("For a BUY the stop loss must be below the entry and the take profit above it.")
    if d < 0 and not (tp < entry < sl):
        raise IdeaError("For a SELL the stop loss must be above the entry and the take profit below it.")
    far = 0.06 if crypto else 0.025
    if abs(entry - price) / price > far:
        raise IdeaError(f"The entry is too far from the current price ({price:.5g}). Keep it within {far:.1%}.")
    risk = abs(entry - sl)
    if risk < 2 * cost:
        raise IdeaError("The stop loss is too tight - it's inside the spread. Give the trade some room.")
    if risk / entry > (0.15 if crypto else 0.05):
        raise IdeaError("The stop loss is unrealistically far from the entry.")
    rr = abs(tp - entry) / risk
    if not 0.5 <= rr <= 10:
        raise IdeaError(f"Reward-to-risk is {rr:.2f}. Keep it between 0.5 and 10.")
    return round(rr, 2)


_IMG = re.compile(r"^[0-9a-fA-F-]{8,40}/[A-Za-z0-9_.-]{1,80}\.(png|jpe?g|webp)$")


def image_path(user_id: str, path) -> str | None:
    """A chart image the author uploaded to the 'idea-charts' bucket - only from their own folder."""
    path = str(path or "").strip()
    if not path:
        return None
    if not _IMG.match(path) or path.split("/", 1)[0] != str(user_id):
        raise IdeaError("That chart image couldn't be attached - try uploading it again.")
    return path


def create(user_id: str, data: dict) -> dict:
    from .engine import cost_in_price, is_closed_now
    if not user_id:
        raise IdeaError("Sign in with your PipsTribe account to post ideas.")
    try:
        inst = resolve(str(data.get("symbol") or ""))
    except Exception:
        inst = None
    if not inst or inst.name not in {m["name"] for m in markets()}:
        raise IdeaError("Ideas can be posted on forex pairs, gold, silver and major crypto.")
    tf = str(data.get("timeframe") or "H1").upper()
    if tf not in TIMEFRAMES:
        raise IdeaError("Timeframe must be M15, H1, H4 or D1.")
    side = str(data.get("direction") or "").upper()
    if side not in ("BUY", "SELL"):
        raise IdeaError("Choose BUY or SELL.")
    d = 1 if side == "BUY" else -1
    body = str(data.get("body") or "").strip()
    if len(body) > MAX_BODY:
        raise IdeaError(f"Keep the write-up under {MAX_BODY} characters.")
    image = image_path(user_id, data.get("image_path"))
    now = time.time()
    from . import members, plans
    room = (data.get("room_id") or "").strip() or None
    if room:                 # a group paper trade: only the group's admins post them
        from . import groups
        me = members.current() or {}
        staff = me.get("owner") or me.get("role") in ("admin", "moderator") or members.current() is None
        if not groups.get_room(room):
            raise IdeaError("Group not found.")
        if not staff and groups.role(room, user_id) not in ("owner", "admin"):
            raise IdeaError("Only the group's admins can post group trades.")
        n = db.q1("SELECT COUNT(*) n FROM ideas WHERE room_id=? AND created_at>?", (room, now - 86400))
        if n and n["n"] >= GROUP_PER_DAY:
            raise IdeaError(f"A group can post {GROUP_PER_DAY} trades a day.")
        live = db.q1("SELECT COUNT(*) n FROM ideas WHERE room_id=? AND symbol=? AND status IN ('pending','open')",
                     (room, inst.name))
        if live and live["n"] >= 3:
            raise IdeaError(f"The group already has 3 live trades on {inst.name}. Close one first.")
    else:
        plan = plans.current()
        cap = plans.PLANS[plan]["ideas"]
        n = db.q1("SELECT COUNT(*) n FROM ideas WHERE user_id=? AND room_id IS NULL AND created_at>?",
                  (user_id, now - 86400))
        if n and n["n"] >= cap:
            more = "" if plan == "platinum" else " Upgrade for more."
            raise IdeaError(f"{plans.PLANS[plan]['name']} includes {cap} ideas a day.{more}")
        live = db.q1("SELECT COUNT(*) n FROM ideas WHERE user_id=? AND room_id IS NULL AND symbol=? "
                     "AND status IN ('pending','open')", (user_id, inst.name))
        if live and live["n"] >= 3:
            raise IdeaError(f"You already have 3 live ideas on {inst.name}. Let one play out first.")
    if is_closed_now(inst.name):
        raise IdeaError(f"{inst.name} is closed right now - post when the market opens.")
    try:
        price = market.last_price(inst.name, max_age=5)
    except Exception:
        raise IdeaError("Couldn't get a live price for this market. Try again in a moment.")
    sl, tp, want = _f(data.get("sl")), _f(data.get("tp")), _f(data.get("entry"))
    if sl is None or tp is None:
        raise IdeaError("Set a stop loss and a take profit.")
    if want is None or abs(want - price) / price < 0.0002:
        entry, order, status, fill_by = price, "MARKET", "open", None
    else:
        entry, status, fill_by = want, "pending", now + FILL_BARS * tf_seconds(tf)
        order = ("LIMIT" if (entry - price) * d < 0 else "STOP")
    rr = validate(d, entry, sl, tp, price, cost_in_price(inst, price), inst.asset_class == "crypto")
    hold = config.MAX_HOLD_BARS * tf_seconds(tf)
    row = {"user_id": user_id, "created_at": now, "symbol": inst.name, "timeframe": tf, "direction": d,
           "order_type": order, "entry": entry, "sl": sl, "tp": tp, "ref_price": price, "rr": rr,
           "body": body or None, "image_path": image, "status": status, "fill_by": fill_by,
           "opened_at": now if status == "open" else None, "expires_at": (fill_by or now) + hold, "room_id": room}
    row["id"] = db.insert("ideas", row)
    members.spawn(sigma_read, row["id"])
    if room:
        members.spawn(announce, row, "new")
    from . import follows
    members.spawn(follows.notify_followers, row)
    return row


def _can_manage(user: dict | None, t: dict) -> bool:
    """The author, the group's owner/admins, and Sigma staff can open/close a group trade by hand."""
    if user is None or user.get("owner") or user.get("role") in ("admin", "moderator"):
        return True
    if t["user_id"] == user.get("id"):
        return True
    if t.get("room_id"):
        from . import groups
        return groups.role(t["room_id"], user.get("id")) in ("owner", "admin")
    return False


def close_now(user: dict | None, idea_id: int) -> dict:
    """Close an open group trade at the live price. The result (in R, spread charged) stays on the record."""
    from .engine import cost_in_price
    t = db.q1("SELECT * FROM ideas WHERE id=?", (idea_id,))
    if not t or not t.get("room_id"):
        raise IdeaError("Only group trades can be closed by hand - personal ideas run to their stop or target.")
    if not _can_manage(user, t):
        raise IdeaError("Only the group's admins can close its trades.")
    if t["status"] != "open":
        raise IdeaError("This trade isn't open.")
    try:
        px = market.last_price(t["symbol"], max_age=5)
    except Exception:
        raise IdeaError("Couldn't get a live price. Try again in a moment.")
    risk = abs(t["entry"] - t["sl"])
    cost_r = cost_in_price(resolve(t["symbol"]), t["entry"]) / max(risk, 1e-12)
    r = round(t["direction"] * (px - t["entry"]) / risk - cost_r, 2)
    upd = {"status": "closed", "exit_price": px, "r_multiple": r, "closed_at": time.time(),
           "closed_by": (user or {}).get("id") or "owner"}
    db.update("ideas", idea_id, upd)
    from . import members
    members.spawn(announce, {**t, **upd}, "closed")
    return {**t, **upd}


def open_now(user: dict | None, idea_id: int) -> dict:
    """Turn a pending group trade into a market trade at the live price (stop and target unchanged)."""
    from .engine import cost_in_price
    t = db.q1("SELECT * FROM ideas WHERE id=?", (idea_id,))
    if not t or not t.get("room_id"):
        raise IdeaError("Only group trades can be opened by hand.")
    if not _can_manage(user, t):
        raise IdeaError("Only the group's admins can open its trades.")
    if t["status"] != "pending":
        raise IdeaError("This trade isn't waiting for its entry.")
    inst = resolve(t["symbol"])
    try:
        px = market.last_price(t["symbol"], max_age=5)
    except Exception:
        raise IdeaError("Couldn't get a live price. Try again in a moment.")
    d = t["direction"]
    if not ((t["sl"] < px < t["tp"]) if d > 0 else (t["tp"] < px < t["sl"])):
        raise IdeaError(f"Price ({px:.5g}) is already beyond the stop or the target - cancel this trade instead.")
    if abs(px - t["sl"]) < 2 * cost_in_price(inst, px):
        raise IdeaError("Price is right on the stop loss - opening now would be stopped out by the spread.")
    rr = round(abs(t["tp"] - px) / abs(px - t["sl"]), 2)
    now = time.time()
    upd = {"status": "open", "order_type": "MARKET", "entry": px, "rr": rr, "opened_at": now,
           "expires_at": now + config.MAX_HOLD_BARS * tf_seconds(t["timeframe"])}
    db.update("ideas", idea_id, upd)
    from . import members
    members.spawn(announce, {**t, **upd}, "opened")
    return {**t, **upd}


def announce(t: dict, kind: str) -> None:
    """Post group trade events in the group's chat (as the admin who posted the trade) and ping members' phones."""
    if db.backend() != "postgres" or not t.get("room_id"):
        return
    side = "BUY" if t["direction"] > 0 else "SELL"
    f = lambda x: f"{x:.5g}"
    if kind == "new":
        head = f"📈 New group trade: {side}{'' if t['order_type'] == 'MARKET' else ' ' + t['order_type']} {t['symbol']} ({t['timeframe']})"
        body = (f"{head}\nEntry {f(t['entry'])} · SL {f(t['sl'])} · TP {f(t['tp'])} · R:R 1:{t['rr']:.1f}"
                + (f"\n{t['body'][:600]}" if t.get("body") else ""))
    elif kind == "opened":
        body = f"▶️ {side} {t['symbol']} opened now at {f(t['entry'])} (SL {f(t['sl'])} · TP {f(t['tp'])})"
    else:
        r = t.get("r_multiple") or 0
        icon = "✅" if r > 0 else "❌" if r < 0 else "➖"
        how = {"closed": "closed by hand", "won": "hit take profit", "lost": "hit stop loss",
               "expired": "expired", "cancelled": "entry never reached - cancelled"}.get(t["status"], t["status"])
        body = f"{icon} {side} {t['symbol']} {how}" + (f": {r:+.2f}R" if t["status"] != "cancelled" else "")
    body += "\nPaper trade for education - not financial advice."
    try:
        ch = db.q1("SELECT id FROM public.rooms WHERE parent_id=? AND channel_type='setups'", (t["room_id"],))
        db.execute("INSERT INTO public.messages (room_id, user_id, body) VALUES (?, ?::uuid, ?)",
                   ((ch or {}).get("id") or t["room_id"], t["user_id"], body[:1990]))
    except Exception as e:
        log.debug("group announce: %s", e)
    try:
        from . import members, push
        subs = db.q("SELECT DISTINCT p.user_id FROM push_subs p JOIN public.group_members g "
                    "ON g.user_id::text = p.user_id WHERE g.room_id=?", (t["room_id"],))
        title = db.q1("SELECT name FROM public.rooms WHERE id=?", (t["room_id"],))
        for s in subs:
            with members.run_as({"id": s["user_id"], "owner": False}):
                push.notify(f"👥 {(title or {}).get('name', 'Group')}", body.split("\n")[0][:180],
                            url="/app/#community", tag=f"g-{t['room_id']}-{t['id']}", kind="groups")
    except Exception as e:
        log.debug("group push: %s", e)


def sigma_read(idea_id: int) -> None:
    """Sigma's own independent read of the same market and timeframe, stored next to the idea."""
    t = db.q1("SELECT * FROM ideas WHERE id=?", (idea_id,))
    if not t:
        return
    try:
        from . import engine
        res = engine.analyze(t["symbol"], t["timeframe"], source="idea", journal=False, open_trade=False)
    except Exception as e:
        log.warning("sigma read for idea %s: %s", idea_id, e)
        return
    d, sd, sig = t["direction"], res.get("direction") or 0, bool(res.get("is_signal"))
    p = res.get("p_long") if d > 0 else res.get("p_short")      # Sigma's odds for THIS idea's side
    side = "BUY" if d > 0 else "SELL"
    if sig and sd == d:
        note = f"Sigma agrees - it has a {side} signal here."
    elif sig:
        note = f"Sigma disagrees - it has a {'BUY' if sd > 0 else 'SELL'} signal here."
    else:
        note = "Sigma has no strong signal here right now."
    if p:
        note += f" It rates this {side} at {p:.0%}."
    notes = [str(n) for n in (res.get("notes") or [])][:2]
    if notes:
        note += " " + "; ".join(notes)
    db.update("ideas", idea_id, {"sigma_dir": sd if sig else 0, "sigma_prob": p, "sigma_note": note[:400]})


def withdraw(user_id: str, idea_id: int) -> None:
    t = db.q1("SELECT user_id, status, room_id FROM ideas WHERE id=?", (idea_id,))
    from . import members
    if not t or not (t["user_id"] == user_id or (t.get("room_id") and _can_manage(members.current() or {"id": user_id}, t))):
        raise IdeaError("Not your idea.")
    if t["status"] != "pending":
        raise IdeaError("Only ideas that haven't been triggered yet can be withdrawn - live ideas stay on the record.")
    db.update("ideas", idea_id, {"status": "withdrawn", "closed_at": time.time()})


def like(user_id: str, idea_id: int) -> dict:
    if not db.q1("SELECT id FROM ideas WHERE id=? AND hidden=0", (idea_id,)):
        raise IdeaError("Idea not found.")
    if True:
        if db.q1("SELECT 1 x FROM idea_likes WHERE idea_id=? AND user_id=?", (idea_id, user_id)):
            db.execute("DELETE FROM idea_likes WHERE idea_id=? AND user_id=?", (idea_id, user_id))
            on = False
        else:
            db.execute("INSERT OR IGNORE INTO idea_likes (idea_id, user_id, created_at) VALUES (?,?,?)",
                       (idea_id, user_id, time.time()))
            on = True
        n = db.q1("SELECT COUNT(*) n FROM idea_likes WHERE idea_id=?", (idea_id,))["n"]
        db.update("ideas", idea_id, {"likes": n})
    return {"liked": on, "likes": n}


# ---------------------------------------------------------------- grading

def grade_once() -> list[dict]:
    """Fill pending ideas, then resolve live ones that hit SL/TP or ran out of time."""
    from . import paper
    from .engine import cost_in_price
    now = time.time()
    for t in db.q("SELECT * FROM ideas WHERE status='pending'"):
        try:
            bars = market.candles(t["symbol"], "M1", min(int((now - t["created_at"]) / 60) + 3, 5000))
        except Exception as e:
            log.debug("idea %s pending: %s", t["id"], e)
            if now >= t["fill_by"]:
                db.update("ideas", t["id"], {"status": "cancelled", "closed_at": now})
            continue
        ts = bars.index.map(lambda x: x.timestamp())
        bars = bars[(ts + 60 > t["created_at"]) & (ts < t["fill_by"])]
        hit = paper.fill_index(t["direction"], t["order_type"], t["entry"], bars)
        if hit:
            i, px = hit
            ft = bars.index[i].timestamp()
            # a gap can fill at a better price; the stop and target stay exactly where the author put them
            upd = {"status": "open", "opened_at": ft, "entry": px,
                   "expires_at": ft + config.MAX_HOLD_BARS * tf_seconds(t["timeframe"])}
            db.update("ideas", t["id"], upd)
            if t.get("room_id"):
                announce({**t, **upd}, "opened")
        elif now >= t["fill_by"]:
            db.update("ideas", t["id"], {"status": "cancelled", "closed_at": now})
            if t.get("room_id"):
                announce({**t, "status": "cancelled"}, "closed")
    closed = []
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for t in db.q("SELECT * FROM ideas WHERE status='open'"):
        groups[(t["symbol"], paper._resolution_tf(t["timeframe"], now - t["opened_at"]))].append(t)
    for (sym, rtf), items in groups.items():
        need = int((now - min(t["opened_at"] for t in items)) / tf_seconds(rtf)) + 3
        try:
            bars = market.candles(sym, rtf, min(max(need, 5), 5000))
        except Exception as e:
            log.debug("ideas %s: %s", sym, e)
            continue
        inst = resolve(sym)
        for t in items:
            sub = bars[bars.index.map(lambda x: x.timestamp() + tf_seconds(rtf)) > t["opened_at"]]
            cost_r = cost_in_price(inst, t["entry"]) / max(abs(t["entry"] - t["sl"]), 1e-12)
            out = paper.simulate(t["direction"], t["entry"], t["sl"], t["tp"], sub, t["expires_at"], cost_r,
                                 breakeven_r=0)
            if out is None and now >= t["expires_at"] and len(sub):
                px = float(sub["close"].iloc[-1])
                out = {"status": "expired", "exit_price": px, "closed_at": now,
                       "r_multiple": t["direction"] * (px - t["entry"]) / abs(t["entry"] - t["sl"]) - cost_r}
            if out:
                upd = {k: out[k] for k in ("status", "exit_price", "closed_at")}
                upd["r_multiple"] = round(out["r_multiple"], 2)
                db.update("ideas", t["id"], upd)
                closed.append({**t, **upd})
                if t.get("room_id"):
                    announce({**t, **upd}, "closed")
    return closed


# ---------------------------------------------------------------- reading

def profiles(ids) -> dict:
    ids = [i for i in set(ids) if i]
    if not ids or db.backend() != "postgres":
        return {}
    try:
        rows = db.q("SELECT id::text id, username, display_name, avatar_url, role, is_verified, country, "
                    "CASE WHEN plan_until IS NULL OR plan_until > now() THEN plan ELSE 'free' END plan "
                    "FROM public.profiles WHERE id::text IN (" + ",".join("?" * len(ids)) + ")", tuple(ids))
        return {r["id"]: r for r in rows}
    except Exception as e:
        log.debug("profiles: %s", e)
        return {}


def user_by_name(username: str) -> dict | None:
    if db.backend() != "postgres":
        return None
    try:
        return db.q1("SELECT id::text id, username, display_name, avatar_url, role, is_verified, country, bio, "
                     "experience, markets, created_at::text joined, created_at, "
                     "CASE WHEN plan_until IS NULL OR plan_until > now() THEN plan ELSE 'free' END plan "
                     "FROM public.profiles WHERE lower(username)=lower(?)", (username,))
    except Exception:
        return None


def _who(uid: str, people: dict) -> dict:
    p = people.get(uid) or {}
    return {"id": uid, "username": p.get("username") or "trader", "display_name": p.get("display_name"),
            "avatar_url": p.get("avatar_url"), "role": p.get("role") or "member", "is_verified": bool(p.get("is_verified")),
            "country": p.get("country"), "plan": p.get("plan") or "free"}


def _public(t: dict, people: dict, liked: set, reposted: set = frozenset()) -> dict:
    p = people.get(t["user_id"]) or {}
    return {**{k: t[k] for k in ("id", "created_at", "symbol", "timeframe", "order_type", "entry", "sl", "tp",
                                  "rr", "body", "status", "opened_at", "closed_at", "exit_price", "r_multiple",
                                  "sigma_dir", "sigma_prob", "sigma_note", "likes", "ref_price")},
            "room_id": t.get("room_id"), "image_path": t.get("image_path"),
            "comments": t.get("comments") or 0, "reposts": t.get("reposts") or 0, "reposted": t["id"] in reposted,
            "direction": "BUY" if t["direction"] > 0 else "SELL", "liked": t["id"] in liked,
            "author": {"id": t["user_id"], "username": p.get("username") or "trader",
                       "display_name": p.get("display_name"), "avatar_url": p.get("avatar_url"),
                       "role": p.get("role") or "member", "is_verified": bool(p.get("is_verified")),
                       "country": p.get("country"), "plan": p.get("plan") or "free"}}


def _public_rooms() -> list[str]:
    from . import groups
    try:
        return [r["id"] for r in db.q(f"SELECT id FROM {groups.T('rooms')} WHERE kind='group' AND visibility='public'")]
    except Exception:
        return []


def feed(viewer: str | None, *, user_id: str | None = None, symbol: str | None = None, status: str | None = None,
         before: int | None = None, limit: int = 30, room: str | None = None, following: bool = False) -> list[dict]:
    where, args = ["hidden=0", "status<>'withdrawn'"], []
    fids: list[str] = []
    if following:             # ideas from the traders the viewer follows (+ their public-group trades)
        from . import follows
        fids = follows.ids_following(viewer) if viewer else []
        if not fids:
            return []
        pub = _public_rooms()
        where.append("(room_id IS NULL" + (f" OR room_id IN ({','.join('?' * len(pub))}))" if pub else ")"))
        args.extend(pub)
        where.append(f"user_id IN ({','.join('?' * len(fids))})"); args.extend(fids)
    elif room:                  # one group's trades (the caller checked the viewer may see the group)
        where.append("room_id=?"); args.append(room)
    elif user_id:             # a trader's profile: their ideas + their trades in PUBLIC groups
        pub = _public_rooms()
        where.append("(room_id IS NULL" + (f" OR room_id IN ({','.join('?' * len(pub))}))" if pub else ")"))
        args.extend(pub)
    else:                     # the community feed: personal ideas only
        where.append("room_id IS NULL")
    if user_id:
        where.append("user_id=?"); args.append(user_id)
    if symbol:
        where.append("symbol=?"); args.append(resolve(symbol).name)
    if status == "live":
        where.append("status IN ('pending','open')")
    elif status == "closed":
        where.append("status IN ('won','lost','expired','closed')")
    if before:
        where.append("id<?"); args.append(before)
    rows = db.q(f"SELECT * FROM ideas WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
                (*args, max(1, min(limit, 100))))
    limit = max(1, min(limit, 100))
    # reposts: woven into the community feed (everyone's) and a profile (that member's own reposts)
    reps, extra = [], {}
    if not room and not symbol and not status:
        from . import social
        newest = None
        if before:
            b = db.q1("SELECT created_at FROM ideas WHERE id=?", (before,))
            newest = b["created_at"] if b else None
        oldest = rows[-1]["created_at"] if len(rows) == limit else 0
        reps = social.reposts_between(newest, oldest, user_id=fids if following else user_id)
        need = {r["idea_id"] for r in reps} - {r["id"] for r in rows}
        if need:
            pub = set(_public_rooms())
            for t in db.q("SELECT * FROM ideas WHERE id IN (" + ",".join("?" * len(need)) + ")", tuple(need)):
                if not t.get("room_id") or t["room_id"] in pub:
                    extra[t["id"]] = t
        byid = {r["id"]: r for r in rows}
        reps = [r for r in reps if r["idea_id"] in extra or r["idea_id"] in byid]
    allrows = list(rows) + list(extra.values())
    ids = [r["id"] for r in allrows]
    liked, reposted = set(), set()
    if viewer and ids:
        qs = ",".join("?" * len(ids))
        liked = {r["idea_id"] for r in db.q(f"SELECT idea_id FROM idea_likes WHERE user_id=? AND idea_id IN ({qs})", (viewer, *ids))}
        reposted = {r["idea_id"] for r in db.q(f"SELECT idea_id FROM idea_reposts WHERE user_id=? AND idea_id IN ({qs})", (viewer, *ids))}
    people = profiles([r["user_id"] for r in allrows] + [r["user_id"] for r in reps])
    out = [{**_public(r, people, liked, reposted), "cursor": r["id"], "_t": r["created_at"]} for r in rows]
    src = {r["id"]: r for r in allrows}
    for r in reps:
        out.append({**_public(src[r["idea_id"]], people, liked, reposted), "_t": r["created_at"],
                    "repost": {"by": _who(r["user_id"], people), "note": r.get("note"), "at": r["created_at"]}})
    out.sort(key=lambda x: -x["_t"])
    pub = set(_public_rooms()) if any(x.get("room_id") for x in out) else set()
    for x in out:
        x.pop("_t", None)
        x["room_public"] = (x["room_id"] in pub) if x.get("room_id") else None
    return out


def one(viewer: dict | None, idea_id: int) -> dict:
    """A single idea, for a share link (#idea/123)."""
    from . import social
    t = db.q1("SELECT * FROM ideas WHERE id=? AND hidden=0 AND status<>'withdrawn'", (idea_id,))
    if not t or not social.can_see(t, viewer):
        raise IdeaError("This idea isn't available.")
    uid = (viewer or {}).get("id")
    liked = {idea_id} if uid and db.q1("SELECT 1 x FROM idea_likes WHERE idea_id=? AND user_id=?", (idea_id, uid)) else set()
    rep = {idea_id} if uid and db.q1("SELECT 1 x FROM idea_reposts WHERE idea_id=? AND user_id=?", (idea_id, uid)) else set()
    out = _public(t, profiles([t["user_id"]]), liked, rep)
    out["room_public"] = (t["room_id"] in set(_public_rooms())) if t.get("room_id") else None
    return out


def stats(rows: list[dict]) -> dict:
    done = [r for r in rows if r["status"] in CLOSED]
    wins = [r for r in done if (r.get("r_multiple") or 0) > 0]
    total = sum(r.get("r_multiple") or 0 for r in done)
    with_sigma = [r for r in done if r.get("sigma_dir") == r["direction"]]
    return {"ideas": len(rows), "closed": len(done), "live": sum(r["status"] in ("pending", "open") for r in rows),
            "wins": len(wins), "win_rate": round(len(wins) / len(done), 3) if done else None,
            "total_r": round(total, 2), "avg_r": round(total / len(done), 2) if done else None,
            "best_r": round(max((r.get("r_multiple") or 0) for r in done), 2) if done else None,
            "sigma_agreed": len(with_sigma)}


def trader(username: str, viewer: str | None) -> dict | None:
    p = user_by_name(username)
    if not p:
        return None
    return profile_page(p, viewer)


def profile_page(p: dict, viewer: str | None) -> dict:
    """Everything the profile's tabs show: overview stats + curve, ideas, groups, badges."""
    from . import badges, groups
    uid = p["id"]
    rows = db.q("SELECT * FROM ideas WHERE user_id=? AND hidden=0 AND status<>'withdrawn'", (uid,))
    month = [r for r in rows if r["created_at"] > time.time() - 30 * 86400]
    graded = [r for r in rows if r["status"] in CLOSED]
    best, current = badges.streaks(graded)
    # groups: the public ones they run or belong to (private groups stay private)
    my = groups._mine(viewer)
    try:
        g_rows = db.q(f"SELECT r.*, m.role member_role FROM {groups.T('group_members')} m JOIN {groups.T('rooms')} r "
                      f"ON r.id = m.room_id WHERE m.user_id={groups.U()} AND r.kind='group' "
                      f"AND (r.visibility='public' OR r.id IN ({','.join('?' * len(my)) or 'NULL'}))", (uid, *my))
    except Exception:
        g_rows = []
    gl = [{**groups._card(g, viewer, my), "their_role": g["member_role"]} for g in g_rows]
    owned = [g for g in gl if g["their_role"] == "owner"]
    top10 = {b["user_id"] for b in leaderboard(30)[:10]}
    clean = {k: (str(v) if k == "created_at" and v is not None else v) for k, v in p.items()}
    from . import live_accounts
    live = live_accounts.public(uid)
    from . import practice
    prac = practice.public(uid)
    from . import follows
    return {"profile": clean, "follow": follows.summary(viewer, uid), "all_time": stats(rows), "last_30d": stats(month), "live": live, "practice": prac,
            "streak": {"best": best, "current": current},
            "curve": badges.curve(uid), "badges": badges.for_user(uid, p, owned, top10, live),
            "groups": gl, "ideas": feed(viewer, user_id=uid, limit=30)}


def leaderboard(days: int = 30, min_closed: int = 3) -> list[dict]:
    since = time.time() - days * 86400
    rows = db.q("SELECT * FROM ideas WHERE hidden=0 AND created_at>? AND status IN ('won','lost','expired','closed')", (since,))
    by: dict[str, list] = defaultdict(list)
    for r in rows:
        if r["user_id"] != "deleted":          # anonymised trades of deleted accounts aren't ranked
            by[r["user_id"]].append(r)
    board = [{"user_id": u, **stats(rs)} for u, rs in by.items() if len(rs) >= min_closed]
    board.sort(key=lambda s: (s["total_r"], s["win_rate"] or 0), reverse=True)
    board = board[:50]
    people = profiles(b["user_id"] for b in board)
    for i, b in enumerate(board, 1):
        p = people.get(b["user_id"]) or {}
        b.update(rank=i, plan=p.get("plan") or "free", username=p.get("username") or "trader", display_name=p.get("display_name"),
                 avatar_url=p.get("avatar_url"), country=p.get("country"), is_verified=bool(p.get("is_verified")))
    return board
