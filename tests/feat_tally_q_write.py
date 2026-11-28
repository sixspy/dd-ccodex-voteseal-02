"""失败测甲（voteseal-02 计票法定人数案）：计票写口须按法定人数与通过线核算。

钉死口径（甲路径）：
- 出席算力未达法定人数，正式状态只能 failed，禁止 passed；
- 票面（ballots）与提案算力列为双写，计票前须跨表对账，不符则整笔拒写；
- 法定人数与通过线须成对落库（tally_records），计票写口与法定线同票可联查。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

DB_FILE = ROOT / "data" / "test_tally_q_write.db"

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    with TestClient(app) as c:
        yield c


def _auth(client, user="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _find_proposal(client, h, code):
    rows = client.get("/api/proposals", headers=h).json()
    for row in rows:
        if row["code"] == code:
            return row
    raise AssertionError(f"夹具提案不存在：{code}")


def _make_ended_proposal(client, h, tag):
    """造一张投票窗已截止的提案（council 1：法定 4000bps / 通过 5000bps，快照总算力 3200）。"""
    r = client.post(
        "/api/snapshots",
        headers=h,
        json={"code": f"SNAP-QW-{tag}", "council_id": 1, "block_label": f"b-qw-{tag}"},
    )
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert client.post(f"/api/snapshots/{sid}/freeze", headers=h).status_code == 200
    r = client.post(
        "/api/proposals",
        headers=h,
        json={
            "code": f"PROP-QW-{tag}",
            "council_id": 1,
            "title": "计票法定人数写口测试",
            "body": "出席算力与法定线对照",
            "calldata_digest": f"cd_qw_{tag}",
        },
    )
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    r = client.post(
        f"/api/proposals/{pid}/publish",
        headers=h,
        json={"snapshot_id": sid, "voting_secs": 60},
    )
    assert r.status_code == 200, r.text
    return pid


def _end_voting(pid):
    """测试侧拨钟：投票窗截止。"""
    with dbmod.connect() as conn:
        conn.execute("UPDATE proposals SET voting_ends_at=? WHERE id=?", (time.time() - 1, pid))
        conn.commit()


def _cast(client, h, pid, voter, choice, tag):
    r = client.post(
        "/api/ballots",
        headers=h,
        json={"code": f"BAL-QW-{tag}-{voter}", "proposal_id": pid, "voter": voter, "choice": choice},
    )
    assert r.status_code == 200, r.text


def _tally_records(client, h, pid):
    r = client.get(f"/api/audit/tally-records?proposal_id={pid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_below_quorum_tally_writes_failed_not_passed(client):
    """出席 200/3200（6.25% < 40% 法定线）：正式只能 failed，且法定对成对落库可联查。"""
    h = _auth(client)
    tag = f"LOW-{int(time.time() * 1000)}"
    pid = _make_ended_proposal(client, h, tag)
    _cast(client, h, pid, "0xEEE5", "yes", tag)  # 200 算力，出席不足
    _end_voting(pid)

    r = client.post(f"/api/proposals/{pid}/tally", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "failed", "未达法定人数只能 failed，禁止 passed"

    recs = _tally_records(client, h, pid)
    assert len(recs) == 1, "计票法定与通过线须成对落库，同票可联查"
    rec = recs[0]
    assert rec["result"] == "failed"
    assert rec["quorum_reached"] == 0
    assert rec["cast_power"] == 200.0
    assert rec["total_power"] == 3200.0
    assert rec["quorum_bps"] == 4000
    assert rec["pass_bps"] == 5000


def test_incident_fixture_cannot_be_marked_passed(client):
    """事故夹具 PROP-LOWQ：票面零出席、列面影子算力虚高，正式不得标 passed。"""
    h = _auth(client)
    prop = _find_proposal(client, h, "PROP-LOWQ")
    pid = prop["id"]

    r = client.post(f"/api/proposals/{pid}/tally", headers=h)
    assert r.status_code in (200, 409), r.text
    after = client.get(f"/api/proposals/{pid}", headers=h).json()
    assert after["status"] != "passed", "出席不足法定人数，提案正式不得标通过"

    recs = _tally_records(client, h, pid)
    assert len(recs) >= 1, "拒写也须落计票台账，供法定线联查"
    assert recs[0]["result"] in ("failed", "rejected")
    assert recs[0]["quorum_reached"] == 0
    assert recs[0]["cast_power"] == 0.0, "出席算力以票面为准：零出席"


def test_diverged_columns_tally_refuses_formal_write(client):
    """票面与提案算力列对账不符：整笔拒写，正式状态保持 voting。"""
    h = _auth(client)
    tag = f"DVG-{int(time.time() * 1000)}"
    pid = _make_ended_proposal(client, h, tag)
    _cast(client, h, pid, "0xEEE5", "yes", tag)  # 票面 200
    _end_voting(pid)
    with dbmod.connect() as conn:  # 事故影子写：列面虚高
        conn.execute("UPDATE proposals SET yes_power=? WHERE id=?", (3000.0, pid))
        conn.commit()

    r = client.post(f"/api/proposals/{pid}/tally", headers=h)
    assert r.status_code == 409, "票面与列面不符须整笔拒写"
    after = client.get(f"/api/proposals/{pid}", headers=h).json()
    assert after["status"] == "voting", "拒写后正式状态零改"

    recs = _tally_records(client, h, pid)
    assert len(recs) == 1
    assert recs[0]["result"] == "rejected"


def test_above_quorum_tally_passes_with_pair_record(client):
    """出席 2000/3200（62.5% ≥ 40%）且赞成占比 100% ≥ 50%：方可 passed。"""
    h = _auth(client)
    tag = f"OK-{int(time.time() * 1000)}"
    pid = _make_ended_proposal(client, h, tag)
    _cast(client, h, pid, "0xAAA1", "yes", tag)  # 1200
    _cast(client, h, pid, "0xBBB2", "yes", tag)  # 800
    _end_voting(pid)

    r = client.post(f"/api/proposals/{pid}/tally", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "passed", "达法定且过通过线才可 passed"

    recs = _tally_records(client, h, pid)
    assert len(recs) == 1
    rec = recs[0]
    assert rec["result"] == "passed"
    assert rec["quorum_reached"] == 1
    assert rec["cast_power"] == 2000.0
    assert rec["quorum_bps"] == 4000
    assert rec["pass_bps"] == 5000
