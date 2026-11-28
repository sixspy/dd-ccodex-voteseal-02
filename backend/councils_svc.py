"""议事会。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import tally_ledger
from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list
from policies import assert_council_active

router = APIRouter(prefix="/api/councils", tags=["councils"])


class CouncilIn(BaseModel):
    code: str
    title: str
    chain_id: int = 1
    quorum_bps: int = Field(ge=1, le=10000, default=4000)
    pass_bps: int = Field(ge=1, le=10000, default=5000)
    timelock_secs: int = Field(ge=60, default=86400)
    note: str = ""


@router.get("")
def list_councils(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(conn.execute("SELECT * FROM councils ORDER BY id").fetchall())


@router.get("/{council_id}")
def get_council(council_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM councils WHERE id=?", (council_id,)).fetchone()
        if not row:
            raise HTTPException(404, "议事会不存在")
        return row_to_dict(row)


@router.get("/{council_id}/quorum-health")
def quorum_health(council_id: int, user=Depends(current_user)):
    """法定体检：正式已过线状态的提案，按票面出席复核法定线，不足者点名。"""
    with connect() as conn:
        tally_ledger.ensure_tables(conn)
        council = conn.execute("SELECT * FROM councils WHERE id=?", (council_id,)).fetchone()
        if not council:
            raise HTTPException(404, "议事会不存在")
        props = conn.execute(
            "SELECT * FROM proposals WHERE council_id=? AND status IN ('passed','queued','executed') "
            "ORDER BY id",
            (council_id,),
        ).fetchall()
        violations = []
        for prop in props:
            sums = tally_ledger.ballot_sums(conn, prop["id"])
            total, _col, _ok = tally_ledger.snapshot_verified_total(conn, prop["snapshot_id"])
            cast = sums["cast"]
            turnout_bps = int((cast / total) * 10000) if total > 0 else 0
            if turnout_bps < council["quorum_bps"]:
                violations.append(
                    {
                        "proposal_id": prop["id"],
                        "code": prop["code"],
                        "status": prop["status"],
                        "ballot_cast_power": cast,
                        "total_power": total,
                        "turnout_bps": turnout_bps,
                        "quorum_bps": council["quorum_bps"],
                    }
                )
        return {
            "council_id": council_id,
            "council_code": council["code"],
            "quorum_bps": council["quorum_bps"],
            "pass_bps": council["pass_bps"],
            "checked": len(props),
            "violations": violations,
        }


@router.post("")
def create_council(body: CouncilIn, user=Depends(require_roles("admin"))):
    with connect() as conn:
        if conn.execute("SELECT 1 FROM councils WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "议事会代码已存在")
        cur = conn.execute(
            "INSERT INTO councils(code,title,chain_id,quorum_bps,pass_bps,timelock_secs,status,note) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.title,
                body.chain_id,
                body.quorum_bps,
                body.pass_bps,
                body.timelock_secs,
                "active",
                body.note,
            ),
        )
        audit(conn, user["username"], "council.create", body.code, body.title)
        conn.commit()
        return get_council(cur.lastrowid, user)


@router.post("/{council_id}/freeze")
def freeze_council(council_id: int, user=Depends(require_roles("admin", "guardian"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM councils WHERE id=?", (council_id,)).fetchone()
        assert_council_active(row)
        conn.execute("UPDATE councils SET status='frozen' WHERE id=?", (council_id,))
        audit(conn, user["username"], "council.freeze", row["code"], "冻结议事会")
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM councils WHERE id=?", (council_id,)).fetchone())


@router.post("/{council_id}/activate")
def activate_council(council_id: int, user=Depends(require_roles("admin"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM councils WHERE id=?", (council_id,)).fetchone()
        if not row:
            raise HTTPException(404, "议事会不存在")
        conn.execute("UPDATE councils SET status='active' WHERE id=?", (council_id,))
        audit(conn, user["username"], "council.activate", row["code"], "重新激活")
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM councils WHERE id=?", (council_id,)).fetchone())
