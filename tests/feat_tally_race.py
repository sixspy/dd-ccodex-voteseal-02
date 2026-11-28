"""争用失败测（voteseal-02 计票法定人数案）：两路计票「计票法定互斥」，禁止无锁双成。

钉死口径：
- 同一提案并发计票，恰好一路落正式，未抢到的一方只产生争用记录；
- 争用段（tally_contentions）与取舍段（tally_records）物理分开；
- 压测脚本点名 race_tally_quorum。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

import db as dbmod

DB_FILE = ROOT / "data" / "test_tally_race.db"

from app import app  # noqa: E402
from race_tally_quorum import race_verdict, run_race  # noqa: E402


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


def _build_race_proposal(client, h, tag):
    snap = client.post(
        "/api/snapshots",
        headers=h,
        json={"code": f"SNAP-TR-{tag}", "council_id": 1, "block_label": f"b-tr-{tag}"},
    ).json()
    client.post(f"/api/snapshots/{snap['id']}/freeze", headers=h)
    prop = client.post(
        "/api/proposals",
        headers=h,
        json={
            "code": f"PROP-TR-{tag}",
            "council_id": 1,
            "title": "计票法定互斥争用测试",
            "body": "两路计票只许一路落正式",
            "calldata_digest": f"cd_tr_{tag}",
        },
    ).json()
    pid = prop["id"]
    client.post(
        f"/api/proposals/{pid}/publish",
        headers=h,
        json={"snapshot_id": snap["id"], "voting_secs": 60},
    )
    for voter in ("0xAAA1", "0xBBB2"):
        r = client.post(
            "/api/ballots",
            headers=h,
            json={
                "code": f"BAL-TR-{tag}-{voter}",
                "proposal_id": pid,
                "voter": voter,
                "choice": "yes",
            },
        )
        assert r.status_code == 200, r.text
    with dbmod.connect() as conn:
        conn.execute("UPDATE proposals SET voting_ends_at=? WHERE id=?", (time.time() - 1, pid))
        conn.commit()
    return pid


def test_concurrent_tally_single_winner_loser_only_contention(client):
    """两路并发计票：一胜落正式 passed，败方 409 且只留争用记录。"""
    h = _auth(client)
    tag = f"RACE-{int(time.time() * 1000)}"
    pid = _build_race_proposal(client, h, tag)

    workers = 8
    results = run_race(client, pid, h, workers=workers)
    verdict = race_verdict(client, pid, h, results, workers)

    assert verdict["wins"] == 1, f"计票法定互斥：只许一路落正式，实际 {verdict['wins']} 路 200"
    assert verdict["conflicts"] == workers - 1, "未抢到的一方应得 409"
    assert verdict["tally_records"] == 1, "取舍段只许胜者一行"
    assert verdict["tally_contentions"] == workers - 1, "败方只产生争用记录"

    status = client.get(f"/api/proposals/{pid}", headers=h).json()["status"]
    assert status == "passed", "达法定且过通过线，胜者落 passed"


def test_contention_section_physically_separate_from_decision(client):
    """争用段与取舍段物理分开：两表两接口，字段各异，不得混写。"""
    h = _auth(client)
    tag = f"SEP-{int(time.time() * 1000)}"
    pid = _build_race_proposal(client, h, tag)
    results = run_race(client, pid, h, workers=4)
    assert sum(1 for s in results if s == 200) == 1

    recs = client.get(f"/api/audit/tally-records?proposal_id={pid}", headers=h).json()
    contentions = client.get(
        f"/api/audit/tally-contentions?proposal_id={pid}", headers=h
    ).json()
    assert len(recs) == 1 and len(contentions) == 3
    assert "result" in recs[0] and "quorum_bps" in recs[0], "取舍段载法定对与结果"
    assert "loser" in contentions[0] and "holder" in contentions[0], "争用段载败方与持锁方"
    assert "result" not in contentions[0], "争用段不得染指取舍结论"
