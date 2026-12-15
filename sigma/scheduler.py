"""Background loops: scan the watchlist at every candle close, and resolve
open paper trades. Runs inside the server process."""
from __future__ import annotations

import logging
import threading
import time

from . import config, engine, paper
from .symbols import tf_seconds

log = logging.getLogger("sigma.scheduler")
state = {"last_scan": {}, "last_monitor": None, "errors": [], "running": False, "scanning": None}


def _err(msg: str) -> None:
    log.warning(msg)
    state["errors"] = (state["errors"] + [{"t": time.time(), "msg": msg}])[-50:]


def scan(tf: str, symbols: list[str] | None = None) -> list[dict]:
    from . import watchlist
    out = []
    for s in symbols or watchlist.get()["symbols"]:
        state["scanning"] = f"{s} {tf}"
        try:
            if engine.is_closed_now(s):
                continue                 # official hours say shut: no data calls wasted
            r = engine.analyze(s, tf, source="live")
            out.append(r)
            if r.get("is_signal"):
                from . import alerts
                alerts.enqueue(r)        # deep check runs in the background queue
        except Exception as e:
            _err(f"scan {s} {tf}: {e}")
        time.sleep(0.05)                 # give the app a turn between markets
    state["scanning"] = None
    state["last_scan"][tf] = time.time()
    return out


def _scanner() -> None:
    from . import watchlist
    done: dict[str, int] = {}
    while state["running"]:
        now = time.time()
        try:
            w = watchlist.get()
        except Exception as e:
            _err(f"watchlist: {e}")
            time.sleep(30)
            continue
        if not w["enabled"]:          # background scanning switched off by you
            time.sleep(30)
            continue
        for tf in w["timeframes"]:
            secs = tf_seconds(tf)
            bar = int(now // secs)
            # wait 20 s after the close so providers have the final candle
            if done.get(tf) != bar and now - bar * secs >= 20:
                if tf in done:  # skip the partial period at start-up
                    scan(tf)
                done[tf] = bar
        time.sleep(5)


def _sessions() -> None:
    from . import sessions
    while state["running"]:
        try:
            for name in sessions.due():
                state["scanning"] = f"{name} session open"
                r = sessions.scan(name)
                log.info("%s open scan: %d opportunities", name, r["opportunities"])
        except Exception as e:
            _err(f"session scan: {e}")
        state["scanning"] = None
        time.sleep(30)


def _monitor() -> None:
    while state["running"]:
        try:
            closed = paper.monitor_once()
            if closed:
                log.info("resolved %d paper trades", len(closed))
            from . import journal
            journal.grade_pending()
            try:
                if time.time() - state.get("lessons_at", 0) > 600:     # missing lessons: a few every 10 minutes
                    state["lessons_at"] = time.time()
                    paper.backfill_lessons()
            except Exception as e:
                _err(f"lessons: {e}")
            try:
                from . import ideas
                done = ideas.grade_once()
                if done:
                    log.info("graded %d community ideas", len(done))
            except Exception as e:
                _err(f"ideas: {e}")
            try:
                from . import referrals
                n = referrals.maybe_run()
                if n:
                    log.info("referrals: %d rewarded", n)
            except Exception as e:
                _err(f"referrals: {e}")
            try:
                from . import pricealerts
                n = pricealerts.maybe_run()
                if n:
                    log.info("price alerts: %d triggered", n)
            except Exception as e:
                _err(f"price alerts: {e}")
            try:
                from . import planwatch
                n = planwatch.maybe_run()
                if n:
                    log.info("plan watch: %d warnings", n)
            except Exception as e:
                _err(f"plan watch: {e}")
            try:
                from . import practice
                n = practice.monitor_once()
                if n:
                    log.info("closed %d practice trades", n)
            except Exception as e:
                _err(f"practice: {e}")
            try:
                from . import live_accounts
                live_accounts.sync_due()
            except Exception as e:
                _err(f"live accounts: {e}")
            try:
                from . import outlook
                outlook.check()
            except Exception as e:
                _err(f"outlook: {e}")
            try:
                from . import weekend
                weekend.check()
            except Exception as e:
                _err(f"weekend: {e}")
            if time.time() - state.get("last_prune", 0) > 6 * 3600:
                from . import db
                state["last_prune"] = time.time()
                state["db"] = db.prune()
        except Exception as e:
            _err(f"monitor: {e}")
        state["last_monitor"] = time.time()
        time.sleep(config.MONITOR_SECONDS)


def start() -> None:
    if state["running"]:
        return
    state["running"] = True
    threading.Thread(target=_monitor, daemon=True, name="monitor").start()
    try:
        from .autobot import bot
        bot.resume_if_running()
        from . import copytrade
        copytrade.resume_if_running()
    except Exception as e:
        _err(f"bot resume: {e}")
    def setup():
        try:
            from . import watchlist
            if watchlist.apply_default_setup_once():
                log.info("watchlist set to every JPY/USD/EUR/GBP pair plus gold and silver, all timeframes")
        except Exception as e:
            _err(f"default watchlist: {e}")
    threading.Thread(target=setup, daemon=True, name="setup").start()
    if config.AUTO_SCAN:
        threading.Thread(target=_scanner, daemon=True, name="scanner").start()
        threading.Thread(target=_sessions, daemon=True, name="sessions").start()


def stop() -> None:
    state["running"] = False
