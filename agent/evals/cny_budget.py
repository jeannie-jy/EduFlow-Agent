"""Durable cross-process reservation ceiling for the new 50 CNY authorization."""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path

CAPS = {"embedding": 5.0, "development": 10.0, "baseline": 15.0, "candidate": 15.0, "reserve": 5.0}
DEFAULT_AUTHORIZATION_LEDGER = Path(__file__).resolve().parents[2] / "tmp/rag-teaching-20261012/authorization-50cny.sqlite3"


class CNYAuthorization:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(path) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS reservations (stage TEXT NOT NULL, amount REAL NOT NULL, request_id TEXT UNIQUE NOT NULL)")

    def reserve(self, stage: str, amount: float, request_id: str) -> None:
        if stage not in CAPS or not math.isfinite(amount) or amount <= 0 or not request_id:
            raise ValueError("Invalid reservation")
        with sqlite3.connect(self.path, timeout=15) as connection:
            connection.execute("BEGIN IMMEDIATE")
            total = connection.execute("SELECT COALESCE(SUM(amount),0) FROM reservations").fetchone()[0]
            subtotal = connection.execute("SELECT COALESCE(SUM(amount),0) FROM reservations WHERE stage=?", (stage,)).fetchone()[0]
            if total + amount > 50 or subtotal + amount > CAPS[stage]:
                raise ValueError("New 50 CNY authorization or stage ceiling exceeded")
            connection.execute("INSERT INTO reservations VALUES (?,?,?)", (stage, amount, request_id))

    def snapshot(self) -> dict:
        with sqlite3.connect(self.path) as connection:
            rows = connection.execute("SELECT stage,SUM(amount) FROM reservations GROUP BY stage").fetchall()
        reserved = dict(rows)
        return {"authorization_cny": 50, "reserved_upper_cny": sum(reserved.values()),
                "stage_reserved_cny": reserved, "provider_invoice_checked": False}
