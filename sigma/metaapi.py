"""A small REST client for MetaApi (metaapi.cloud): MetaTrader 5 accounts in the cloud, no Windows needed.

Used for two things:
  1. the owner's bot and copy trading on an MT5 account (master password -> trading allowed)
  2. members' verified live track records (investor password -> read-only; PipsTribe can never trade)

Secrets: METAAPI_TOKEN lives in Render only. Members' MT5 passwords are passed straight to MetaApi
when they connect and are never stored by PipsTribe."""
from __future__ import annotations

import logging
import secrets
import time
from urllib.parse import quote

from . import config

log = logging.getLogger("sigma.metaapi")
PROVISIONING = "https://mt-provisioning-api-v1.agiliumtrade.agiliumtrade.ai"


class MetaApiError(RuntimeError):
    def __init__(self, msg: str, status: int = 0):
        super().__init__(msg)
        self.status = status


def enabled() -> bool:
    return bool(config.METAAPI_TOKEN)


def client_url(region: str | None = None) -> str:
    return f"https://mt-client-api-v1.{region or config.METAAPI_REGION}.agiliumtrade.ai"


def _session():
    from .data.http import _session as s
    return s


def call(method: str, url: str, body: dict | None = None, headers: dict | None = None, timeout: float = 30,
         ok_404: bool = False):
    if not enabled():
        raise MetaApiError("MetaApi isn't set up (METAAPI_TOKEN is empty).")
    h = {"auth-token": config.METAAPI_TOKEN, "Accept": "application/json", **(headers or {})}
    r = _session().request(method, url, json=body, headers=h, timeout=timeout)
    if r.status_code == 404 and ok_404:
        return None
    if r.status_code >= 400:
        try:
            js = r.json()
            msg = js.get("message") or js.get("error") or r.text[:200]
            det = js.get("details")
            if isinstance(det, list) and det:
                msg += ": " + "; ".join(str(d.get("message", d)) if isinstance(d, dict) else str(d) for d in det[:3])
        except Exception:
            msg = r.text[:200] or f"HTTP {r.status_code}"
        raise MetaApiError(msg, r.status_code)
    if r.status_code == 204 or not r.content:
        return {}
    try:
        return r.json()
    except Exception:
        return {}


# ------------------------------------------------------------------ provisioning (accounts)
def create_account(name: str, login: str, password: str, server: str, platform: str = "mt5",
                   read_only: bool = True) -> dict:
    """Adds an MT account to MetaApi. Polls while MetaApi detects the broker settings (HTTP 202)."""
    tx = secrets.token_hex(16)
    body = {"name": name[:60], "login": str(login).strip(), "password": password, "server": server.strip(),
            "platform": platform, "magic": 0, "type": "cloud-g2", "region": config.METAAPI_REGION,
            "reliability": "high", "manualTrades": read_only}
    for _ in range(12):
        h = {"transaction-id": tx, "Content-Type": "application/json"}
        r = _session().post(PROVISIONING + "/users/current/accounts", json=body, timeout=60,
                            headers={"auth-token": config.METAAPI_TOKEN, **h})
        if r.status_code == 202:
            time.sleep(min(float(r.headers.get("Retry-After", 5) or 5), 15))
            continue
        if r.status_code >= 400:
            try:
                js = r.json()
                msg = js.get("message") or r.text[:200]
            except Exception:
                msg = r.text[:200]
            raise MetaApiError(msg or "MetaApi refused the account", r.status_code)
        return r.json()
    raise MetaApiError("MetaApi is still checking the broker - try again in a minute.")


def account(account_id: str) -> dict | None:
    return call("GET", f"{PROVISIONING}/users/current/accounts/{account_id}", ok_404=True)


def deploy(account_id: str) -> None:
    call("POST", f"{PROVISIONING}/users/current/accounts/{account_id}/deploy")


def undeploy(account_id: str) -> None:
    call("POST", f"{PROVISIONING}/users/current/accounts/{account_id}/undeploy")


def delete_account(account_id: str) -> None:
    call("DELETE", f"{PROVISIONING}/users/current/accounts/{account_id}", ok_404=True)


def wait_connected(account_id: str, timeout: float = 180) -> dict:
    """Deploys if needed and waits until MetaApi is connected to the broker."""
    end = time.time() + timeout
    a = account(account_id) or {}
    if a.get("state") not in ("DEPLOYED", "DEPLOYING"):
        deploy(account_id)
    while time.time() < end:
        a = account(account_id) or {}
        if a.get("state") == "DEPLOYED" and a.get("connectionStatus") == "CONNECTED":
            return a
        if a.get("state") == "DEPLOY_FAILED":
            raise MetaApiError("MetaApi couldn't start the MT5 connection (check the server name).")
        time.sleep(5)
    raise MetaApiError("MT5 didn't connect in time - check the login, password and server name.")


# ------------------------------------------------------------------ trading account data
_REGIONS: dict[str, str] = {}


def region_of(account_id: str) -> str:
    """The region an account lives in (London, New York...) - read from MetaApi once and remembered."""
    if account_id not in _REGIONS:
        try:
            r = (account(account_id) or {}).get("region")
        except MetaApiError:
            r = None
        if not r:
            return config.METAAPI_REGION
        _REGIONS[account_id] = r
    return _REGIONS[account_id]


def _acc(account_id: str, path: str, region: str | None = None) -> str:
    return f"{client_url(region or region_of(account_id))}/users/current/accounts/{account_id}{path}"


def account_information(account_id: str, region: str | None = None) -> dict:
    return call("GET", _acc(account_id, "/account-information", region))


def positions(account_id: str, region: str | None = None) -> list[dict]:
    return call("GET", _acc(account_id, "/positions", region)) or []


def position(account_id: str, position_id: str, region: str | None = None) -> dict | None:
    return call("GET", _acc(account_id, f"/positions/{quote(str(position_id))}", region), ok_404=True)


def deals_for_position(account_id: str, position_id: str, region: str | None = None) -> list[dict]:
    return call("GET", _acc(account_id, f"/history-deals/position/{quote(str(position_id))}", region)) or []


def deals_between(account_id: str, start: float, end: float, region: str | None = None) -> list[dict]:
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))
    return call("GET", _acc(account_id, f"/history-deals/time/{iso(start)}/{iso(end)}", region)) or []


def symbols(account_id: str, region: str | None = None) -> list[str]:
    return call("GET", _acc(account_id, "/symbols", region)) or []


def specification(account_id: str, symbol: str, region: str | None = None) -> dict:
    return call("GET", _acc(account_id, f"/symbols/{quote(symbol)}/specification", region))


def current_price(account_id: str, symbol: str, region: str | None = None) -> dict:
    return call("GET", _acc(account_id, f"/symbols/{quote(symbol)}/current-price", region))


def trade(account_id: str, body: dict, region: str | None = None) -> dict:
    r = call("POST", _acc(account_id, "/trade", region), body, {"Content-Type": "application/json"})
    if str(r.get("numericCode")) not in ("10008", "10009", "10010") and r.get("stringCode") not in (
            "TRADE_RETCODE_DONE", "TRADE_RETCODE_PLACED", "TRADE_RETCODE_DONE_PARTIAL"):
        raise MetaApiError(f"MT5 refused: {r.get('message') or r.get('stringCode') or r}")
    return r
