"""法定人数与通过线测算。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

import tally_ledger
from auth import current_user
from db import connect, row_to_dict
from policies import quorum_ok

router = APIRouter(prefix="/api/quorum", tags=["quorum"])


def _verified_view(conn, prop, council) -> dict:
    """票面出席 vs 列面影子双栏：法定人数页只许按票面出席定绿。"""
    sums = tally_ledger.ballot_sums(conn, prop["id"])
    total, _col, snap_ok = tally_ledger.snapshot_verified_total(conn, prop["snapshot_id"])
    reached, passed = quorum_ok(
        sums["yes"], sums["no"], sums["abstain"], total,
        council["quorum_bps"], council["pass_bps"],
    )
    cast = sums["cast"]
    column_cast = float(prop["yes_power"]) + float(prop["no_power"]) + float(prop["abstain_power"])
    reconciled = snap_ok and tally_ledger.columns_reconciled(prop, sums)
    return {
        "sums": sums,
        "total_power": total,
        "ballot_cast_power": cast,
        "column_cast_power": column_cast,
        "reconciled": reconciled,
        "turnout_bps": int((cast / total) * 10000) if total > 0 else 0,
        "yes_share_bps": int((sums["yes"] / cast) * 10000) if cast > 0 else 0,
        "quorum_reached": reached,
        "would_pass": passed,
        "quorum_line_power": total * council["quorum_bps"] / 10000,
        "pass_line_yes_power": cast * council["pass_bps"] / 10000 if cast > 0 else None,
        "gap_to_quorum": max(0.0, total * council["quorum_bps"] / 10000 - cast),
        "gap_to_pass": max(0.0, cast * council["pass_bps"] / 10000 - sums["yes"]) if cast else None,
    }


@router.get("/preview/{proposal_id}")
def preview(proposal_id: int, user=Depends(current_user)):
    """按票面出席与议事会阈值预估是否达法定人数 / 是否通过（低出席不得假绿）。"""
    with connect() as conn:
        tally_ledger.ensure_tables(conn)
        prop = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        if not prop:
            raise HTTPException(404, "提案不存在")
        council = conn.execute(
            "SELECT * FROM councils WHERE id=?", (prop["council_id"],)
        ).fetchone()
        if not council:
            raise HTTPException(404, "议事会不存在")
        view = _verified_view(conn, prop, council)
        sums = view.pop("sums")
        return {
            "proposal": row_to_dict(prop),
            "council": {
                "id": council["id"],
                "code": council["code"],
                "quorum_bps": council["quorum_bps"],
                "pass_bps": council["pass_bps"],
            },
            "ballot_yes_power": sums["yes"],
            "ballot_no_power": sums["no"],
            "ballot_abstain_power": sums["abstain"],
            **view,
        }


@router.get("/council/{council_id}/matrix")
def council_matrix(council_id: int, user=Depends(current_user)):
    """议事会下各提案的法定人数矩阵，供治理页对照（票面出席口径）。"""
    with connect() as conn:
        tally_ledger.ensure_tables(conn)
        council = conn.execute("SELECT * FROM councils WHERE id=?", (council_id,)).fetchone()
        if not council:
            raise HTTPException(404, "议事会不存在")
        props = conn.execute(
            "SELECT * FROM proposals WHERE council_id=? ORDER BY id DESC",
            (council_id,),
        ).fetchall()
        out = []
        for prop in props:
            view = _verified_view(conn, prop, council)
            out.append(
                {
                    "proposal_id": prop["id"],
                    "code": prop["code"],
                    "status": prop["status"],
                    "yes_power": prop["yes_power"],
                    "no_power": prop["no_power"],
                    "abstain_power": prop["abstain_power"],
                    "total_power": view["total_power"],
                    "ballot_cast_power": view["ballot_cast_power"],
                    "column_cast_power": view["column_cast_power"],
                    "reconciled": view["reconciled"],
                    "quorum_reached": view["quorum_reached"],
                    "would_pass": view["would_pass"],
                }
            )
        return {
            "council_id": council_id,
            "council_code": council["code"],
            "quorum_bps": council["quorum_bps"],
            "pass_bps": council["pass_bps"],
            "items": out,
        }
