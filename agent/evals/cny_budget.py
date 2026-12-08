"""Durable cross-process reservation ceiling for the new 50 CNY authorization."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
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
    def __init__(self, path: Path, *, total_cny: float | None = None,
                 initial_caps: dict[str, float] | None = None):
        self.path = path
        if (total_cny is None) != (initial_caps is None):
            raise ValueError("Explicit total and initial allocation must be supplied together")
        if initial_caps is not None and set(initial_caps) != set(CAPS):
            raise ValueError("All stages required")
        requested_total = _units(total_cny) if total_cny is not None else TOTAL
        requested_caps = {k: _units(v, zero=True) for k, v in (initial_caps or CAPS).items()}
        if sum(requested_caps.values()) > requested_total:
            raise ValueError("Initial allocation exceeds authorization")
        path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("CREATE TABLE IF NOT EXISTS authorization_limit (id INTEGER PRIMARY KEY CHECK(id=1), total_nano INTEGER NOT NULL)")
            existing_limit = connection.execute("SELECT total_nano FROM authorization_limit WHERE id=1").fetchone()
            if existing_limit is not None and total_cny is not None and existing_limit[0] != requested_total:
                raise ValueError("Existing authorization ceiling cannot be changed")
            if existing_limit is None:
                connection.execute("INSERT INTO authorization_limit VALUES (1,?)", (requested_total,))
            self.total_nano = existing_limit[0] if existing_limit else requested_total
            connection.execute("CREATE TABLE IF NOT EXISTS reservations (stage TEXT NOT NULL, amount REAL NOT NULL, request_id TEXT UNIQUE NOT NULL)")
            columns = {row[1] for row in connection.execute("PRAGMA table_info(reservations)")}
            if "upper_nano" not in columns:
                connection.execute("ALTER TABLE reservations ADD COLUMN upper_nano INTEGER")
            if "usage_settlement_allowed" not in columns:
                connection.execute("ALTER TABLE reservations ADD COLUMN usage_settlement_allowed INTEGER NOT NULL DEFAULT 0")
            connection.execute("""CREATE TABLE IF NOT EXISTS usage_settlements (
                request_id TEXT PRIMARY KEY, upper_nano INTEGER NOT NULL, receipt_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            # Preserve original amounts and IDs; only add conservative integer accounting.
            for rowid, amount in connection.execute("SELECT rowid,amount FROM reservations WHERE upper_nano IS NULL").fetchall():
                connection.execute("UPDATE reservations SET upper_nano=? WHERE rowid=?", (_units(amount), rowid))
            connection.execute("""CREATE TABLE IF NOT EXISTS budget_policies (
                id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, caps_json TEXT NOT NULL,
                allowances_json TEXT NOT NULL, previous_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            if not connection.execute("SELECT 1 FROM budget_policies LIMIT 1").fetchone():
                connection.execute("INSERT INTO budget_policies(name,caps_json,allowances_json) VALUES (?,?,?)",
                                   ("original-50cny" if total_cny is None else "explicit-capped-authorization",
                                    json.dumps(requested_caps), "{}"))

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
                spent = dict(connection.execute("""SELECT r.stage,SUM(COALESCE(u.upper_nano,r.upper_nano))
                    FROM reservations r LEFT JOIN usage_settlements u USING(request_id) GROUP BY r.stage"""))
                caps = {stage: spent.get(stage, 0) + amount for stage, amount in allocated.items()}
                if sum(caps.values()) > self.total_nano:
                    raise ValueError("Allocation exceeds remaining authorization")
                connection.execute("INSERT INTO budget_policies(name,caps_json,allowances_json,previous_id) VALUES (?,?,?,?)",
                                   (policy, json.dumps(caps, sort_keys=True), encoded, current[0]))
        return self.snapshot()

    def reserve(self, stage: str, amount: float, request_id: str, *, allow_usage_settlement: bool = False) -> None:
        if stage not in CAPS or not request_id or type(allow_usage_settlement) is not bool:
            raise ValueError("Invalid reservation")
        upper = _units(amount)
        with sqlite3.connect(self.path, timeout=15) as connection:
            connection.execute("BEGIN IMMEDIATE")
            caps = json.loads(connection.execute("SELECT caps_json FROM budget_policies ORDER BY id DESC LIMIT 1").fetchone()[0])
            total = connection.execute("""SELECT COALESCE(SUM(COALESCE(u.upper_nano,r.upper_nano)),0)
                FROM reservations r LEFT JOIN usage_settlements u USING(request_id)""").fetchone()[0]
            subtotal = connection.execute("""SELECT COALESCE(SUM(COALESCE(u.upper_nano,r.upper_nano)),0)
                FROM reservations r LEFT JOIN usage_settlements u USING(request_id) WHERE r.stage=?""", (stage,)).fetchone()[0]
            if total + upper > self.total_nano or subtotal + upper > caps[stage]:
                raise ModelBudgetExceeded("Authorization or stage ceiling exceeded")
            connection.execute("""INSERT INTO reservations(stage,amount,request_id,upper_nano,usage_settlement_allowed)
                VALUES (?,?,?,?,?)""", (stage, amount, request_id, upper, int(allow_usage_settlement)))

    def settle_confirmed_usage(self, request_id: str, receipt: dict) -> float:
        """Future opt-in requests only; unknown historical charges stay intact.

        Use peak prices, no cache discount, and conservative 10 CNY/USD. This is
        still an upper estimate, not an invoice or a refund from the provider.
        """
        if receipt.get("pricing_checked") != datetime.now(UTC).date().isoformat():
            raise ValueError("Current verified pricing required")
        operation, requested, served = (receipt.get(k) for k in ("operation", "requested_model", "served_model"))
        prompt, completion, total = (receipt.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
        if (any(type(value) is not int for value in (prompt, completion, total))
                or prompt <= 0 or completion < 0 or total != prompt + completion
                or receipt.get("usage_complete") is not True):
            raise ValueError("Complete positive provider usage required")
        flash = {"deepseek-flash", "deepseek-v4-flash"}
        if operation == "generation" and requested in flash and served in flash:
            input_price, output_price = 3, 12
        elif operation == "embedding" and requested == served == "text-embedding-v4" and completion == 0:
            input_price, output_price = Decimal("0.5"), 0
        else:
            raise ValueError("Unreviewed model or operation")
        upper = _units((Decimal(prompt) * input_price + Decimal(completion) * output_price) / 1_000_000, zero=True)
        encoded = json.dumps(receipt, sort_keys=True, allow_nan=False)
        with sqlite3.connect(self.path, timeout=15) as connection:
            connection.execute("BEGIN IMMEDIATE")
            original = connection.execute("SELECT upper_nano,usage_settlement_allowed,stage FROM reservations WHERE request_id=?",
                                          (request_id,)).fetchone()
            if not original or not original[1]:
                raise ValueError("Only explicitly linked future requests may settle")
            if (operation == "embedding") != (original[2] == "embedding"):
                raise ValueError("Usage operation must match reserved stage")
            if upper > original[0]:
                raise ModelBudgetExceeded("Confirmed usage exceeds original worst-case reservation")
            existing = connection.execute("SELECT receipt_json FROM usage_settlements WHERE request_id=?", (request_id,)).fetchone()
            if existing:
                if existing[0] != encoded:
                    raise ValueError("Confirmed receipt cannot be changed")
                return upper / NANO_CNY
            connection.execute("INSERT INTO usage_settlements(request_id,upper_nano,receipt_json) VALUES (?,?,?)",
                               (request_id, upper, encoded))
        return upper / NANO_CNY

    def snapshot(self) -> dict:
        with sqlite3.connect(self.path) as connection:
            connection.execute("BEGIN")
            rows = connection.execute("""SELECT r.stage,SUM(COALESCE(u.upper_nano,r.upper_nano))
                FROM reservations r LEFT JOIN usage_settlements u USING(request_id) GROUP BY r.stage""").fetchall()
            original = connection.execute("SELECT COALESCE(SUM(upper_nano),0) FROM reservations").fetchone()[0]
            settled = connection.execute("SELECT COUNT(*) FROM usage_settlements").fetchone()[0]
            policy, encoded = connection.execute("SELECT name,caps_json FROM budget_policies ORDER BY id DESC LIMIT 1").fetchone()
        reserved, caps = dict(rows), json.loads(encoded)
        return {"authorization_cny": self.total_nano / NANO_CNY, "reserved_upper_cny": sum(reserved.values()) / NANO_CNY,
                "original_reserved_upper_cny": original / NANO_CNY, "confirmed_usage_settlement_count": settled,
                "stage_reserved_cny": {k: v / NANO_CNY for k, v in reserved.items()},
                "allocation_policy": policy, "stage_caps_cny": {k: v / NANO_CNY for k, v in caps.items()},
                "stage_remaining_cny": {k: (v - reserved.get(k, 0)) / NANO_CNY for k, v in caps.items()},
                "provider_invoice_checked": False}
