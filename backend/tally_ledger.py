"""计票台账（voteseal-02 计票法定人数案）。

甲路径口径：出席算力以票面（ballots）为准，法定人数与通过线成对落库；
未达法定人数整笔拒写 passed，正式只能 failed；对账不符整笔拒写、正式零改。
争用段（tally_contentions）与取舍段（tally_records）物理分开。
"""
from __future__ import annotations

import os
import sqlite3
import time

DDL = """
CREATE TABLE IF NOT EXISTS tally_records(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  proposal_id INTEGER NOT NULL,
  council_id INTEGER NOT NULL,
  snapshot_id INTEGER,
  yes_power REAL NOT NULL,
  no_power REAL NOT NULL,
  abstain_power REAL NOT NULL,
  cast_power REAL NOT NULL,
  total_power REAL NOT NULL,
  turnout_bps INTEGER NOT NULL,
  quorum_bps INTEGER NOT NULL,
  pass_bps INTEGER NOT NULL,
  quorum_reached INTEGER NOT NULL,
  pass_reached INTEGER NOT NULL,
  result TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tally_contentions(
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  resource_key TEXT NOT NULL,
  proposal_id INTEGER NOT NULL,
  loser TEXT NOT NULL,
  holder TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL
);
"""

# 浮点对账容差：算力求和的浮点误差上限
EPS = 1e-6


def ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)


def _code(prefix: str) -> str:
    return f"{prefix}-{int(time.time() * 1000) % 10_000_000:07d}-{os.urandom(3).hex()}"


def ballot_sums(conn: sqlite3.Connection, proposal_id: int) -> dict:
    """票面出席：以 ballots 表逐票求和，作为法定人数核算的唯一出席口径。"""
    sums = {"yes": 0.0, "no": 0.0, "abstain": 0.0}
    for row in conn.execute(
        "SELECT choice, SUM(power) p FROM ballots WHERE proposal_id=? GROUP BY choice",
        (proposal_id,),
    ).fetchall():
        if row["choice"] in sums:
            sums[row["choice"]] = float(row["p"] or 0.0)
    sums["cast"] = sums["yes"] + sums["no"] + sums["abstain"]
    return sums


def columns_reconciled(prop, sums: dict) -> bool:
    """双写联检：提案算力列须与票面合计一致，否则对账不符。"""
    return (
        abs(float(prop["yes_power"]) - sums["yes"]) < EPS
        and abs(float(prop["no_power"]) - sums["no"]) < EPS
        and abs(float(prop["abstain_power"]) - sums["abstain"]) < EPS
    )


def snapshot_verified_total(conn: sqlite3.Connection, snapshot_id: int | None) -> tuple[float, float, bool]:
    """跨表对账：快照明细行合计 vs 快照总算力列。返回 (明细合计, 列面, 是否一致)。"""
    if not snapshot_id:
        return 0.0, 0.0, True
    snap = conn.execute(
        "SELECT total_power FROM power_snapshots WHERE id=?", (snapshot_id,)
    ).fetchone()
    column_total = float(snap["total_power"]) if snap else 0.0
    row = conn.execute(
        "SELECT SUM(power) p FROM snapshot_rows WHERE snapshot_id=?", (snapshot_id,)
    ).fetchone()
    rows_total = float(row["p"] or 0.0)
    return rows_total, column_total, abs(rows_total - column_total) < EPS


def insert_record(
    conn: sqlite3.Connection,
    *,
    proposal_id: int,
    council_id: int,
    snapshot_id: int | None,
    sums: dict,
    total_power: float,
    quorum_bps: int,
    pass_bps: int,
    quorum_reached: bool,
    pass_reached: bool,
    result: str,
    reason: str,
    actor: str,
) -> None:
    """取舍段落库：法定人数与通过线成对写入，与正式状态同事务。"""
    cast = sums["cast"]
    turnout_bps = int((cast / total_power) * 10000) if total_power > 0 else 0
    conn.execute(
        "INSERT INTO tally_records(code,proposal_id,council_id,snapshot_id,yes_power,no_power,"
        "abstain_power,cast_power,total_power,turnout_bps,quorum_bps,pass_bps,quorum_reached,"
        "pass_reached,result,reason,actor,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            _code("TLY"),
            proposal_id,
            council_id,
            snapshot_id,
            sums["yes"],
            sums["no"],
            sums["abstain"],
            cast,
            total_power,
            turnout_bps,
            quorum_bps,
            pass_bps,
            1 if quorum_reached else 0,
            1 if pass_reached else 0,
            result,
            reason,
            actor,
            time.time(),
        ),
    )


def insert_contention(
    conn: sqlite3.Connection,
    *,
    resource_key: str,
    proposal_id: int,
    loser: str,
    holder: str,
    reason: str,
) -> None:
    """争用段落库：未抢到计票锁的一方只留此记录，不得落正式。"""
    conn.execute(
        "INSERT INTO tally_contentions(code,resource_key,proposal_id,loser,holder,reason,created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (_code("CTN"), resource_key, proposal_id, loser, holder, reason, time.time()),
    )
