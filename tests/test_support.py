import json

import pytest

from sigma import db, support

MEMBER = {"id": "u-mem", "plan": "gold", "role": "member", "owner": False}
OTHER = {"id": "u-other", "plan": "free", "role": "member", "owner": False}
ADMIN = {"id": "u-admin", "role": "admin", "owner": False}
OWNER = {"id": "u-owner", "owner": True, "role": "admin"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db.connect(str(tmp_path / "s.db"))
    replies = []          # what the fake bot answers next (dicts), or an exception
    calls, pushes = [], []

    class Client:
        class messages:
            @staticmethod
            def create(**k):
                calls.append(k)
                r = replies.pop(0) if replies else {"reply": "Sure!", "handoff": False}
                if isinstance(r, Exception):
                    raise r
                return type("R", (), {"content": [type("B", (), {"type": "text", "text": json.dumps(r)})]})()
    import sigma.agent
    from sigma import push
    monkeypatch.setattr(sigma.agent, "_client", lambda: Client())
    monkeypatch.setattr(support, "_admins", lambda: ["u-admin", "u-owner"])
    monkeypatch.setattr(support, "_knowledge", lambda: support.KNOWLEDGE.replace("{plans}", "Free, Gold, Platinum"))
    monkeypatch.setattr(push, "notify", lambda *a, **k: pushes.append((a[0], k.get("kind"))))
    return replies, calls, pushes


def senders(r):
    return [m["from"] for m in r["messages"]]


def test_bot_answers_from_knowledge(env):
    replies, calls, pushes = env
    replies.append({"reply": "Tap Me > Notifications and switch each kind on or off.", "handoff": False})
    r = support.send(MEMBER, "How do I turn off notifications?")
    assert senders(r) == ["bot", "user", "bot"] and r["messages"][0]["body"].startswith("Hi! I'm the PipsTribe assistant - a bot")
    assert r["messages"][-1]["body"].startswith("Tap Me > Notifications") and r["thread"]["status"] == "bot"
    sysmsg = calls[0]["system"]
    assert "Gold plan" in sysmsg and "KNOWLEDGE" in sysmsg and "never claim to be a person" in sysmsg
    assert calls[0]["messages"][0]["role"] == "user"                       # welcome message isn't sent as the first turn
    assert pushes == []                                                    # no person needed
    assert senders(support.view(MEMBER)) == ["bot", "user", "bot"]
    assert support.view(OTHER)["thread"] is None                           # nobody else sees it


def test_handoff_when_bot_cant_answer(env):
    replies, calls, pushes = env
    replies.append({"reply": "", "handoff": True})
    r = support.send(MEMBER, "I paid yesterday but I'm still on Free")
    assert r["thread"]["status"] == "human" and "connecting you with a member of the PipsTribe team" in r["messages"][-1]["body"]
    assert pushes == [("Support: A member needs a person", "support")] * 2       # both admins
    assert db.q1("SELECT COUNT(*) n FROM alerts WHERE kind='support'")["n"] == 2
    # the bot stays quiet now; a follow-up pings staff at most once every 10 minutes
    n = len(calls)
    support.send(MEMBER, "Reference 12345"); support.send(MEMBER, "Hello?")
    assert len(calls) == n and len(pushes) == 4
    # the team answers - the member is notified - then marks it solved
    inbox = support.inbox(ADMIN)
    assert inbox["waiting"] == 1 and inbox["threads"][0]["status"] == "human" and inbox["threads"][0]["unread"] == 3
    support.staff_reply(ADMIN, inbox["threads"][0]["id"], "Thanks - your Gold plan is now active.")
    assert pushes[-1] == ("The PipsTribe team replied", "support")
    assert senders(support.view(MEMBER))[-1] == "staff"
    support.set_status(OWNER, inbox["threads"][0]["id"], "solved")
    assert support.inbox(ADMIN)["waiting"] == 0
    r = support.send(MEMBER, "One more question")                         # writing again starts a fresh chat with the bot
    assert r["thread"]["id"] != inbox["threads"][0]["id"] and r["thread"]["status"] == "bot"


def test_talk_to_a_person_and_bot_failure(env):
    replies, calls, pushes = env
    r = support.send(MEMBER, "", human=True)
    assert r["thread"]["status"] == "human" and not calls and len(pushes) == 2
    replies.append(RuntimeError("api down"))
    r2 = support.send(OTHER, "Is there a discount?")                      # bot can't run -> straight to the team
    assert r2["thread"]["status"] == "human"


def test_website_guest_needs_name_email_and_token(env):
    replies, calls, pushes = env
    with pytest.raises(support.SupportError, match="name and a valid email"):
        support.send(None, "Hi", guest={"name": "Ada", "email": "nope"}, ip="1.2.3.4")
    r = support.send(None, "How much is Gold?", guest={"name": "Ada", "email": "ada@example.com"}, ip="1.2.3.4")
    tok = r["token"]
    assert len(tok) > 30 and r["thread"]["email"] == "ada@example.com" and senders(r) == ["bot", "user", "bot"]
    assert "website visitor" in calls[0]["system"]
    assert senders(support.view(None, tok)) == ["bot", "user", "bot"] and support.view(None, "wrong")["thread"] is None
    assert support.view(None, None)["thread"] is None
    r2 = support.send(None, "And Platinum?", token=tok)                   # same chat via the token, no new details needed
    assert r2["thread"]["id"] == r["thread"]["id"] and "token" not in r2
    assert [m["from"] for m in r2["messages"]] == ["user", "bot"]          # only what's new since before this message
    for i in range(support.GUEST_CHATS_PER_IP - 1):
        support.send(None, "hi", guest={"name": "X", "email": f"x{i}@example.com"}, ip="1.2.3.4")
    with pytest.raises(support.SupportError, match="Too many new chats"):
        support.send(None, "hi", guest={"name": "Y", "email": "y@example.com"}, ip="1.2.3.4")


def test_staff_only_inbox_and_limits(env, monkeypatch):
    replies, calls, pushes = env
    support.send(MEMBER, "hi")
    for who in (MEMBER, None):
        with pytest.raises(PermissionError):
            support.inbox(who)
    with pytest.raises(PermissionError):
        support.staff_reply(MEMBER, 1, "x")
    assert support.is_staff(ADMIN) and support.is_staff(OWNER) and not support.is_staff({"id": "m", "role": "moderator"})
    with pytest.raises(support.SupportError, match="under 1000"):
        support.send(MEMBER, "x" * 1001)
    monkeypatch.setattr(support, "PER_MINUTE", 2)
    support.send(MEMBER, "two")
    with pytest.raises(support.SupportError, match="very quickly"):
        support.send(MEMBER, "three")


def test_bot_daily_cap_sends_chats_to_people(env, monkeypatch):
    replies, calls, pushes = env
    monkeypatch.setattr(support, "BOT_DAILY_CAP", 1)
    support.send(MEMBER, "first")
    r = support.send(OTHER, "second")
    assert len(calls) == 1 and r["thread"]["status"] == "human"
