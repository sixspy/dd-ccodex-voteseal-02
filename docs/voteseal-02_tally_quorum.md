# voteseal-02 计票法定人数案 · 取舍锁册

日期：2026-11-28 ｜ 类目：其它垂类行业 · web3 区块链 链上治理 ｜ 印记：计票法定人数案

## 事故

实验议事会（GOV-LAB）投票截止后值班计票：票面零出席（0/3200，法定线 30%），
列面影子算力虚高（1900），提案被计成 `passed`，后续时锁被误开。
现场夹具：`PROP-LOWQ`（voting，票面 0、列面 1900）与 `PROP-QUEUED`（queued，票面 0）。

## 时锁正确性口径取舍（择一，当日锁册）

- **甲路径（采纳）**：计票按票面出席算力核算法定人数与通过线；未达法定人数则整笔
  拒写 `passed`，正式状态只能落 `failed`；票面与列面对账不符则整笔拒写、正式零改。
- 乙路径（弃用）：通过意图只落影子计票草案、待补票后原子升正。本枪不采用，
  正式状态不留影子通过，两边不得混用。

锁册结论：**走甲路径**。未达法定人数只能 `failed`；达法定且过通过线才可 `passed`。

## 落库与互斥

- 取舍段 `tally_records`：法定人数与通过线成对落库（quorum_bps/pass_bps），
  出席算力、票面分项、结果同票可联查。
- 争用段 `tally_contentions`：两路计票互斥，未抢到的一方只产生争用记录，不得落正式。
- 争用段与取舍段物理分开（两张表、两个查询口），禁止旁门双清。

## 红测（时锁乙闸逐份打红，红齐后方改服务）

- `tests/feat_tally_q_write.py`：测甲——未达法定正式仍标 passed（钉死）。
- `tests/feat_tally_q_fake.py`：测乙——法定人数页把影子通过当成已过会假绿（钉死）。
- `tests/feat_tally_race.py`：争用——两路计票无锁双成（钉死）。
- 压测脚本：`scripts/race_tally_quorum.py`（点名 race_tally_quorum）。

## 完成定义（voteseal-02）

未达法定人数只能 `failed`；达线才可 `passed`。争用败方不得落正式。
计票写口与法定线同票可联查；票面与法定人数双写联检、跨表对账。

## 交班要点（2026-11-28 夜班）

出席算力与法定阈值对照（票面口径，可复核）：

| 对象 | 票面出席 | 快照总算力 | 出席率 | 法定线 | 通过线 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| PROP-QUEUED（GOV-LAB 事故现场） | 0 | 3200 | 0 bps | 3000 bps | 5100 bps | 法定未达，正式状态 queued 系事故残留，已被法定体检点名 |
| PROP-LOWQ（夹具复现） | 0 | 3200 | 0 bps | 3000 bps | 5100 bps | 计票整笔拒写，正式零改 |
| 低出席演示（council 2，实机） | 200 | 3200 | 625 bps | 3000 bps | 5100 bps | 正式落 failed，台账 TLY-* 可联查 |
| 达线演示（council 1，测试） | 2000 | 3200 | 6250 bps | 4000 bps | 5000 bps | 正式落 passed，台账成对落库 |

- 联查口：`GET /api/audit/tally-records?proposal_id=`（取舍段）、
  `GET /api/audit/tally-contentions?proposal_id=`（争用段，物理分表）、
  `GET /api/councils/{id}/quorum-health`（法定体检）、
  `GET /api/snapshots/{id}/verify`（快照分母对账）。
- 事故残留处置：PROP-QUEUED 的正式纠偏走邻题流程，本枪只钉计票法定人数口径，不越权改数。
- 账号体系与库文件未动；新表由计票台账模块自建（tally_records / tally_contentions）。

## 验收记录

- 三红先行：`feat_tally_q_write`（4 红）→ `feat_tally_q_fake`（4 红）→ `feat_tally_race`（2 红），红齐后方改服务。
- 改后全量：18/18 绿（含既有冒烟与关键路径）。
- 压测：`scripts/race_tally_quorum.py` 16 路并发 → 1 胜 15 争用记录，取舍段唯一，exit 0。
- 五页依次浏览：法定人数页 → 投票快照页 → 总览页 → 治理报表页 → 提案页，全部 200 且口径如上表。

印记：计票法定人数案（voteseal-02）。
