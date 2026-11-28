"""提案生命周期。"""
from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

import tally_ledger
from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list
from locks import release, try_acquire
from policies import assert_council_active, assert_proposal_status, assert_snapshot_status, quorum_ok

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


class ProposalIn(BaseModel):
    code: str
    council_id: int
    title: str
    body: str
    calldata_digest: str
    note: str = ""


class PublishIn(BaseModel):
    snapshot_id: int
    voting_secs: int = Field(ge=60, default=3600)


@router.get("")
def list_proposals(user=Depends(current_user)):
    with connect() as conn:
        return rows_to_list(conn.execute("SELECT * FROM proposals ORDER BY id DESC").fetchall())


@router.get("/{proposal_id}")
def get_proposal(proposal_id: int, user=Depends(current_user)):
    with connect() as conn:
        tally_ledger.ensure_tables(conn)
        row = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        if not row:
            raise HTTPException(404, "提案不存在")
        data = row_to_dict(row)
        data["ballots"] = rows_to_list(
            conn.execute(
                "SELECT * FROM ballots WHERE proposal_id=? ORDER BY id", (proposal_id,)
            ).fetchall()
        )
        # 计票写口与法定线同票可联查：随提案返回最近计票台账
        data["tally_records"] = rows_to_list(
            conn.execute(
                "SELECT * FROM tally_records WHERE proposal_id=? ORDER BY id DESC LIMIT 5",
                (proposal_id,),
            ).fetchall()
        )
        return data


@router.post("")
def create_proposal(body: ProposalIn, user=Depends(require_roles("admin", "delegate"))):
    with connect() as conn:
        council = conn.execute("SELECT * FROM councils WHERE id=?", (body.council_id,)).fetchone()
        assert_council_active(council)
        if conn.execute("SELECT 1 FROM proposals WHERE code=?", (body.code,)).fetchone():
            raise HTTPException(409, "提案编号已存在")
        cur = conn.execute(
            "INSERT INTO proposals(code,council_id,snapshot_id,title,body,calldata_digest,status,author,created_at,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.council_id,
                None,
                body.title,
                body.body,
                body.calldata_digest,
                "draft",
                user["username"],
                time.time(),
                body.note,
            ),
        )
        audit(conn, user["username"], "proposal.create", body.code, body.title)
        conn.commit()
        return get_proposal(cur.lastrowid, user)


@router.post("/{proposal_id}/publish")
def publish_proposal(proposal_id: int, body: PublishIn, user=Depends(require_roles("admin", "delegate"))):
    with connect() as conn:
        prop = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        assert_proposal_status(prop, "draft")
        council = conn.execute("SELECT * FROM councils WHERE id=?", (prop["council_id"],)).fetchone()
        assert_council_active(council)
        snap = conn.execute("SELECT * FROM power_snapshots WHERE id=?", (body.snapshot_id,)).fetchone()
        assert_snapshot_status(snap, "frozen")
        if snap["council_id"] != prop["council_id"]:
            raise HTTPException(409, "快照与议事会不匹配")
        now = time.time()
        conn.execute(
            "UPDATE proposals SET status='voting', snapshot_id=?, published_at=?, voting_ends_at=? WHERE id=?",
            (body.snapshot_id, now, now + body.voting_secs, proposal_id),
        )
        audit(conn, user["username"], "proposal.publish", prop["code"], f"snap={body.snapshot_id}")
        conn.commit()
        return get_proposal(proposal_id, user)


@router.post("/{proposal_id}/tally")
def tally_proposal(proposal_id: int, user=Depends(require_roles("admin", "delegate"))):
    """计票（甲路径）：出席以票面为准，法定与通过线成对落库；未达法定只能 failed。

    计票法定互斥：同提案只许一路落正式，未抢到的一方只留争用记录。
    """
    key = f"tally:{proposal_id}"
    with connect() as conn:
        tally_ledger.ensure_tables(conn)
        try:
            acquired = try_acquire(conn, key, user["username"], "tally-quorum")
        except sqlite3.IntegrityError:
            acquired = False  # 两路同事务抢锁：UNIQUE 撞键者视为未抢到
        if not acquired:
            held = conn.execute(
                "SELECT holder FROM resource_locks WHERE resource_key=?", (key,)
            ).fetchone()
            tally_ledger.insert_contention(
                conn,
                resource_key=key,
                proposal_id=proposal_id,
                loser=user["username"],
                holder=held["holder"] if held else "",
                reason="计票法定互斥：未抢到计票锁",
            )
            conn.commit()
            raise HTTPException(409, "计票争用中：他方正在计票，已登记争用记录")
        try:
            prop = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
            if prop is not None and prop["status"] != "voting":
                decided = conn.execute(
                    "SELECT 1 FROM tally_records WHERE proposal_id=? AND result IN ('passed','failed') LIMIT 1",
                    (proposal_id,),
                ).fetchone()
                if decided:
                    # 持锁迟到者：正式已落定，重复计票只登记争用记录，不得再落正式
                    tally_ledger.insert_contention(
                        conn,
                        resource_key=key,
                        proposal_id=proposal_id,
                        loser=user["username"],
                        holder=user["username"],
                        reason="计票法定互斥：正式已落定，重复计票拒写",
                    )
                    conn.commit()
                    raise HTTPException(409, "计票已落定，重复计票仅登记争用记录")
            assert_proposal_status(prop, "voting")
            if prop["voting_ends_at"] and time.time() < prop["voting_ends_at"]:
                raise HTTPException(409, "投票未结束")
            council = conn.execute(
                "SELECT * FROM councils WHERE id=?", (prop["council_id"],)
            ).fetchone()
            sums = tally_ledger.ballot_sums(conn, proposal_id)
            total, _column_total, snap_ok = tally_ledger.snapshot_verified_total(
                conn, prop["snapshot_id"]
            )
            if not snap_ok:
                tally_ledger.insert_record(
                    conn,
                    proposal_id=proposal_id,
                    council_id=prop["council_id"],
                    snapshot_id=prop["snapshot_id"],
                    sums=sums,
                    total_power=total,
                    quorum_bps=council["quorum_bps"],
                    pass_bps=council["pass_bps"],
                    quorum_reached=False,
                    pass_reached=False,
                    result="rejected",
                    reason="快照明细与总算力列对账不符，整笔拒写",
                    actor=user["username"],
                )
                audit(conn, user["username"], "proposal.tally.rejected", prop["code"], "快照对账不符")
                conn.commit()
                raise HTTPException(409, "快照明细与总算力列对账不符，计票拒写")
            if not tally_ledger.columns_reconciled(prop, sums):
                tally_ledger.insert_record(
                    conn,
                    proposal_id=proposal_id,
                    council_id=prop["council_id"],
                    snapshot_id=prop["snapshot_id"],
                    sums=sums,
                    total_power=total,
                    quorum_bps=council["quorum_bps"],
                    pass_bps=council["pass_bps"],
                    quorum_reached=False,
                    pass_reached=False,
                    result="rejected",
                    reason="票面与提案算力列对账不符，整笔拒写",
                    actor=user["username"],
                )
                audit(conn, user["username"], "proposal.tally.rejected", prop["code"], "票面对账不符")
                conn.commit()
                raise HTTPException(409, "票面与提案算力列对账不符，计票拒写")
            reached, passed = quorum_ok(
                sums["yes"],
                sums["no"],
                sums["abstain"],
                total,
                council["quorum_bps"],
                council["pass_bps"],
            )
            # 甲路径：未达法定人数整笔拒写 passed，正式只能 failed
            status = "passed" if (reached and passed) else "failed"
            tally_ledger.insert_record(
                conn,
                proposal_id=proposal_id,
                council_id=prop["council_id"],
                snapshot_id=prop["snapshot_id"],
                sums=sums,
                total_power=total,
                quorum_bps=council["quorum_bps"],
                pass_bps=council["pass_bps"],
                quorum_reached=reached,
                pass_reached=passed,
                result=status,
                reason="达法定且过通过线" if status == "passed" else "未达法定人数或未过通过线",
                actor=user["username"],
            )
            conn.execute("UPDATE proposals SET status=? WHERE id=?", (status, proposal_id))
            audit(conn, user["username"], "proposal.tally", prop["code"], status)
            conn.commit()
        finally:
            release(conn, key, user["username"])
            conn.commit()
        return get_proposal(proposal_id, user)


@router.post("/{proposal_id}/cancel")
def cancel_proposal(proposal_id: int, user=Depends(require_roles("admin", "guardian"))):
    with connect() as conn:
        prop = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        assert_proposal_status(prop, "draft", "published", "voting")
        conn.execute("UPDATE proposals SET status='cancelled' WHERE id=?", (proposal_id,))
        audit(conn, user["username"], "proposal.cancel", prop["code"], "取消")
        conn.commit()
        return get_proposal(proposal_id, user)
