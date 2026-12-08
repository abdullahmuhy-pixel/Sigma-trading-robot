import pytest

from sigma import auth, config


class R:
    def __init__(self, code, js=None):
        self.status_code, self._js = code, js or {}

    def json(self):
        return self._js


@pytest.fixture()
def supa(monkeypatch):
    auth._cache.clear()
    monkeypatch.setattr(config, "SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setattr(config, "SUPABASE_KEY", "sb_publishable_test")
    monkeypatch.setattr(config, "OWNER_EMAIL", "owner@example.com")
    monkeypatch.setattr(config, "SIGNUPS_OPEN", False)
    calls = []
    users = {"tok-owner": {"id": "u1", "email": "Owner@Example.com"}, "tok-member": {"id": "u2", "email": "m@x.com"}}

    def get(url, timeout=None, headers=None):
        calls.append(headers["Authorization"])
        assert url == "https://x.supabase.co/auth/v1/user" and headers["apikey"] == "sb_publishable_test"
        tok = headers["Authorization"][7:]
        if tok == "tok-down":
            raise ConnectionError("supabase unreachable")
        return R(200, users[tok]) if tok in users else R(401)
    monkeypatch.setattr(auth._session, "get", get)
    return calls


def test_owner_member_and_waitlist(supa, monkeypatch):
    o = auth.verify("tok-owner")
    assert o["owner"] and o["role"] == "admin" and o["access"] == "full"
    m = auth.verify("tok-member")
    assert not m["owner"] and m["access"] == "waitlist"
    assert auth.verify("tok-bad") is None
    monkeypatch.setattr(config, "SIGNUPS_OPEN", True)
    auth._cache.clear()
    assert auth.verify("tok-member")["access"] == "full"


def test_tokens_are_checked_once_then_cached(supa):
    for _ in range(5):
        auth.verify("tok-member")
    assert len(supa) == 1
    auth.forget("tok-member")
    auth.verify("tok-member")
    assert len(supa) == 2


def test_network_failure_is_not_cached(supa):
    assert auth.verify("tok-down") is None and auth.verify("tok-down") is None
    assert len(supa) == 2


def test_request_header_or_cookie(supa):
    assert auth.from_request({"authorization": "Bearer tok-owner"}, {})["owner"]
    assert auth.from_request({}, {"sigma_at": "tok-member"})["id"] == "u2"
    assert auth.from_request({}, {}) is None


def test_community_switch_opens_waitlist(supa, monkeypatch):
    from sigma import db
    store = {"community_open": False}
    monkeypatch.setattr(db, "q1", lambda sql, a=(): {"value": store["community_open"]} if "app_settings" in sql else None)
    monkeypatch.setattr(db, "execute", lambda sql, a=(): store.update(community_open=a[0] == "true"))
    auth._open_cache.update(t=0, v=False)
    assert auth.verify("tok-member")["access"] == "waitlist"
    auth.set_community_open(True)
    assert store["community_open"] is True
    assert auth.verify("tok-member")["access"] == "full"      # token cache was cleared by the switch
    auth.set_community_open(False)
    assert auth.verify("tok-member")["access"] == "waitlist"


def test_settings_read_failure_keeps_last_value(supa, monkeypatch):
    from sigma import db
    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(db, "q1", boom)
    auth._open_cache.update(t=0, v=True)
    assert auth.community_open() is True
