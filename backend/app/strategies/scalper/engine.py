"""Live loop for the Odds Scalper (4 Hz, in-memory books).

The rule strategies run once a second and hold to settlement; this one needs sub-second reaction
and owns its own exits, so it runs separately. It still goes through the shared pieces:
risk engine, paper/live executor, idempotent Order rows, Positions, Trades, execution logs.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
import uuid
from decimal import Decimal

from sqlalchemy import select

from app.database.session import SessionLocal
from app.models import (ExecutionLog, Market, Position, Signal, Strategy, StrategyConfiguration, UserSettings)
from app.portfolio import service as pf
from app.risk.engine import OrderIntent, check
from app.strategies.scalper.core import EntryTracker, ExitTracker, Tick, entry_step, exit_step, multiplier

log = logging.getLogger(__name__)
KEY = "odds_scalper"
HZ = 4
MAX_BOOK_AGE_S = 2.5
QUIET_SKIPS = {"never_qualified"}        # the normal case: not worth a log line per side per round
D = lambda v: Decimal(str(round(float(v), 6)))  # noqa: E731


class ScalperEngine:
    def __init__(self, md, hub, orders):
        self.md, self.hub, self.orders = md, hub, orders
        self.entries: dict[tuple, EntryTracker] = {}
        self.exits: dict[uuid.UUID, ExitTracker] = {}
        self._cfg: tuple[float, list] = (0, [])
        self._round = 0
        self._busy: set = set()
        self._tokens: dict[uuid.UUID, str] = {}          # open position → token id
        self._pos_params: dict[uuid.UUID, dict] = {}     # open position → its strategy params
        self._loaded = False
        self.status = {"last_tick": None, "entries": 0, "exits": 0, "errors": 0, "last_error": None}
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        while not self._stop.is_set():
            await asyncio.sleep(1 / HZ)
            try:
                await self.tick()
            except Exception as e:  # noqa: BLE001
                self.status["errors"] += 1
                self.status["last_error"] = f"{type(e).__name__}: {e}"[:200]
                log.exception("scalper tick failed")

    async def _configs(self) -> list:
        ts, rows = self._cfg
        if time.time() - ts < 3:
            return rows
        async with SessionLocal() as db:
            rows = (await db.execute(
                select(UserSettings, StrategyConfiguration).join(StrategyConfiguration, StrategyConfiguration.user_id == UserSettings.user_id)
                .join(Strategy, Strategy.id == StrategyConfiguration.strategy_id)
                .where(Strategy.key == KEY, StrategyConfiguration.is_current, StrategyConfiguration.enabled,
                       UserSettings.bot_running, UserSettings.emergency_stopped.is_(False)))).all()
        self._cfg = (time.time(), rows)
        return rows

    def _tick_for(self, token: str, now: float, secs_in: float) -> Tick:
        ob = self.md.books.book(token)
        if ob is None or not ob.usable:
            return Tick(now, secs_in, None, None, 0, 0, stale=True)
        s = ob.summary()
        stale = s["age_s"] is not None and s["age_s"] > MAX_BOOK_AGE_S
        bid_size = ob.bids.get(s["bid"], 0.0) if s["bid"] is not None else 0.0
        return Tick(now, secs_in, s["ask"], s["bid"], float(s["ask_depth"] or 0), bid_size, stale=stale)

    async def tick(self) -> None:
        now = time.time()
        ws = int(now) // 300 * 300
        secs_in = now - ws
        self.status["last_tick"] = now
        if ws != self._round:
            self._round, self.entries = ws, {}
        await self._manage_exits(now, secs_in)
        for us, cfg in await self._configs():
            p = cfg.params
            if dt.datetime.fromtimestamp(now, dt.UTC).hour in p.get("skip_hours_utc", []):
                continue
            for asset in p["assets"]:
                m = self.md.registry.current.get(asset)
                if m is None or m.start != ws:
                    continue
                for side in ("UP", "DOWN"):
                    k = (us.user_id, ws, asset, side)
                    tr = self.entries.setdefault(k, EntryTracker(side))
                    if tr.done:
                        continue
                    pp = {**p, "fee_rate": m.fee_rate, "fee_exp": m.fee_exponent}
                    tick = self._tick_for(m.token(side), now, secs_in)
                    out = entry_step(pp, tr, tick)
                    if not out:
                        continue
                    if out[0] == "enter":
                        other = self.entries.get((us.user_id, ws, asset, "DOWN" if side == "UP" else "UP"))
                        if other:
                            other.done = True                  # one position per coin per round
                        if k not in self._busy:
                            self._busy.add(k)
                            asyncio.create_task(self._enter(us, cfg, m, side, pp, out[1], k, tick.ask))
                    elif out[1] not in QUIET_SKIPS:
                        await self._log(us.user_id, "info", "skip", f"[odds_scalper] {asset.upper()} {side}: skipped ({out[1]})")

    async def _log(self, uid, level, cat, msg, **ids) -> None:
        async with SessionLocal() as db:
            db.add(ExecutionLog(user_id=uid, level=level, category=cat, message=msg[:2000], **ids))
            await db.commit()

    # ── entry ───────────────────────────────────────────────────────────
    async def _enter(self, us, cfg, m, side, p, reason, k, signal_ask) -> None:
        try:
            async with SessionLocal() as db:
                us = await db.get(UserSettings, us.user_id)
                current = await db.get(StrategyConfiguration, cfg.id)
                if not us.bot_running or us.emergency_stopped or not current or not current.enabled or not current.is_current:
                    return
                mode, ex = await self.orders.mode_and_executor(db, us)
                dup = (await db.execute(select(Position.id).where(Position.user_id == us.user_id, Position.mode == mode,
                                                                  Position.market_id == m.id))).first()
                if dup:
                    return
                token = m.token(side)
                ob = self.md.books.book(token)
                s = ob.summary() if ob else {}
                ask = s.get("ask")
                if ask is None:
                    return
                limit = round(min(0.99, min(ask, signal_ask) + p["slippage"]), 2)
                intent = OrderIntent("entry", str(m.id), side, p["stake_usd"], ask, s.get("bid"), limit, m.end - time.time(),
                                     book_synced=bool(s.get("synced")), book_age_s=s.get("age_s"), spread=s.get("spread"),
                                     ask_depth=float(s.get("ask_depth") or 0), fee_rate=m.fee_rate, fee_exponent=m.fee_exponent)
                st, _ = await pf.state(db, us.user_id, mode, self.orders._marks(), await self.orders._live_cash(ex))
                r = check(us.risk, st, intent, now=time.time(), emergency_stopped=us.emergency_stopped)
                mkt = await db.get(Market, m.id)
                sig = Signal(user_id=us.user_id, strategy_config_id=cfg.id, strategy_key=KEY, asset=m.asset, market_id=m.id,
                             mode=mode, side=side, secs_in=int(time.time() - m.start), token_price=D(ask),
                             confidence=None, status="accepted", reason=reason, features={"multiplier": multiplier(ask), "code": "ok"})
                db.add(sig)
                await db.flush()
                if not r.ok:
                    await self.orders._blocked(db, us, r.rule, r.message, r.detail, signal_id=sig.id)
                    await db.commit()
                    return
                order = await self.orders._new_order(db, us, mode, mkt, token, side, "BUY", "entry", "FOK", limit,
                                                     p["stake_usd"], f"{sig.id}:entry", signal_id=sig.id)
                if order is None:
                    return
                res = await ex.buy(token, p["stake_usd"], limit, m.fee_rate, m.fee_exponent, "FOK")
                await self.orders._record(db, order, res)
                if res.shares <= 0:
                    db.add(ExecutionLog(user_id=us.user_id, level="warn", category="order", signal_id=sig.id, order_id=order.id,
                                        message=f"[odds_scalper] {m.asset.upper()} {side} entry not filled: {res.error or res.status}"))
                    await db.commit()
                    return
                avg = res.cost / res.shares
                pos = Position(user_id=us.user_id, strategy_config_id=cfg.id, strategy_key=KEY, asset=m.asset, signal_id=sig.id,
                               market_id=m.id, token_id=token, mode=mode, side=side, status="open", shares=D(res.shares),
                               cost_basis=D(res.cost + res.fees), fees=D(res.fees), first_entry_price=D(avg), dca_steps=1,
                               last_buy_at=dt.datetime.now(dt.UTC), window_end=mkt.window_end)
                db.add(pos)
                await db.flush()
                order.position_id, sig.status = pos.id, "executed"
                db.add(ExecutionLog(user_id=us.user_id, level="info", category="fill", signal_id=sig.id, order_id=order.id,
                                    position_id=pos.id, message=f"[odds_scalper] BUY {m.asset.upper()} {side} {res.shares:.2f} sh @ "
                                    f"{avg * 100:.1f}¢ ({multiplier(avg):.2f}x) + ${res.fees:.3f} fee ({mode}): {reason}"))
                await db.commit()
                self.exits[pos.id] = ExitTracker(time.time(), avg, res.shares, res.cost + res.fees, m.fee_rate, m.fee_exponent)
                self._tokens[pos.id], self._pos_params[pos.id] = token, p
                self.status["entries"] += 1
                self.orders.emit({"type": "position", "event": "opened", "mode": mode, "asset": m.asset, "side": side,
                                  "strategy": KEY})
        finally:
            self._busy.discard(k)

    # ── exits ───────────────────────────────────────────────────────────
    async def _manage_exits(self, now: float, secs_in: float) -> None:
        if not self._loaded:
            await self._reload_open()
        for pid, ex in list(self.exits.items()):
            token = self._tokens.get(pid)
            if pid in self._busy or token is None:
                continue
            if now >= (int(ex.entry_t) // 300 + 1) * 300:
                self._forget(pid)
                continue
            out = exit_step(self._pos_params.get(pid) or self._default_params(), ex, self._tick_for(token, now, secs_in))
            if out:
                self._busy.add(pid)
                asyncio.create_task(self._exit(pid, out[1]))

    def _forget(self, pid):
        self.exits.pop(pid, None)
        self._tokens.pop(pid, None)
        self._pos_params.pop(pid, None)

    def _default_params(self) -> dict:
        from app.strategies.catalog import defaults
        return defaults(KEY)

    async def _reload_open(self) -> None:
        """Rebuild exit trackers for open scalper positions (e.g. after a restart)."""
        async with SessionLocal() as db:
            rows = (await db.execute(select(Position, StrategyConfiguration.params, Market.fee_rate, Market.fee_exponent)
                                     .join(StrategyConfiguration, StrategyConfiguration.id == Position.strategy_config_id)
                                     .join(Market, Market.id == Position.market_id)
                                     .where(Position.strategy_key == KEY, Position.status == "open"))).all()
        for pos, params, fr, fe in rows:
            if pos.id not in self.exits:
                self.exits[pos.id] = ExitTracker((pos.last_buy_at or pos.created_at).timestamp(), float(pos.first_entry_price),
                                                 float(pos.shares), float(pos.cost_basis), float(fr), float(fe))
            self._tokens[pos.id], self._pos_params[pos.id] = pos.token_id, params

        self._loaded = True

    async def _exit(self, pid: uuid.UUID, why: str) -> None:
        try:
            async with SessionLocal() as db:
                pos = await db.get(Position, pid)
                if pos is None or pos.status != "open" or (pos.window_end and pos.window_end.timestamp() <= time.time()):
                    self._forget(pid)
                    return
                us = await db.get(UserSettings, pos.user_id)
                mode, ex = await self.orders.mode_and_executor(db, us)
                if mode != pos.mode or us.emergency_stopped:
                    return
                m = await db.get(Market, pos.market_id)
                ob = self.md.books.book(pos.token_id)
                s = ob.summary() if ob else {}
                bid = s.get("bid")
                if bid is None:
                    return
                p = self._pos_params.get(pid) or self._default_params()
                intent = OrderIntent("take_profit", str(m.id), pos.side, 0, s.get("ask"), bid, max(0.01, bid - p["slippage"]), 0,
                                     book_synced=bool(s.get("synced")), book_age_s=s.get("age_s"))
                st, _ = await pf.state(db, us.user_id, mode)
                r = check(us.risk, st, intent, now=time.time(), emergency_stopped=us.emergency_stopped)
                if not r.ok:
                    return                                      # e.g. stale book: try again next tick
                shares = float(pos.shares)
                attempt = int(time.time() * 4)
                order = await self.orders._new_order(db, us, mode, m, pos.token_id, pos.side, "SELL", "scalp_exit", "FAK",
                                                     max(0.01, round(bid - p["slippage"], 2)), shares, f"{pid}:exit:{attempt}",
                                                     position_id=pid)
                if order is None:
                    return
                res = await ex.sell(pos.token_id, shares, max(0.01, bid - p["slippage"]), float(m.fee_rate), float(m.fee_exponent))
                await self.orders._record(db, order, res)
                if res.shares <= 0:
                    await db.commit()
                    return                                       # nothing filled: retry next tick
                frac = res.shares / shares
                part_cost = float(pos.cost_basis) * frac
                pnl = res.cost - res.fees - part_cost
                pos.realized_pnl = D(float(pos.realized_pnl) + pnl)
                pos.shares, pos.cost_basis = D(shares - res.shares), D(float(pos.cost_basis) - part_cost)
                pos.fees = D(float(pos.fees) + res.fees)
                db.add(ExecutionLog(user_id=us.user_id, level="info", category="fill", order_id=order.id, position_id=pid,
                                    message=f"[odds_scalper] SELL {pos.asset.upper()} {pos.side} {res.shares:.2f} sh @ "
                                            f"{res.cost / res.shares * 100:.1f}¢: {why}"))
                if float(pos.shares) <= 1e-6:                    # fully out (partial fills keep the rest open)
                    await self.orders._close(db, pos, "sold", exit_price=res.cost / res.shares)
                    self._forget(pid)
                    self._tokens.pop(pid, None)
                    self._pos_params.pop(pid, None)
                    self.status["exits"] += 1
                    self.orders.emit({"type": "position", "event": "settled", "mode": mode, "asset": pos.asset,
                                      "won": float(pos.realized_pnl) > 0, "pnl": float(pos.realized_pnl)})
                else:
                    self.exits[pid].shares = float(pos.shares)
                    self.exits[pid].cost = float(pos.cost_basis)
                await db.commit()
        finally:
            self._busy.discard(pid)
