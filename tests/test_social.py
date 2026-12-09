import time

import pytest

from sigma import db, ideas, push, social
from tests.test_ideas import U1, U2, env, post  # noqa: F401  (reuse the idea fixtures)

U3 = "33333333-cccc"
ME2, ME3 = {"id": U2, "owner": False, "role": "member"}, {"id": U3, "owner": False, "role": "member"}


@pytest.fixture()
def quiet(monkeypatch):
    sent = []
    monkeypatch.setattr(push, "notify", lambda *a, **k: sent.append(a[0]))
    return sent


def test_comments_with_scam_filter_and_deletion(env, quiet):
    t = post()
    for bad in ("join my telegram for signals", "call me +27 82 123 4567", "check www.bestfx.com", "I do account management",
                "send usdt address", "visit https://bit.ly/abc"):
        with pytest.raises(social.SocialError):
            social.comment(ME2, t["id"], bad)
    social.comment(ME2, t["id"], "Nice level - see https://www.tradingview.com/x/AbC123/ for my view")
    c = social.comment(ME3, t["id"], "Waiting for London open on this")
    assert [x["body"][:4] for x in social.comments(t["id"], ME2)] == ["Nice", "Wait"]
    assert db.q1("SELECT comments FROM ideas WHERE id=?", (t["id"],))["comments"] == 2
    assert len(quiet) == 2 and "commented on your" in quiet[0]                       # the author is told
    with pytest.raises(social.SocialError):
        social.delete_comment(ME2, c["id"])                                            # not yours
    social.delete_comment({"id": U1, "owner": False, "role": "member"}, c["id"])      # the idea's author can remove it
    assert db.q1("SELECT comments FROM ideas WHERE id=?", (t["id"],))["comments"] == 1
    for _ in range(7):
        social.comment(ME3, t["id"], "ok")
    with pytest.raises(social.SocialError, match="Slow down"):
        social.comment(ME3, t["id"], "one more")


def test_own_comment_doesnt_notify(env, quiet):
    t = post()
    social.comment({"id": U1, "owner": False, "role": "member"}, t["id"], "Adding to this at the 50%")
    assert quiet == []


def test_reposts_toggle_and_show_in_feeds(env, quiet):
    a = post(); time.sleep(0.01)
    b = post(user=U2); time.sleep(0.01)
    with pytest.raises(social.SocialError):
        social.repost({"id": U1, "owner": False, "role": "member"}, a["id"])            # not your own
    r = social.repost(ME3, a["id"], "Same read here")
    assert r == {"reposted": True, "reposts": 1}
    f = ideas.feed(U3)
    assert [(x["id"], bool(x.get("repost"))) for x in f] == [(a["id"], True), (b["id"], False), (a["id"], False)]
    assert f[0]["repost"]["note"] == "Same read here" and f[0]["reposted"] is True and f[0]["reposts"] == 1
    assert "cursor" not in f[0] and f[1]["cursor"] == b["id"]                          # paging uses real ideas only
    prof = ideas.feed(U3, user_id=U3)
    assert [x["id"] for x in prof] == [a["id"]] and prof[0]["repost"]["by"]["id"] == U3
    assert social.repost(ME3, a["id"]) == {"reposted": False, "reposts": 0}             # tap again: undo
    assert [x["id"] for x in ideas.feed(U3)] == [b["id"], a["id"]]


def test_one_idea_for_share_links(env):
    t = post()
    one = ideas.one({"id": U2}, t["id"])
    assert one["id"] == t["id"] and one["comments"] == 0
    with pytest.raises(ideas.IdeaError):
        ideas.one({"id": U2}, 99999)
