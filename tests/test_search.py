from sigma import groups, search
from tests.test_groups import FREE, FREE2, GOLD, PLAT, fresh  # noqa: F401  (reuse the group fixtures)


def test_group_search_finds_public_and_your_private_groups_only():
    groups.create(GOLD, "Gold Snipers", "XAU scalps in London", "public")
    p = groups.create(PLAT, "Gold Vault", "private desk", visibility="private")
    groups.create({**PLAT, "id": "u-plat2"}, "Cable traders", "GBPUSD only", "public")
    names = lambda r: [g["name"] for g in r]
    assert names(search.groups("gold", FREE["id"])) == ["Gold Snipers"]                 # private group hidden
    assert sorted(names(search.groups("gold", PLAT["id"]))) == ["Gold Snipers", "Gold Vault"]   # owner sees theirs
    assert names(search.groups("london", FREE["id"])) == ["Gold Snipers"]               # description matches too
    assert names(search.groups("#cable", FREE2["id"])) == ["Cable traders"]
    assert search.groups("g", FREE["id"]) == [] and search.groups("%%", FREE["id"]) == []   # too short / wildcards stripped
    r = search.search("snip", FREE["id"])
    assert names(r["groups"]) == ["Gold Snipers"] and r["people"] == []                  # people need postgres
    assert search.search("x", None)["short"] is True
    assert search.groups("vault", PLAT["id"])[0]["my_role"] == "owner"
