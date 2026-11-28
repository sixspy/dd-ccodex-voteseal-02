"""race_tally_quorum：计票法定互斥压测脚本（voteseal-02 计票法定人数案）。

对同一提案并发发起 N 路计票，验收口径：
- 恰好一路 200 落正式（计票法定互斥）；
- 未抢到的一方只产生争用记录（tally_contentions），不得落正式；
- 取舍段（tally_records）与争用段（tally_contentions）物理分开，各归各表。

可独立运行：python scripts/race_tally_quorum.py
也可被 tests/feat_tally_race.py 导入复用 run_race。
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402


def run_race(client, proposal_id: int, headers: dict, workers: int = 8) -> list[int]:
    """并发齐射计票口，返回各路 HTTP 状态码。"""
    barrier = threading.Barrier(workers)
    results: list[int] = []
    guard = threading.Lock()

    def hit():
        barrier.wait()
        r = client.post(f"/api/proposals/{proposal_id}/tally", headers=headers)
        with guard:
            results.append(r.status_code)

    threads = [threading.Thread(target=hit) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def race_verdict(client, proposal_id: int, headers: dict, results: list[int], workers: int) -> dict:
    """按互斥口径核对：一胜、余者争用记录、取舍段唯一。"""
    wins = sum(1 for s in results if s == 200)
    conflicts = sum(1 for s in results if s == 409)
    recs = client.get(
        f"/api/audit/tally-records?proposal_id={proposal_id}", headers=headers
    ).json()
    contentions = client.get(
        f"/api/audit/tally-contentions?proposal_id={proposal_id}", headers=headers
    ).json()
    return {
        "workers": workers,
        "wins": wins,
        "conflicts": conflicts,
        "tally_records": len(recs),
        "tally_contentions": len(contentions),
        "ok": wins == 1
        and conflicts == workers - 1
        and len(recs) == 1
        and len(contentions) == workers - 1,
    }


def _login(client, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _build_race_proposal(client, h, tag):
    """造一张达法定、过通过线、投票窗已截止的提案（council 1，快照 3200）。"""
    snap = client.post(
        "/api/snapshots",
        headers=h,
        json={"code": f"SNAP-RACE-{tag}", "council_id": 1, "block_label": f"b-race-{tag}"},
    ).json()
    client.post(f"/api/snapshots/{snap['id']}/freeze", headers=h)
    prop = client.post(
        "/api/proposals",
        headers=h,
        json={
            "code": f"PROP-RACE-{tag}",
            "council_id": 1,
            "title": "计票法定互斥压测",
            "body": "多路并发计票只许一路落正式",
            "calldata_digest": f"cd_race_{tag}",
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
                "code": f"BAL-RACE-{tag}-{voter}",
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


def main() -> int:
    dbmod.DB_PATH = ROOT / "data" / "race_tally_quorum.db"
    if dbmod.DB_PATH.exists():
        dbmod.DB_PATH.unlink()
    dbmod.init_db()

    from app import app
    from fastapi.testclient import TestClient

    workers = 16
    with TestClient(app) as client:
        h = _login(client)
        pid = _build_race_proposal(client, h, int(time.time() * 1000))
        results = run_race(client, pid, h, workers=workers)
        verdict = race_verdict(client, pid, h, results, workers)
        status = client.get(f"/api/proposals/{pid}", headers=h).json()["status"]

    print(f"[race_tally_quorum] proposal={pid} workers={workers}")
    print(f"[race_tally_quorum] 状态码分布: {sorted(results)}")
    print(
        "[race_tally_quorum] 胜者={wins} 争用记录={tally_contentions} "
        "取舍段={tally_records} 正式状态={status}".format(status=status, **verdict)
    )
    if not verdict["ok"] or status != "passed":
        print("[race_tally_quorum] FAIL：计票法定互斥被击穿（无锁双成或记录缺失）")
        return 1
    print("[race_tally_quorum] OK：一胜落定，败方仅留争用记录")
    return 0


if __name__ == "__main__":
    sys.exit(main())
