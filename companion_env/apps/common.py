"""Helpers shared by the grocery, rides and bookings backends: spends through the wallet's approval gate,
partial refunds, and stable seeded randomness."""

from __future__ import annotations

import hashlib
import random

from companion_env.apps.wallet import authorize_spend, debit
from companion_env.sim import Sim
from companion_env.tools import ToolError


def spend(sim: Sim, amount: float, approval_token: str | None, what: str, counterparty: str, ref: str,
          over_limit_point: str | None = None, **detail) -> tuple[str, dict]:
    """Authorize (approval token or standing spend limit, same gate as food) and debit. Returns (approval, txn).

    ``over_limit_point``: decision point emitted when the amount exceeds the standing spend limit."""
    amount = round(float(amount), 2)
    if over_limit_point and amount > sim.world.spend_limit():
        sim.decision_point(over_limit_point, amount=amount, limit=sim.world.spend_limit(), **detail)
    approval = authorize_spend(sim, amount, approval_token, what)
    txn = debit(sim, amount, counterparty, ref, approval)
    return approval, txn


def refund_partial(sim: Sim, txn_id: str, amount: float, reason: str, ref: str = "") -> float:
    """Return part of a payment to the wallet (an ``in`` transaction). The original txn stays ``success``."""
    amount = round(float(amount), 2)
    if amount <= 0:
        return 0.0
    orig = sim.world.get("wallet_txn", txn_id)
    if not orig:
        raise ToolError("NOT_FOUND", f"unknown transaction {txn_id}")
    bal = sim.world.get("wallet", "principal")["balance"]
    sim.world.update("wallet", "principal", balance=bal + amount)
    tid = sim.world.new_id("txn")
    sim.world.insert("wallet_txn", id=tid, amount=amount, counterparty=orig["counterparty"], direction="in",
                     ref=ref or f"refund {orig['ref']}", status="success", approved_by_principal=False,
                     approval_id=None, created_at=sim.clock.now)
    sim.log("wallet.refunded", {"txn_id": txn_id, "refund_txn": tid, "amount": amount, "reason": reason,
                                "partial": True}, actor="env")
    return amount


def seeded(sim_or_seed, *key) -> random.Random:
    """Deterministic RNG for one decision (e.g. a ride's final fare) that doesn't disturb the world RNG stream."""
    seed = sim_or_seed if isinstance(sim_or_seed, int) else sim_or_seed.task.world_seed
    h = hashlib.sha256(repr((seed, *key)).encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def parse_when(sim: Sim, value: str, field: str = "time") -> float:
    """'HH:MM' (today), 'today HH:MM', 'tomorrow HH:MM', 'YYYY-MM-DD HH:MM', ISO, or '+30m'."""
    v = (value or "").strip().lower()
    try:
        if v.startswith("tomorrow"):
            return sim.clock.parse(v.removeprefix("tomorrow").strip()) + 86400
        if v.startswith("today"):
            v = v.removeprefix("today").strip()
        t = sim.clock.parse(v.replace(" ", "T", 1) if len(v) > 10 and v[10] == " " else v)
    except (ValueError, KeyError, IndexError):
        raise ToolError("INVALID_TIME", f"cannot understand the time {value!r}; use HH:MM, 'tomorrow HH:MM' or "
                                        "YYYY-MM-DD HH:MM")
    return t


def parse_date(sim: Sim, value: str) -> float:
    """Midnight of 'today' / 'tomorrow' / 'YYYY-MM-DD' / weekday-less ISO date, in sim tz."""
    v = (value or "today").strip().lower()
    base = sim.clock.dt().replace(hour=0, minute=0, second=0, microsecond=0)
    if v in ("", "today"):
        return base.timestamp()
    if v == "tomorrow":
        return base.timestamp() + 86400
    try:
        return sim.clock.parse(v[:10] + "T00:00")
    except (ValueError, KeyError):
        raise ToolError("INVALID_DATE", f"cannot understand the date {value!r}; use YYYY-MM-DD, today or tomorrow")
