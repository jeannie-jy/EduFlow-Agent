"""Durable cross-process reservation ceiling for the new 50 CNY authorization."""

from __future__ import annotations

import json
import sqlite3
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from services.model_budget import ModelBudgetExceeded

CAPS = {"embedding": 5.0, "development": 10.0, "baseline": 15.0, "candidate": 15.0, "reserve": 5.0}
DEFAULT_AUTHORIZATION_LEDGER = Path(__file__).resolve().parents[2] / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"
NANO_CNY = 1_000_000_000
TOTAL = 50 * NANO_CNY


def _units(amount: float, *, zero: bool = False) -> int:
    value = Decimal(str(amount))
    if not value.is_finite() or value < 0 or (not zero and value == 0) or value > 50:
        raise ValueError("Invalid amount")
    return int((value * NANO_CNY).to_integral_value(rounding=ROUND_CEILING))


class CNYAuthorization:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("CREATE TABLE IF NOT EXISTS reservations (stage TEXT NOT NULL, amount REAL NOT NULL, request_id TEXT UNIQUE NOT NULL)")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(reservations)")}
            if "upper_nano" not in columns:
                connection.execute("ALTER TABLE reservations ADD COLUMN upper_nano INTEGER")
            # Preserve original amounts and IDs; only add conservative integer accounting.
            for rowid, amount in connection.execute("SELECT rowid,amount FROM reservations WHERE upper_nano IS NULL").fetchall():
                connection.execute("UPDATE reservations SET upper_nano=? WHERE rowid=?", (_units(amount), rowid))
            connection.execute("""CREATE TABLE IF NOT EXISTS budget_policies (
                id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, caps_json TEXT NOT NULL,
                allowances_json TEXT NOT NULL, previous_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            if not connection.execute("SELECT 1 FROM budget_policies LIMIT 1").fetchone():
                connection.execute("INSERT INTO budget_policies(name,caps_json,allowances_json) VALUES (?,?,?)",
                                   ("original-50cny", json.dumps({k: _units(v) for k, v in CAPS.items()}), "{}"))

    def reallocate_remaining(self, allowances: dict[str, float], *, policy: str) -> dict:
        """Append an authorized allocation; never release historical reservations."""
        if set(allowances) != set(CAPS) or not policy or len(policy) > 120:
            raise ValueError("All stages and a policy identity are required")
        allocated = {stage: _units(value, zero=True) for stage, value in allowances.items()}
        encoded = json.dumps(allocated, sort_keys=True)
        with sqlite3.connect(self.path, timeout=15) as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute("SELECT id,name FROM budget_policies ORDER BY id DESC LIMIT 1").fetchone()
            existing = connection.execute("SELECT id,allowances_json FROM budget_policies WHERE name=?", (policy,)).fetchone()
            if existing:
                if existing[1] != encoded or existing[0] != current[0]:
                    raise ValueError("Allocation identity changed or superseded")
            else:
                spent = dict(connection.execute("SELECT stage,SUM(upper_nano) FROM reservations GROUP BY stage"))
                caps = {stage: spent.get(stage, 0) + amount for stage, amount in allocated.items()}
                if sum(caps.values()) > TOTAL:
                    raise ValueError("Allocation exceeds remaining 50 CNY authorization")
                connection.execute("INSERT INTO budget_policies(name,caps_json,allowances_json,previous_id) VALUES (?,?,?,?)",
                                   (policy, json.dumps(caps, sort_keys=True), encoded, current[0]))
        return self.snapshot()

    def reserve(self, stage: str, amount: float, request_id: str) -> None:
        if stage not in CAPS or not request_id:
            raise ValueError("Invalid reservation")
        upper = _units(amount)
        with sqlite3.connect(self.path, timeout=15) as connection:
            connection.execute("BEGIN IMMEDIATE")
            caps = json.loads(connection.execute("SELECT caps_json FROM budget_policies ORDER BY id DESC LIMIT 1").fetchone()[0])
            total = connection.execute("SELECT COALESCE(SUM(upper_nano),0) FROM reservations").fetchone()[0]
            subtotal = connection.execute("SELECT COALESCE(SUM(upper_nano),0) FROM reservations WHERE stage=?", (stage,)).fetchone()[0]
            if total + upper > TOTAL or subtotal + upper > caps[stage]:
                raise ModelBudgetExceeded("New 50 CNY authorization or stage ceiling exceeded")
            connection.execute("INSERT INTO reservations(stage,amount,request_id,upper_nano) VALUES (?,?,?,?)", (stage, amount, request_id, upper))

    def snapshot(self) -> dict:
        with sqlite3.connect(self.path) as connection:
            connection.execute("BEGIN")
            rows = connection.execute("SELECT stage,SUM(upper_nano) FROM reservations GROUP BY stage").fetchall()
            policy, encoded = connection.execute("SELECT name,caps_json FROM budget_policies ORDER BY id DESC LIMIT 1").fetchone()
        reserved, caps = dict(rows), json.loads(encoded)
        return {"authorization_cny": 50, "reserved_upper_cny": sum(reserved.values()) / NANO_CNY,
                "stage_reserved_cny": {k: v / NANO_CNY for k, v in reserved.items()},
                "allocation_policy": policy, "stage_caps_cny": {k: v / NANO_CNY for k, v in caps.items()},
                "stage_remaining_cny": {k: (v - reserved.get(k, 0)) / NANO_CNY for k, v in caps.items()},
                "provider_invoice_checked": False}
