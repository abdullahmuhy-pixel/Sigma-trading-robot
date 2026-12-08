import os
import tempfile
import time

import pytest

from sigma import db, groups, plans

GOLD = {"id": "u-gold", "plan": "gold", "plan_until": time.time() + 86400}
PLAT = {"id": "u-plat", "plan": "platinum", "plan_until": None}
FREE = {"id": "u-free", "plan": "free"}
FREE2 = {"id": "u-free2", "plan": "free"}
MOD = {"id": "u-mod", "plan": "free", "role": "moderator"}


@pytest.fixture(autouse=True)
def fresh():
    db.connect(os.path.join(tempfile.mkdtemp(), "g.db"))
    db.execute("CREATE TABLE rooms (id TEXT PRIMARY KEY, mod_bot INTEGER DEFAULT 1, allow_links INTEGER DEFAULT 0, name TEXT, description TEXT, kind TEXT, symbol TEXT, icon TEXT,"
               " sort INTEGER, locked INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP, min_plan TEXT,"
               " owner_id TEXT, visibility TEXT, invite_code TEXT UNIQUE, member_count INTEGER DEFAULT 0, rules TEXT,"
               " parent_id TEXT, channel_type TEXT, official INTEGER DEFAULT 0)")
    db.execute("CREATE TABLE group_members (room_id TEXT, user_id TEXT, role TEXT, joined_at TEXT DEFAULT CURRENT_TIMESTAMP,"
               " PRIMARY KEY (room_id, user_id))")


def test_plan_limits_for_creating_groups():
    with pytest.raises(plans.PlanLimit, match="Gold"):
        groups.create(FREE, "Free folk")
    g = groups.create(GOLD, "Gold Snipers", "XAU scalps", "public")
    assert g["my_role"] == "owner" and g["invite_code"] and g["visibility"] == "public"
    with pytest.raises(plans.PlanLimit, match="Platinum"):
        groups.create(GOLD, "Second one")
    with pytest.raises(plans.PlanLimit, match="Private groups are part of Platinum"):
        groups.create({**GOLD, "id": "u-gold2"}, "Secret", visibility="private")
    for i, v in enumerate(("private", "public", "private")):
        groups.create(PLAT, f"Plat {i}", visibility=v)
    with pytest.raises(plans.PlanLimit):
        groups.create(PLAT, "Plat 4")
    groups.create(MOD, "Staff can always")
    with pytest.raises(groups.GroupError, match="already a group"):
        groups.create(MOD, "gold snipers")
    expired = {**GOLD, "id": "u-x", "plan_until": time.time() - 5}
    with pytest.raises(plans.PlanLimit):
        groups.create(expired, "Lapsed")


def test_join_public_private_and_invites():
    pub = groups.create(GOLD, "Open House")
    priv = groups.create(PLAT, "Inner Circle", visibility="private")
    assert groups.join(FREE, pub["id"])["my_role"] == "member"
    with pytest.raises(groups.GroupError, match="private"):
        groups.join(FREE, priv["id"])
    with pytest.raises(groups.GroupError, match="private"):
        groups.detail(FREE, priv["id"])                                   # can't even peek
    assert "invite_code" not in groups.detail(FREE, pub["id"])           # members don't see the code
    g = groups.join_code(FREE, priv["invite_code"].lower())
    assert g["my_role"] == "member" and g["id"] == priv["id"]
    new = groups.reset_invite(PLAT, priv["id"])
    with pytest.raises(groups.GroupError, match="isn't valid"):
        groups.join_code(FREE2, priv["invite_code"])                    # old link stops working
    groups.join_code(FREE2, new)
    assert [g["id"] for g in groups.directory(FREE["id"])] == [pub["id"]]   # private never listed
    assert {g["id"] for g in groups.mine(FREE["id"])} == {pub["id"], priv["id"]}


def test_admin_rights():
    g = groups.create(PLAT, "Desk")["id"]
    groups.join(FREE, g); groups.join(FREE2, g)
    with pytest.raises(groups.GroupError, match="moderators"):
        groups.manage(FREE, g, FREE2["id"], "remove")
    groups.manage(PLAT, g, FREE["id"], "promote")
    assert groups.role(g, FREE["id"]) == "admin"
    with pytest.raises(groups.GroupError, match="Only the owner"):
        groups.manage(FREE, g, FREE2["id"], "promote")
    groups.manage(FREE, g, FREE2["id"], "remove")                     # admins can remove members
    assert groups.role(g, FREE2["id"]) is None
    with pytest.raises(groups.GroupError, match="owner can't"):
        groups.manage(FREE, g, PLAT["id"], "remove")
    with pytest.raises(groups.GroupError, match="own this group"):
        groups.leave(PLAT, g)
    upd = groups.update(FREE, g, locked=True, description="Signals desk")
    assert upd["locked"] and upd["description"] == "Signals desk"
    with pytest.raises(groups.GroupError, match="Only the group's owner"):
        groups.delete(FREE, g)
    groups.delete(PLAT, g)
    assert groups.get_room(g) is None


def test_ranking_by_win_rate():
    a = groups.create(GOLD, "Alpha")["id"]
    b = groups.create(PLAT, "Bravo")["id"]
    c = groups.create(MOD, "Charlie")["id"]
    now = time.time()

    def trades(room, results):
        for r in results:
            db.insert("ideas", {"user_id": "x", "created_at": now, "symbol": "EURUSD", "timeframe": "H1", "direction": 1,
                                "order_type": "MARKET", "entry": 1.1, "sl": 1.09, "tp": 1.12, "expires_at": now + 9e3,
                                "status": "won" if r > 0 else "lost", "r_multiple": r, "room_id": room})
    trades(a, [2, 2, -1, -1, -1])           # 40%
    trades(b, [2, 2, 2, -1, -1, -1])        # 50%
    trades(c, [2, 2])                       # too few to rank
    d = groups.directory(None)
    assert [g["name"] for g in d] == ["Bravo", "Alpha", "Charlie"]
    assert d[0]["rank"] == 1 and d[1]["rank"] == 2 and "rank" not in d[2]
    assert d[0]["record"]["win_rate"] == 0.5 and not d[2]["record"]["ranked"]


def test_group_trades_post_open_close(monkeypatch):
    from sigma import engine, ideas, members
    from sigma.data import market
    px = {"v": 1.10000}
    monkeypatch.setattr(market, "last_price", lambda name, max_age=2.0: px["v"])
    monkeypatch.setattr(engine, "is_closed_now", lambda name: False)
    monkeypatch.setattr(members, "spawn", lambda fn, *a: None)
    g = groups.create(PLAT, "Desk")["id"]
    groups.join(FREE, g)
    base = {"symbol": "EURUSD", "timeframe": "H1", "direction": "BUY", "sl": 1.0970, "tp": 1.1060, "room_id": g}
    with members.run_as(FREE):
        with pytest.raises(ideas.IdeaError, match="admins"):
            ideas.create(FREE["id"], base)                                  # members can't post group trades
    with members.run_as(PLAT):
        t = ideas.create(PLAT["id"], base)
        pend = ideas.create(PLAT["id"], {**base, "entry": 1.0990, "sl": 1.0960, "tp": 1.1050})
        for _ in range(3):                                                  # group trades don't use the personal cap
            ideas.create(PLAT["id"], {**base, "symbol": "GBPUSD"}) if _ < 3 else None
    assert t["room_id"] == g and t["status"] == "open"
    assert [i["id"] for i in ideas.feed(None)] == []                        # not in the community feed
    assert len(ideas.feed(None, room=g)) == 5
    with pytest.raises(ideas.IdeaError, match="admins"):
        ideas.close_now(FREE, t["id"])
    px["v"] = 1.10300                                                       # +1R before spread
    c = ideas.close_now(PLAT, t["id"])
    assert c["status"] == "closed" and 0.8 < c["r_multiple"] < 1.0
    with pytest.raises(ideas.IdeaError, match="isn't open"):
        ideas.close_now(PLAT, t["id"])
    groups.manage(PLAT, g, FREE["id"], "promote")                          # group admins can manage trades
    o = ideas.open_now(FREE, pend["id"])
    assert o["status"] == "open" and o["entry"] == 1.10300 and o["order_type"] == "MARKET"
    personal = {**base}; personal.pop("room_id")
    with members.run_as(PLAT):
        mine = ideas.create(PLAT["id"], personal)
    with pytest.raises(ideas.IdeaError, match="Only group trades"):
        ideas.close_now(PLAT, mine["id"])                                    # personal ideas run to SL/TP
    rec = groups.record(g)
    assert rec["closed"] == 1 and rec["wins"] == 1 and rec["win_rate"] == 1.0



def test_channels_chosen_at_creation_and_managed():
    g = groups.create(GOLD, "Chan Test", channels=["analysis", "wins", "voice", "bogus"])
    assert [c["channel_type"] for c in g["channels"]] == ["analysis", "wins", "voice"]
    d = groups.create(PLAT, "Defaults")                                  # no choice = the default set
    assert [c["channel_type"] for c in d["channels"]] == groups.DEFAULT_CHANNELS
    ann = [c for c in d["channels"] if c["channel_type"] == "announcements"][0]
    assert ann["locked"]                                                 # announcements: admins only
    groups.join(FREE, g["id"])
    with pytest.raises(groups.GroupError, match="admins"):
        groups.add_channel(FREE, g["id"], "media")
    chs = groups.add_channel(GOLD, g["id"], "media")
    assert chs[-1]["channel_type"] == "media"
    with pytest.raises(groups.GroupError, match="already"):
        groups.add_channel(GOLD, g["id"], "media")
    chs = groups.add_channel(GOLD, g["id"], name="Gold Scalps!!", icon="🥇", locked=True)
    custom = chs[-1]
    assert custom["name"] == "gold-scalps" and custom["channel_type"] == "custom" and custom["locked"]
    chs = groups.update_channel(GOLD, g["id"], custom["id"], locked=False, name="xau scalps")
    assert [c for c in chs if c["id"] == custom["id"]][0]["name"] == "xau-scalps"
    chs = groups.remove_channel(GOLD, g["id"], custom["id"])
    assert custom["id"] not in [c["id"] for c in chs]
    assert all(len(c["id"]) <= 64 for c in chs)



def test_official_groups_free_limit():
    for i, gid in enumerate(("general", "gold", "eurusd", "gbpusd")):
        db.execute("INSERT INTO rooms (id, name, kind, sort, visibility, official, owner_id) VALUES (?,?,'group',?,'public',1,'owner')",
                   (gid, gid, i))
    assert [g["id"] for g in groups.official(None)] == ["general", "gold", "eurusd", "gbpusd"]
    assert groups.directory(None) == []                                   # not in the members' directory
    groups.join(FREE, "general"); groups.join(FREE, "gold"); groups.join(FREE, "eurusd")
    with pytest.raises(plans.PlanLimit, match="Free includes 2 official groups") as e:
        groups.join(FREE, "gbpusd")
    assert e.value.need == "gold"
    groups.leave(FREE, "gold")
    groups.join(FREE, "gbpusd")                                          # leave one to switch
    assert set(groups.official_joined(FREE["id"])) == {"eurusd", "gbpusd"}
    for gid in ("gold", "eurusd", "gbpusd"):
        groups.join(GOLD, gid)                                           # Gold: all of them
    groups.join(MOD, "gold")
    with pytest.raises(groups.GroupError, match="can't be deleted"):
        groups.delete({**FREE, "id": "owner"}, "gold")


def test_moderators_and_robot_settings():
    g = groups.create(PLAT, "Mods")["id"]
    groups.join(FREE, g); groups.join(FREE2, g)
    groups.manage(PLAT, g, FREE["id"], "make_mod")
    assert groups.role(g, FREE["id"]) == "moderator"
    with pytest.raises(groups.GroupError, match="owner and admins"):
        groups.manage(FREE, g, FREE2["id"], "make_mod")               # moderators can't appoint moderators
    with pytest.raises(groups.GroupError, match="Only the owner"):
        groups.manage(FREE, g, FREE2["id"], "promote")
    with pytest.raises(groups.GroupError):
        groups.update(FREE, g, description="x")                         # nor change settings
    groups.manage(FREE, g, FREE2["id"], "remove")                     # but they remove members
    assert groups.role(g, FREE2["id"]) is None
    groups.join(FREE2, g); groups.manage(PLAT, g, FREE2["id"], "promote")
    with pytest.raises(groups.GroupError, match="only remove members"):
        groups.manage(FREE, g, FREE2["id"], "remove")                 # ... not admins
    groups.manage(PLAT, g, FREE["id"], "unmod")
    assert groups.role(g, FREE["id"]) == "member"
    d = groups.update(PLAT, g, mod_bot=False, allow_links=True)
    assert d["mod_bot"] is False and d["allow_links"] is True

