import time

import pytest

from sigma import db, follows, ideas, push, social
from tests.test_ideas import U1, U2, env, post  # noqa: F401  (reuse the idea fixtures)

U3 = "33333333-cccc"
NAMES = {U1: "ada", U2: "bola", U3: "chidi"}
ME = {u: {"id": u, "owner": False, "role": "member"} for u in NAMES}


@pytest.fixture()
def people(env, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "notify", lambda *a, **k: sent.append((a[0], k.get("kind"))))
    monkeypatch.setattr(ideas, "user_by_name", lambda n: next(({"id": u, "username": v, "role": "member"}
                                                              for u, v in NAMES.items() if v == n.lower()), None))
    monkeypatch.setattr(ideas, "profiles", lambda ids: {u: {"id": u, "username": NAMES[u], "plan": "gold" if u == U2 else "free"}
                                                        for u in set(ids) if u in NAMES})
    return sent


def test_follow_toggle_counts_and_lists(people):
    assert follows.toggle(ME[U2], "ada") == {"followers": 1, "following": 0, "i_follow": True}
    r = follows.toggle(ME[U3], "ada")
    assert r["i_follow"] is True and r["followers"] == 2
    follows.toggle(ME[U1], "bola")
    assert follows.summary(U2, U1) == {"followers": 2, "following": 1, "i_follow": True, "follows_me": True, "me": False}
    assert follows.summary(None, U1)["i_follow"] is False
    lst = follows.people("ada", "followers", U2)
    assert [p["username"] for p in lst["people"]] == ["chidi", "bola"]                  # newest first
    assert [p["i_follow"] for p in lst["people"]] == [False, False] and lst["people"][1]["me"] is True
    assert [p["username"] for p in follows.people("ada", "following", U3)["people"]] == ["bola"]
    assert follows.toggle(ME[U3], "ada") == {"followers": 1, "following": 1, "i_follow": False}
    assert follows.counts(U1) == {"followers": 1, "following": 1}
    with pytest.raises(follows.FollowError):
        follows.toggle(ME[U1], "ada")                                                     # not yourself
    with pytest.raises(follows.FollowError):
        follows.toggle(ME[U1], "nobody")


def test_follow_alert_once_a_day(people):
    follows.toggle(ME[U2], "ada"); follows.toggle(ME[U2], "ada"); follows.toggle(ME[U2], "ada")
    assert people == [("@bola started following you", "social")]
    assert db.q1("SELECT COUNT(*) n FROM alerts WHERE user_id=? AND kind='social'", (U1,))["n"] == 1


def test_follow_rate_limit(people, monkeypatch):
    monkeypatch.setattr(follows, "RATE", (1, 3600))
    follows.toggle(ME[U3], "ada")
    with pytest.raises(follows.FollowError, match="last hour"):
        follows.toggle(ME[U3], "bola")
    assert follows.toggle(ME[U3], "ada")["i_follow"] is False                            # unfollowing is always fine


def test_following_feed_and_new_idea_notifications(people, monkeypatch):
    a = post(); time.sleep(0.01)
    b = post(user=U2); time.sleep(0.01)
    assert ideas.feed(U3, following=True) == []                                           # follows nobody yet
    follows.toggle(ME[U3], "bola")
    assert [x["id"] for x in ideas.feed(U3, following=True)] == [b["id"]]
    social.repost(ME[U2], a["id"])                                                        # bola reposts ada's idea
    f = ideas.feed(U3, following=True)
    assert [(x["id"], bool(x.get("repost"))) for x in f] == [(a["id"], True), (b["id"], False)]
    # a followed trader posting pings followers that have phone alerts on
    db.execute("INSERT INTO push_subs (endpoint, sub, user_id, created_at) VALUES ('e1', '{}', ?, 0)", (U3,))
    people.clear()
    follows.notify_followers({**b, "direction": 1})
    assert people == [("@bola posted a BUY idea on EURUSD", "following")]


def test_profile_and_suggestions(people, monkeypatch):
    follows.toggle(ME[U1], "bola"); follows.toggle(ME[U3], "bola")
    monkeypatch.setattr(ideas, "leaderboard", lambda days=30: [{"user_id": U3, "rank": 1, "total_r": 4.5}])
    s = follows.suggestions(U1)
    assert [(p["username"], p["why"]) for p in s] == [("chidi", "#1 on the leaderboard · +4.5R")]   # bola already followed
    s = follows.suggestions(U2)
    assert [p["username"] for p in s] == ["chidi"]                                        # never yourself
    assert [p["username"] for p in follows.suggestions(None)] == ["chidi", "bola"]


def test_mentions_in_comments(people):
    t = post()
    r = social.comment(ME[U2], t["id"], "@chidi look at this, and @ada too @bola @nobody")
    assert r["mentioned"] == ["chidi"]                                                    # author + self + unknown skipped
    assert ("@bola mentioned you on a EURUSD idea", "social") in people
