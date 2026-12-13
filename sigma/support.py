"""Help & support chat (app: Me > Help & support; website: /contact).

- A bot (labelled as a bot) answers first, only from the knowledge below plus the member's own plan.
- When it can't answer - or the question needs a person (billing problems, refunds, account changes, bugs,
  complaints, reports) - it says it's connecting them with the PipsTribe team, the thread moves to
  'human', and admins get a notification. From then on the bot stays quiet in that thread.
- Admins answer from the Support inbox (Admin). Members get a notification when the team replies.
- Website visitors give a name and email first; their chat is tied to a random token kept in their browser.

Limits keep it from being abused: message length, messages per minute/day, new guest chats per address,
and a daily cap on bot answers (past it, chats go straight to the team)."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import time

from . import config, db

log = logging.getLogger("sigma.support")

MAX_LEN = 1000
PER_MINUTE = 6
PER_DAY = 60
GUEST_CHATS_PER_IP = 5            # new website chats per address per day
BOT_DAILY_CAP = 1500              # bot answers per day across everyone (cost guard)
HISTORY = 12                      # messages the bot sees
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")

HANDOFF_TEXT = ("I can't answer that one myself, so I'm connecting you with a member of the PipsTribe team. "
                "They'll reply right here in this chat{where}. You can keep chatting - everything you add goes straight to them.")
WELCOME = ("Hi! I'm the PipsTribe assistant - a bot. Ask me anything about the app, plans, Sigma, practice trading or the "
           "community. If I can't help, I'll connect you with a person from the team.")


class SupportError(ValueError):
    pass


KNOWLEDGE = """
PipsTribe: a trading community app (forex, gold, silver, crypto) with an AI analyst called Sigma. Education and analysis software,
not financial advice, not a broker. Operated by Webpluse Insights (registered in South Africa and Nigeria). Email: info.pipdesk@gmail.com.
Web: https://pipdesk.onrender.com - the app is at /app/ and installs from the website (Android, iPhone/iPad via Share > Add to Home Screen,
Windows, Mac, Chromebook). No app-store download needed.

Plans (subscription to the software; pay monthly or yearly - yearly gets 2 months free; cancel any time in the app and keep the plan
until the end of the paid period; payments by Paystack - card or bank; refunds: see /refunds):
{plans}

App layout (bottom bar): Home, Chart, Community, Sigma, Practice, Me.
- Home: welcome, chart, shortcuts (Ask Sigma, Post idea, Chat, Practice), Markets now, economic calendar card (tap for the full calendar),
  demo account, Sigma's latest setups, trending ideas, Weekend Review card.
- Chart: live candles, Heikin Ashi or line; timeframes 1m 5m 15m 30m 1h 4h 1D 1W; 13 indicators (EMA, SMA, Bollinger Bands, Donchian,
  Supertrend, VWAP, Ichimoku, pivot points, RSI, MACD, Stochastic, ATR, ADX); drawing tools: horizontal line, trend line, ray,
  Fibonacci, long/short position, rectangle zone, text note, measure, price alert. Tap Analyse for Sigma's analysis - it is drawn on the
  chart as a long/short position box; tap the box to "Practise this trade". Share an analysis to the community with the share button.
- Community tabs: Rooms (lounges, session rooms, channels, voice notes, pictures), Chats (private messages - each starts as a request the
  other person accepts), Ideas (trade ideas with chart pictures; like, comment, repost, share; For you and Following feeds),
  Groups (public/private, ranked by win rate), Leaders (leaderboards), and Search (find traders and groups).
- Follow traders like Instagram; profiles show ideas, followers, following, record, badges. Gold members get a gold seal and Platinum a
  blue Platinum seal next to their name.
- Sigma: Ask (chat with Sigma), Setups (market scan, signals, sessions, calendar tab), Weekend (Weekend Review - open Saturday and Sunday
  only: last week's markets, Sigma's week, your week reviewed for Gold/Platinum with two rules, next week's plan with levels and alerts).
- Practice: paper trading at live prices - market, limit and stop orders, stop loss and take profit, up to 20 trades open or waiting;
  orders not filled after 7 days are cancelled; trades open after 30 days close at market; trade notes; results breakdown
  (full breakdown and PDF reports on Gold/Platinum). Resetting the demo balance doesn't change the record.
- Me: public profile, Edit profile (name, photo, country, markets), Plan & usage (upgrade, cancel), Messages, Notifications (turn each
  kind on or off), Verified MT5 account (Platinum), Appearance (light/dark), Take the tour, Install the app, Invite friends,
  Help & support, Sign out, Delete my account.

Grading: ideas "at market" open at the live price; limit/stop ideas only once price reaches the entry; they close at stop or target
(both inside one candle counts as a loss); the spread is charged; live ideas can't be edited or deleted. Sigma's scorecard (website
/scorecard) counts every signal it posts for everyone, wins and losses, nothing hand-picked.
Plan watch (Gold/Platinum): Sigma keeps checking paper trades and notifies you when it would consider cancelling or closing - it never
closes anything for you.
Referrals: Me > Invite friends. Each friend who joins with your link, runs a Sigma analysis and places a paper trade gives you 7 days
of Gold, up to 12 friends a year.
Notifications: allow them when asked; on iPhone/iPad add PipsTribe to the Home Screen first. Turn kinds on/off in Me > Notifications.
Safety: never send money, pay for "account management" or share broker/MT5 passwords. Staff will never ask for money. Selling signals
or managing others' money is not allowed. Report users with the report button; block anyone from their profile or chat.
Delete account: Me > Delete my account (also explained at /delete-account).
Password reset: on the sign-in page tap "Forgot password".
"""


_kcache: dict = {"t": 0, "v": ""}


def _knowledge() -> str:
    """The knowledge plus live plan prices and features (rebuilt at most once an hour)."""
    if _kcache["v"] and time.time() - _kcache["t"] < 3600:
        return _kcache["v"]
    _kcache["v"], _kcache["t"] = _build_knowledge(), time.time()
    return _kcache["v"]


def _build_knowledge() -> str:
    try:
        from . import plans, pricing
        t = pricing.table("USD")
        cards, feats = plans.catalogue()
        lines = []
        for p in plans.ORDER:
            pr = t["plans"][p]
            price = "free forever" if p == "free" else f"{pr.get('monthly_text', '')}/month or {pr.get('yearly_text', '')}/year (USD; local currencies shown in the app)"
            lines.append(f"- {plans.PLANS[p]['name']}: {price}. Includes: " + "; ".join(cards[p]))
        lines.append("Comparison: " + " | ".join(f"{f['label']}: " + "/".join(str(v) for v in f["values"]) for f in feats[:40]))
        return KNOWLEDGE.replace("{plans}", "\n".join(lines))
    except Exception as e:
        log.debug("plans for knowledge: %s", e)
        return KNOWLEDGE.replace("{plans}", "Free, Gold and Platinum - see https://pipdesk.onrender.com/plans for prices.")


# ------------------------------------------------------------------ threads
def _hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def _thread_for(user: dict | None, token: str | None, create: bool = False, guest: dict | None = None, ip: str = "") -> dict | None:
    """The member's open chat (app), or the guest's chat for this browser token (website)."""
    now = time.time()
    if user and user.get("id"):
        t = db.q1("SELECT * FROM support_threads WHERE user_id=? ORDER BY id DESC LIMIT 1", (user["id"],))
        if t and t["status"] != "solved":
            return t
        if not create:
            return t
        tid = db.insert("support_threads", {"user_id": user["id"], "source": "app", "status": "bot", "created_at": now, "updated_at": now, "ip": ip[:64]})
    else:
        if token:
            t = db.q1("SELECT * FROM support_threads WHERE token_hash=? AND user_id IS NULL", (_hash(token),))
            if t:
                return t
        if not create:
            return None
        name = (guest or {}).get("name", "").strip()[:60]
        email = (guest or {}).get("email", "").strip()[:200]
        if not name or not EMAIL.match(email):
            raise SupportError("Please give your name and a valid email address so we can reply.")
        if db.q1("SELECT COUNT(*) n FROM support_threads WHERE ip=? AND user_id IS NULL AND created_at>?", (ip[:64], now - 86400))["n"] >= GUEST_CHATS_PER_IP:
            raise SupportError("Too many new chats from this connection today - please email info.pipdesk@gmail.com.")
        token = secrets.token_urlsafe(32)
        tid = db.insert("support_threads", {"token_hash": _hash(token), "name": name, "email": email, "source": "web", "status": "bot",
                                            "created_at": now, "updated_at": now, "ip": ip[:64]})
        _add(tid, "bot", WELCOME)
        t = db.q1("SELECT * FROM support_threads WHERE id=?", (tid,))
        t["_new_token"] = token
        t["_created"] = True
        return t
    _add(tid, "bot", WELCOME)
    t = db.q1("SELECT * FROM support_threads WHERE id=?", (tid,))
    t["_created"] = True
    return t


def _add(tid: int, sender: str, body: str, staff_id: str | None = None) -> int:
    now = time.time()
    mid = db.insert("support_messages", {"thread_id": tid, "sender": sender, "staff_id": staff_id, "body": body[:4000], "created_at": now})
    db.execute("UPDATE support_threads SET updated_at=? WHERE id=?", (now, tid))
    return mid


def _messages(tid: int, after: int = 0) -> list[dict]:
    return [{"id": m["id"], "from": m["sender"], "body": m["body"], "at": m["created_at"]}
            for m in db.q("SELECT id, sender, body, created_at FROM support_messages WHERE thread_id=? AND id>? ORDER BY id", (tid, after))]


def _public(t: dict | None, after: int = 0) -> dict:
    if not t:
        return {"thread": None, "messages": []}
    return {"thread": {"id": t["id"], "status": t["status"], "name": t.get("name"), "email": t.get("email")},
            "messages": _messages(t["id"], after), **({"token": t["_new_token"]} if t.get("_new_token") else {})}


def view(user: dict | None, token: str | None = None, after: int = 0) -> dict:
    t = _thread_for(user, token)
    if t:
        db.execute("UPDATE support_threads SET user_seen_at=? WHERE id=?", (time.time(), t["id"]))
    return _public(t, after)


def _check_rate(tid: int) -> None:
    now = time.time()
    n1 = db.q1("SELECT COUNT(*) n FROM support_messages WHERE thread_id=? AND sender='user' AND created_at>?", (tid, now - 60))["n"]
    nd = db.q1("SELECT COUNT(*) n FROM support_messages WHERE thread_id=? AND sender='user' AND created_at>?", (tid, now - 86400))["n"]
    if n1 >= PER_MINUTE:
        raise SupportError("You're sending messages very quickly - give it a moment.")
    if nd >= PER_DAY:
        raise SupportError("That's a lot of messages today - the team will get back to you, or email info.pipdesk@gmail.com.")


def send(user: dict | None, body: str, token: str | None = None, guest: dict | None = None, ip: str = "",
         human: bool = False) -> dict:
    """A message from the member/visitor. The bot answers if the thread is still with the bot."""
    body = (body or "").strip()
    if not body and not human:
        raise SupportError("Write a message first.")
    if len(body) > MAX_LEN:
        raise SupportError(f"Please keep messages under {MAX_LEN} characters.")
    t = _thread_for(user, token, create=True, guest=guest, ip=ip)
    new_token = t.get("_new_token")
    _check_rate(t["id"])
    last = 0 if t.get("_created") else (db.q1("SELECT MAX(id) m FROM support_messages WHERE thread_id=?", (t["id"],)) or {}).get("m") or 0
    if body:
        _add(t["id"], "user", body)
    if t["status"] == "solved":                       # a guest writing again after we closed it: reopen with the bot
        db.execute("UPDATE support_threads SET status='bot' WHERE id=?", (t["id"],)); t["status"] = "bot"
    if human and t["status"] != "human":
        _handoff(t, user, reason="asked for a person")
    elif t["status"] == "bot" and body:
        _bot_reply(t, user)
    elif t["status"] == "human" and body:
        _tell_staff(t, user, body, first=False)
    t = db.q1("SELECT * FROM support_threads WHERE id=?", (t["id"],))
    if new_token:
        t["_new_token"] = new_token
    return _public(t, last)


def _handoff(t: dict, user: dict | None, reason: str) -> None:
    where = " and by email" if t.get("email") else " - you'll get a notification"
    _add(t["id"], "bot", HANDOFF_TEXT.format(where=where))
    db.execute("UPDATE support_threads SET status='human', handoff_at=? WHERE id=?", (time.time(), t["id"]))
    last = db.q1("SELECT body FROM support_messages WHERE thread_id=? AND sender='user' ORDER BY id DESC LIMIT 1", (t["id"],))
    _tell_staff(t, user, (last or {}).get("body") or reason, first=True)


def _bot_reply(t: dict, user: dict | None) -> None:
    from . import plans
    today = time.strftime("%Y-%m-%d")
    used = (db.kv_get(f"support_bot:{today}") or {}).get("n", 0)
    if used >= BOT_DAILY_CAP:
        return _handoff(t, user, reason="bot daily limit")
    db.kv_set(f"support_bot:{today}", {"n": used + 1})
    hist = db.q("SELECT sender, body FROM support_messages WHERE thread_id=? ORDER BY id DESC LIMIT ?", (t["id"], HISTORY))[::-1]
    who = "A website visitor (not signed in)."
    if user and user.get("id"):
        plan = plans.effective(user)
        who = f"A signed-in member on the {plan.title()} plan" + (f" (plan paid until {user.get('plan_until')})" if user.get("plan_until") else "") + "."
    system = (
        "You are the PipsTribe support assistant, a bot (say so if asked; never claim to be a person). Answer the user's latest question "
        "using ONLY the knowledge below and the facts about the user. Be friendly, short (1-4 sentences, plain words), and give exact app "
        "steps when useful. Never give trading or financial advice or say whether to buy/sell; never promise profits. "
        "Hand off to a human when: the answer isn't in the knowledge; it's about a specific payment, charge, refund, failed payment, "
        "billing error or plan not activating; account access or changes you can't do; a bug or something not working; a complaint, "
        "a report about another member, a legal or privacy request, a partnership; or the user asks for a person. "
        "Reply with JSON only: {\"reply\": \"...\", \"handoff\": true|false}. When handoff is true, reply may be a one-sentence "
        "acknowledgement or empty.\n\nUser: " + who + "\n\nKNOWLEDGE:\n" + _knowledge())
    msgs = [{"role": "assistant" if m["sender"] in ("bot", "staff") else "user", "content": m["body"]} for m in hist]
    while msgs and msgs[0]["role"] == "assistant":                  # the API wants the first turn to be the user's
        msgs.pop(0)
    merged: list[dict] = []
    for m in msgs:                                                   # and roles to alternate
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"] += "\n" + m["content"]
        else:
            merged.append(dict(m))
    try:
        from .agent import _client
        resp = _client().messages.create(model=config.CLAUDE_MODEL, max_tokens=400, system=system, messages=merged)
        txt = "".join(b.text for b in resp.content if b.type == "text").strip()
        js = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
        reply, handoff = str(js.get("reply") or "").strip()[:1500], bool(js.get("handoff"))
    except Exception as e:
        log.warning("support bot failed: %s", e)
        reply, handoff = "", True
    if handoff:
        if reply:
            _add(t["id"], "bot", reply)
        return _handoff(t, user, reason="bot couldn't answer")
    _add(t["id"], "bot", reply or "Sorry, I didn't catch that - could you put it another way?")


def _admins() -> list[str]:
    if db.backend() != "postgres":
        return []
    return [r["id"] for r in db.q("SELECT id::text id FROM public.profiles WHERE role='admin'")]


def _tell_staff(t: dict, user: dict | None, text: str, first: bool) -> None:
    """Alert + phone notification to every admin. Follow-ups in a thread are grouped (one per 10 minutes)."""
    now = time.time()
    if not first:
        key = f"support_ping:{t['id']}"
        if now - (db.kv_get(key) or {}).get("t", 0) < 600:
            return
        db.kv_set(key, {"t": now})
    from . import members, push
    who = t.get("name") or (user or {}).get("username") or (user or {}).get("email") or "A member"
    if user and user.get("id") and db.backend() == "postgres":
        p = db.q1("SELECT username FROM public.profiles WHERE id::text=?", (user["id"],))
        who = "@" + p["username"] if p and p.get("username") else who
    title = f"Support: {who} {'needs a person' if first else 'wrote again'}"
    body = text[:140]
    for uid in _admins():
        db.insert("alerts", {"created_at": now, "symbol": "", "title": title, "body": body, "kind": "support", "user_id": uid})
        try:
            with members.run_as({"id": uid, "owner": False}):
                push.notify(title, body, f"/app/#supportdesk/{t['id']}", tag=f"support-{t['id']}", kind="support")
        except Exception as e:
            log.debug("support push %s: %s", uid, e)


# ------------------------------------------------------------------ the team's inbox
def is_staff(user: dict | None) -> bool:
    return bool(user) and (bool(user.get("owner")) or user.get("role") == "admin")


def _need_staff(user):
    if not is_staff(user):
        raise PermissionError("Only the PipsTribe team can open the support inbox.")


def inbox(user: dict, status: str = "open") -> dict:
    _need_staff(user)
    where = "status='human'" if status == "waiting" else "status<>'solved'" if status == "open" else "status='solved'" if status == "solved" else "1=1"
    rows = db.q(f"SELECT * FROM support_threads WHERE {where} ORDER BY (status='human') DESC, updated_at DESC LIMIT 100")
    ids = [r["user_id"] for r in rows if r.get("user_id")]
    names = {}
    if ids and db.backend() == "postgres":
        names = {r["id"]: r for r in db.q("SELECT id::text id, username, display_name, plan FROM public.profiles WHERE id::text IN ("
                                          + ",".join("?" * len(ids)) + ")", tuple(ids))}
    out = []
    for r in rows:
        last = db.q1("SELECT sender, body, created_at FROM support_messages WHERE thread_id=? ORDER BY id DESC LIMIT 1", (r["id"],)) or {}
        unread = db.q1("SELECT COUNT(*) n FROM support_messages WHERE thread_id=? AND sender='user' AND created_at>?", (r["id"], r["staff_seen_at"]))["n"]
        p = names.get(r.get("user_id")) or {}
        out.append({"id": r["id"], "status": r["status"], "source": r["source"], "updated_at": r["updated_at"],
                    "who": ("@" + p["username"]) if p.get("username") else (r.get("name") or "Member"), "email": r.get("email"),
                    "plan": p.get("plan"), "last": {"from": last.get("sender"), "body": (last.get("body") or "")[:120]}, "unread": unread})
    waiting = db.q1("SELECT COUNT(*) n FROM support_threads WHERE status='human'")["n"]
    return {"threads": out, "waiting": waiting}


def staff_thread(user: dict, tid: int) -> dict:
    _need_staff(user)
    t = db.q1("SELECT * FROM support_threads WHERE id=?", (tid,))
    if not t:
        raise SupportError("Chat not found.")
    db.execute("UPDATE support_threads SET staff_seen_at=? WHERE id=?", (time.time(), tid))
    who = t.get("name") or "Member"
    if t.get("user_id") and db.backend() == "postgres":
        p = db.q1("SELECT username, plan FROM public.profiles WHERE id::text=?", (t["user_id"],))
        if p:
            who = "@" + (p.get("username") or "member")
    return {"thread": {"id": t["id"], "status": t["status"], "source": t["source"], "who": who, "email": t.get("email"),
                       "user_id": t.get("user_id"), "created_at": t["created_at"]}, "messages": _messages(tid)}


def staff_reply(user: dict, tid: int, body: str) -> dict:
    _need_staff(user)
    body = (body or "").strip()
    if not body:
        raise SupportError("Write a reply first.")
    t = db.q1("SELECT * FROM support_threads WHERE id=?", (tid,))
    if not t:
        raise SupportError("Chat not found.")
    _add(tid, "staff", body[:4000], staff_id=user.get("id"))
    db.execute("UPDATE support_threads SET status='human', staff_seen_at=? WHERE id=?", (time.time(), tid))
    if t.get("user_id"):
        from . import members, push
        db.insert("alerts", {"created_at": time.time(), "symbol": "", "title": "The PipsTribe team replied", "body": body[:140],
                             "kind": "support", "user_id": t["user_id"]})
        try:
            with members.run_as({"id": t["user_id"], "owner": False}):
                push.notify("The PipsTribe team replied", body[:140], "/app/#support", tag=f"support-{tid}", kind="support")
        except Exception as e:
            log.debug("support reply push: %s", e)
    return staff_thread(user, tid)


def set_status(user: dict, tid: int, status: str) -> dict:
    _need_staff(user)
    if status not in ("bot", "human", "solved"):
        raise SupportError("Unknown status.")
    db.execute("UPDATE support_threads SET status=? WHERE id=?", (status, tid))
    if status == "solved":
        _add(tid, "system", "The team marked this chat as solved. Write again any time if you need more help.")
    elif status == "bot":
        _add(tid, "system", "You're back with the PipsTribe assistant (bot).")
    return staff_thread(user, tid)


def waiting_count(user: dict | None) -> int:
    return db.q1("SELECT COUNT(*) n FROM support_threads WHERE status='human'")["n"] if is_staff(user) else 0
