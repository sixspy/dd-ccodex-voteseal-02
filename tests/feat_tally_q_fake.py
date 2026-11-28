"""失败测乙（voteseal-02 计票法定人数案）：法定人数页禁止把影子通过当成已过会假绿。

钉死口径：
- 法定人数页的出席算力以票面（ballots）为准，列面影子算力不得染绿；
- 票面与列面对账不符的提案，法定人数页必须显式标“对账不符”，禁止绿色通过旗；
- 低出席不得偷开通过旗：quorum_reached / would_pass 只认票面出席。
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

DB_FILE = ROOT / "data" / "test_tally_q_fake.db"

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


def test_preview_counts_ballot_attendance_not_shadow_columns(client):
    """单提案预估：PROP-LOWQ 票面零出席，法定人数页不得显示已达/可通过。"""
    h = _auth(client)
    pid = _find_proposal(client, h, "PROP-LOWQ")["id"]

    r = client.get(f"/api/quorum/preview/{pid}", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ballot_cast_power"] == 0.0, "出席算力以票面为准"
    assert body["column_cast_power"] == 1900.0, "列面影子算力须单列对照"
    assert body["reconciled"] is False, "票面与列面不符须显式暴露"
    assert body["quorum_reached"] is False, "低出席不得显示法定已达"
    assert body["would_pass"] is False, "低出席不得偷开通过旗（假绿）"


def test_matrix_marks_diverged_proposals_not_green(client):
    """议事会矩阵：PROP-LOWQ 与 PROP-QUEUED 票面零出席，禁止绿色通过旗。"""
    h = _auth(client)
    r = client.get("/api/quorum/council/2/matrix", headers=h)
    assert r.status_code == 200, r.text
    items = {x["code"]: x for x in r.json()["items"]}

    lowq = items["PROP-LOWQ"]
    assert lowq["ballot_cast_power"] == 0.0
    assert lowq["reconciled"] is False
    assert lowq["quorum_reached"] is False
    assert lowq["would_pass"] is False

    queued = items["PROP-QUEUED"]
    assert queued["ballot_cast_power"] == 0.0, "正式在队提案票面零出席须现形"
    assert queued["quorum_reached"] is False


def test_council_quorum_health_flags_formal_pass_without_attendance(client):
    """议事会法定体检：正式已过线状态但票面出席不足法定线的提案须点名。"""
    h = _auth(client)
    r = client.get("/api/councils/2/quorum-health", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["quorum_bps"] == 3000
    assert body["pass_bps"] == 5100
    hits = {v["code"] for v in body["violations"]}
    assert "PROP-QUEUED" in hits, "出席不足却已过线的正式状态须被体检点名"
    for v in body["violations"]:
        assert v["ballot_cast_power"] == 0.0
        assert v["turnout_bps"] < body["quorum_bps"]


def test_snapshot_verify_crosschecks_rows_total(client):
    """快照服务跨表对账：明细行合计须与快照总算力列一致，供计票分母复核。"""
    h = _auth(client)
    r = client.get("/api/snapshots/1/verify", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["column_total"] == 3200.0
    assert body["rows_total"] == 3200.0
    assert body["reconciled"] is True
