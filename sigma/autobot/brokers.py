"""Brokers the bot can trade through. Every broker offers the same small interface:

  balance() -> float                      account balance in the account currency
  open(symbol, direction, size, tp_price, sl_price) -> dict(ref, entry)
  close(ref, position) -> dict(exit, pnl)
  mark(position) -> dict(price, pnl, closed?, exit?)   current state of an open position
  multipliers(symbol) -> list[int] ; min_stake(symbol) -> float

PaperBroker  - the bot's own demo account (default). Fills at the live Deriv price, charges costs.
MT5Broker    - any MT5 account (Exness, Deriv MT5, IC Markets...) through MetaApi, sized in lots.
DerivBroker  - a real Deriv account (or a Deriv demo account) through Deriv's API, using
               Multipliers contracts with take profit and stop loss set on Deriv's side too,
               so positions stay protected even if the bot is offline.
"""
from __future__ import annotations

import json
import logging
import threading
import time

from .. import config, db
from ..data import market
from ..engine import COST_FRACTION
from ..symbols import resolve
from .sizing import DEFAULT_MULTIPLIERS, pnl

log = logging.getLogger("sigma.bot.broker")


class BrokerError(RuntimeError):
    pass


# --------------------------------------------------------------------------------- paper ---
class PaperBroker:
    name = "paper"
    live = False

    def __init__(self, start_balance: float = 100.0, currency: str = "USD", key: str = "bot_paper"):
        self.key = key                      # each feature keeps its own paper balance (bot / copier)
        acct = db.kv_get(key)
        if not acct:
            acct = {"balance": float(start_balance), "start_balance": float(start_balance),
                    "currency": currency, "created_at": time.time()}
            db.kv_set(key, acct)
        self.acct = acct
        self.currency = acct.get("currency", currency)

    def reset(self, start_balance: float, currency: str = "USD") -> None:
        self.acct = {"balance": float(start_balance), "start_balance": float(start_balance),
                     "currency": currency, "created_at": time.time()}
        db.kv_set(self.key, self.acct)

    def balance(self) -> float:
        return float((db.kv_get(self.key) or self.acct)["balance"])

    def _add(self, amount: float) -> None:
        a = db.kv_get(self.key) or self.acct
        a["balance"] = round(float(a["balance"]) + amount, 6)
        db.kv_set(self.key, a)
        self.acct = a

    def price(self, symbol: str) -> float:
        return market.last_price(symbol)

    def multipliers(self, symbol: str) -> list[int]:
        return DEFAULT_MULTIPLIERS.get(resolve(symbol).asset_class, [10, 20, 50, 100])

    def min_stake(self, symbol: str) -> float:
        return 1.0

    def cost_fraction(self, symbol: str) -> float:
        return COST_FRACTION.get(resolve(symbol).asset_class, 0.0003)

    def open(self, symbol: str, direction: int, size, tp_price: float, sl_price: float) -> dict:
        px = self.price(symbol)
        if self.balance() < size.stake:
            raise BrokerError("not enough balance for the stake")
        return {"ref": f"paper-{int(time.time() * 1000)}", "entry": px}

    def mark(self, pos: dict) -> dict:
        px = self.price(pos["symbol"])
        return {"price": px, "pnl": pnl(pos["exposure"], pos["direction"], pos["entry"], px, pos["cost"]),
                "closed": False}

    def close(self, ref: str, pos: dict) -> dict:
        px = self.price(pos["symbol"])
        p = pnl(pos["exposure"], pos["direction"], pos["entry"], px, pos["cost"])
        p = max(p, -pos["stake"])            # a multiplier position can never lose more than its stake
        self._add(p)
        return {"exit": px, "pnl": p}


# --------------------------------------------------------------------------------- Deriv ---
DERIV_LEGACY_WS = "wss://ws.derivws.com/websockets/v3?app_id={app_id}"
DERIV_OTP_URL = "https://api.derivws.com/trading/v1/options/accounts/{account}/otp"


class DerivBroker:
    """Deriv Multipliers through the API.

    Credentials (Render -> Environment, never in the code):
      DERIV_API_TOKEN   a personal access/API token with the 'trade' scope (Deriv -> account settings -> API token)
      DERIV_APP_ID      your registered app id (developers.deriv.com)
      DERIV_ACCOUNT_ID  optional: the options account id for Deriv's new API; without it the legacy
                        API is used (authorize with the token). Use a DEMO account first.
    """
    name = "deriv"
    live = True

    def __init__(self):
        if not config.DERIV_API_TOKEN:
            raise BrokerError("DERIV_API_TOKEN is not set")
        self._lock = threading.Lock()
        self._ws = None
        self._req = 0
        self._mult_cache: dict[str, list[int]] = {}
        self.currency = "USD"

    # ---- connection -----------------------------------------------------------------------
    def _connect(self):
        import websocket
        if config.DERIV_ACCOUNT_ID:     # Deriv's new API: one-time-password websocket URL
            import requests
            r = requests.post(DERIV_OTP_URL.format(account=config.DERIV_ACCOUNT_ID), timeout=15,
                              headers={"Authorization": f"Bearer {config.DERIV_API_TOKEN}",
                                       "Deriv-App-ID": str(config.DERIV_APP_ID)})
            r.raise_for_status()
            url = r.json()["data"]["url"]
            ws = websocket.create_connection(url, timeout=20)
        else:                           # legacy API: authorize with the token
            ws = websocket.create_connection(DERIV_LEGACY_WS.format(app_id=config.DERIV_APP_ID), timeout=20)
            ws.send(json.dumps({"authorize": config.DERIV_API_TOKEN, "req_id": 1}))
            msg = json.loads(ws.recv())
            if "error" in msg:
                raise BrokerError("Deriv login failed: " + msg["error"].get("message", ""))
            self.currency = msg.get("authorize", {}).get("currency") or "USD"
        self._ws = ws

    def _call(self, payload: dict, timeout: float = 20) -> dict:
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._ws is None:
                        self._connect()
                    self._req += 1
                    rid = self._req
                    self._ws.send(json.dumps({**payload, "req_id": rid}))
                    end = time.time() + timeout
                    while time.time() < end:
                        msg = json.loads(self._ws.recv())
                        if msg.get("req_id") == rid:
                            if "error" in msg:
                                raise BrokerError(msg["error"].get("message", "Deriv error"))
                            return msg
                    raise BrokerError("Deriv did not answer in time")
                except BrokerError:
                    raise
                except Exception as e:          # dropped connection: reconnect once
                    log.warning("Deriv connection problem (%s), reconnecting", e)
                    try:
                        self._ws.close()
                    except Exception:
                        pass
                    self._ws = None
                    if attempt == 2:
                        raise BrokerError(f"Deriv unreachable: {e}")
        raise BrokerError("Deriv call failed")

    # ---- account & contract info ----------------------------------------------------------
    def balance(self) -> float:
        m = self._call({"balance": 1})
        b = m.get("balance", {})
        self.currency = b.get("currency") or self.currency
        return float(b.get("balance", 0))

    def price(self, symbol: str) -> float:
        return market.last_price(symbol)

    def multipliers(self, symbol: str) -> list[int]:
        code = resolve(symbol).deriv or symbol
        if code not in self._mult_cache:
            try:
                m = self._call({"contracts_for": code, "currency": self.currency})
                ms = set()
                for c in m.get("contracts_for", {}).get("available", []):
                    if c.get("contract_type") in ("MULTUP", "MULTDOWN"):
                        ms.update(int(x) for x in c.get("multiplier_range", []))
                self._mult_cache[code] = sorted(ms) or DEFAULT_MULTIPLIERS.get(resolve(symbol).asset_class, [10, 20])
            except BrokerError as e:
                log.warning("multipliers for %s: %s", code, e)
                self._mult_cache[code] = DEFAULT_MULTIPLIERS.get(resolve(symbol).asset_class, [10, 20])
        return self._mult_cache[code]

    def min_stake(self, symbol: str) -> float:
        return float(config.DERIV_MIN_STAKE)

    def cost_fraction(self, symbol: str) -> float:
        return COST_FRACTION.get(resolve(symbol).asset_class, 0.0003)

    # ---- trading --------------------------------------------------------------------------
    def open(self, symbol: str, direction: int, size, tp_price: float, sl_price: float) -> dict:
        code = resolve(symbol).deriv or symbol
        prop = self._call({
            "proposal": 1, "amount": size.stake, "basis": "stake", "currency": self.currency,
            "contract_type": "MULTUP" if direction > 0 else "MULTDOWN", "symbol": code,
            "multiplier": size.multiplier,
            # protective orders live on Deriv's side as well (in money), in case the bot is offline
            "limit_order": {"take_profit": round(max(size.tp_usd, 0.1), 2),
                            "stop_loss": round(max(size.sl_usd, 0.1), 2)},
        })
        pid = prop["proposal"]["id"]
        buy = self._call({"buy": pid, "price": size.stake})["buy"]
        spot = None
        try:
            poc = self._call({"proposal_open_contract": 1, "contract_id": buy["contract_id"]})
            spot = float(poc["proposal_open_contract"].get("entry_spot") or 0) or None
        except BrokerError:
            pass
        return {"ref": str(buy["contract_id"]), "entry": spot or self.price(symbol)}

    def mark(self, pos: dict) -> dict:
        poc = self._call({"proposal_open_contract": 1, "contract_id": int(pos["broker_ref"])})["proposal_open_contract"]
        closed = bool(poc.get("is_sold")) or poc.get("status") in ("sold", "won", "lost")
        return {"price": float(poc.get("current_spot") or 0), "pnl": float(poc.get("profit") or 0),
                "closed": closed, "exit": float(poc.get("exit_tick") or poc.get("current_spot") or 0)}

    def close(self, ref: str, pos: dict) -> dict:
        sold = self._call({"sell": int(ref), "price": 0})["sell"]
        st = self.mark(pos)
        return {"exit": st["exit"] or st["price"], "pnl": float(st["pnl"]),
                "sold_for": float(sold.get("sold_for", 0))}


class MT5Broker:
    """An MT5 account (any broker) through MetaApi - the owner's bot and copy trading.

    Credentials (Render -> Environment): METAAPI_TOKEN and METAAPI_ACCOUNT_ID (the account added at
    app.metaapi.cloud with the MASTER password so it can trade). Use a demo account first.

    Sizing: the bot works out the money it may lose at the stop (size.sl_usd); here that becomes lots,
    using the broker's own tick value: lots = money_at_risk / (stop_distance / tick_size x loss_per_tick).
    Stop loss and take profit are placed on MT5's side, so they work even if PipsTribe is offline."""
    name = "mt5"
    live = True

    def __init__(self, account_id: str | None = None):
        from .. import metaapi
        if not metaapi.enabled() or not (account_id or config.METAAPI_ACCOUNT_ID):
            raise BrokerError("MetaApi isn't set up: add METAAPI_TOKEN and METAAPI_ACCOUNT_ID in Render")
        self.api = metaapi
        self.acc = account_id or config.METAAPI_ACCOUNT_ID
        self.currency = "USD"
        self._syms: list[str] | None = None
        self._map: dict[str, str] = {}
        self._spec: dict[str, dict] = {}

    def _do(self, fn, *a):
        try:
            return fn(self.acc, *a)
        except self.api.MetaApiError as e:
            raise BrokerError(f"MT5: {e}")

    # ---- symbols ---------------------------------------------------------------------------
    def symbol(self, symbol: str) -> str:
        """PipsTribe's name (XAUUSD) -> this broker's name (XAUUSD, XAUUSDm, XAUUSD.raw, GOLD...)."""
        base = resolve(symbol).name
        if base in self._map:
            return self._map[base]
        if self._syms is None:
            self._syms = [x if isinstance(x, str) else x.get("symbol", "") for x in self._do(self.api.symbols)]
        names = set(self._syms)
        alias = {"XAUUSD": ["GOLD"], "XAGUSD": ["SILVER"], "BTCUSD": ["BTCUSDT", "BITCOIN"], "ETHUSD": ["ETHUSDT"]}
        options = [base + config.MT5_SYMBOL_SUFFIX] if config.MT5_SYMBOL_SUFFIX else []
        options += [base] + [n for n in sorted(names, key=len) if n.upper().startswith(base) and len(n) <= len(base) + 5]
        options += alias.get(base, [])
        for o in options:
            if o in names:
                self._map[base] = o
                return o
        raise BrokerError(f"{base} isn't available on this MT5 account")

    def spec(self, sym: str) -> dict:
        if sym not in self._spec:
            self._spec[sym] = self._do(self.api.specification, sym) or {}
        return self._spec[sym]

    # ---- account & prices -----------------------------------------------------------------
    def balance(self) -> float:
        info = self._do(self.api.account_information)
        self.currency = info.get("currency") or self.currency
        return float(info.get("balance") or 0)

    def quote(self, symbol: str) -> dict:
        return self._do(self.api.current_price, self.symbol(symbol))

    def price(self, symbol: str) -> float:
        q = self.quote(symbol)
        return (float(q["bid"]) + float(q["ask"])) / 2

    def multipliers(self, symbol: str) -> list[int]:
        return [1]                      # MT5 uses lots, not multipliers: sizing is done in lots_for()

    def min_stake(self, symbol: str) -> float:
        return 0.0

    def cost_fraction(self, symbol: str) -> float:
        try:
            q = self.quote(symbol)
            mid = (float(q["bid"]) + float(q["ask"])) / 2
            return max((float(q["ask"]) - float(q["bid"])) / mid, 0.00002)
        except Exception:
            return COST_FRACTION.get(resolve(symbol).asset_class, 0.0003)

    def lots_for(self, symbol: str, entry: float, sl_price: float, risk_money: float) -> tuple[float, float]:
        """(lots, money actually at risk). Rounds DOWN to the broker's lot step; uses the minimum lot only if
        it risks at most 1.5x the planned amount."""
        sym = self.symbol(symbol)
        sp, q = self.spec(sym), self.quote(symbol)
        tick = float(sp.get("tickSize") or 0) or 10 ** -int(sp.get("digits") or 5)
        per_tick = float(q.get("lossTickValue") or q.get("profitTickValue") or 0)
        if per_tick <= 0:
            raise BrokerError(f"{sym}: the broker didn't give a tick value")
        loss_per_lot = abs(entry - sl_price) / tick * per_tick
        if loss_per_lot <= 0:
            raise BrokerError("stop loss is at the entry price")
        step = float(sp.get("volumeStep") or 0.01)
        vmin, vmax = float(sp.get("minVolume") or step), float(sp.get("maxVolume") or 100)
        lots = int(risk_money / loss_per_lot / step + 1e-9) * step
        if lots < vmin:
            if vmin * loss_per_lot <= risk_money * 1.5:
                lots = vmin
            else:
                raise BrokerError(f"{sym}: the minimum {vmin} lot would risk {vmin * loss_per_lot:.2f}, "
                                  f"more than the planned {risk_money:.2f}")
        lots = round(min(lots, vmax), 8)
        return lots, round(lots * loss_per_lot, 2)

    # ---- trading --------------------------------------------------------------------------
    def open(self, symbol: str, direction: int, size, tp_price: float, sl_price: float) -> dict:
        sym = self.symbol(symbol)
        q = self.quote(symbol)
        entry = float(q["ask"] if direction > 0 else q["bid"])
        lots, risk = self.lots_for(symbol, entry, sl_price, float(size.sl_usd))
        digits = int(self.spec(sym).get("digits") or 5)
        r = self._do(self.api.trade, {"actionType": "ORDER_TYPE_BUY" if direction > 0 else "ORDER_TYPE_SELL",
                                      "symbol": sym, "volume": lots, "stopLoss": round(sl_price, digits),
                                      "takeProfit": round(tp_price, digits), "comment": "PipsTribe"})
        pid = str(r.get("positionId") or r.get("orderId"))
        fill = entry
        for _ in range(3):              # read the real fill price
            p = self._do(self.api.position, pid)
            if p:
                fill = float(p.get("openPrice") or entry)
                break
            time.sleep(1)
        return {"ref": pid, "entry": fill, "volume": lots, "risk": risk}

    def _closed(self, ref: str) -> dict:
        deals = self._do(self.api.deals_for_position, ref) or []
        pnl = sum(float(d.get("profit") or 0) + float(d.get("swap") or 0) + float(d.get("commission") or 0) for d in deals)
        outs = [d for d in deals if d.get("entryType") in ("DEAL_ENTRY_OUT", "DEAL_ENTRY_INOUT", "DEAL_ENTRY_OUT_BY")]
        exit_px = float(outs[-1].get("price") or 0) if outs else 0.0
        return {"pnl": pnl, "exit": exit_px}

    def mark(self, pos: dict) -> dict:
        p = self._do(self.api.position, pos["broker_ref"])
        if not p:                       # gone from open positions: closed on MT5 (stop, target or by hand)
            c = self._closed(pos["broker_ref"])
            return {"price": c["exit"], "pnl": c["pnl"], "closed": True, "exit": c["exit"]}
        pnl = float(p.get("profit") or 0) + float(p.get("swap") or 0) + float(p.get("commission") or 0)
        return {"price": float(p.get("currentPrice") or 0), "pnl": pnl, "closed": False, "exit": None}

    def close(self, ref: str, pos: dict) -> dict:
        self._do(self.api.trade, {"actionType": "POSITION_CLOSE_ID", "positionId": str(ref)})
        time.sleep(1)
        c = self._closed(ref)
        return {"exit": c["exit"], "pnl": c["pnl"]}

    def modify_sl(self, ref: str, sl_price: float, tp_price: float | None = None, symbol: str | None = None) -> None:
        """Moves the stop on MT5's side (trailing / breakeven), so it holds even if PipsTribe is offline."""
        digits = int(self.spec(self.symbol(symbol)).get("digits") or 5) if symbol else 5
        body = {"actionType": "POSITION_MODIFY", "positionId": str(ref), "stopLoss": round(sl_price, digits)}
        if tp_price:
            body["takeProfit"] = round(tp_price, digits)
        self._do(self.api.trade, body)

    def test(self) -> dict:
        """Connection check for the Admin page: switches the MetaApi account on if it is off (deploy), waits
        for the broker connection, then reports balance, currency and a few symbol names - no trade."""
        self._do(lambda acc: self.api.wait_connected(acc, timeout=150))
        info = self._do(self.api.account_information)
        self.currency = info.get("currency") or "USD"
        found = {}
        for s in ("XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "BTCUSD"):
            try:
                found[s] = self.symbol(s)
            except BrokerError:
                found[s] = None
        return {"balance": info.get("balance"), "equity": info.get("equity"), "currency": self.currency,
                "broker": info.get("broker"), "server": info.get("server"), "trade_allowed": info.get("tradeAllowed"),
                "symbols": found}


def get(name: str):
    if name == "deriv":
        return DerivBroker()
    if name == "mt5":
        return MT5Broker()
    s = db.kv_get("bot_settings") or {}
    return PaperBroker(float(s.get("paper_start_balance", 100.0)), s.get("currency", "USD"))
