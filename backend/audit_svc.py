"""审计查询。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

import tally_ledger
from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(limit: int = 100, user=Depends(current_user)):
    limit = max(1, min(limit, 500))
    with connect() as conn:
        return rows_to_list(
            conn.execute(
                "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        )


@router.get("/tally-records")
def list_tally_records(proposal_id: int | None = None, limit: int = 100, user=Depends(current_user)):
    """取舍段联查：计票法定与通过线成对落库的记录，同票可联查。"""
    limit = max(1, min(limit, 500))
    with connect() as conn:
        tally_ledger.ensure_tables(conn)
        if proposal_id is not None:
            rows = conn.execute(
                "SELECT * FROM tally_records WHERE proposal_id=? ORDER BY id DESC LIMIT ?",
                (proposal_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tally_records ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return rows_to_list(rows)


@router.get("/tally-contentions")
def list_tally_contentions(proposal_id: int | None = None, limit: int = 100, user=Depends(current_user)):
    """争用段联查：计票法定互斥的败方记录，与取舍段物理分开。"""
    limit = max(1, min(limit, 500))
    with connect() as conn:
        tally_ledger.ensure_tables(conn)
        if proposal_id is not None:
            rows = conn.execute(
                "SELECT * FROM tally_contentions WHERE proposal_id=? ORDER BY id DESC LIMIT ?",
                (proposal_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tally_contentions ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return rows_to_list(rows)
