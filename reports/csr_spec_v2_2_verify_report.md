# CSR-Spec v2.2 · 独立语义、事务与延迟核对

冻结 v2 核心差分 **0 LOC**。冻结 v2.1 和历史证据在运行前后均按摘要复核。全程本机运行，云 API 与 LLM 调用均为 0。

## V1 · 从原始契约独立检查事务计划

六份契约、请求、公开测试收据密钥与显式状态域见 [fixtures.json](../csr_spec_v2_2/fixtures.json)。参考语义直接解释声明和 MVCC 记录。实际编译器、提交门和 etcd 序列化器在穷举时捕获线上请求格式。真实 etcd 交叉复核的条件事务两侧均为只读 Range。

有限模型中的 modrev 是键内版本序位。跨键只比较各键自身的版本，签发期版本只锚到相应策略键。状态域涵盖保持、变更、恢复与从缺失到创建。域内不含删除或重新创建现有键。已提交与冲突属于拒绝重新写入的状态。I2 对所有比较通过状态检查账本等值，即使同一状态也同时违反 I1。

| 契约 | 策略 | 初始状态 | 全域可达状态对 | 拟提交计划 | 计划后枚举对 | 比较通过对 | S0 差异 | I1 / I2 / I3 | 回退计划 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C1_Rollback_ContentID | Minimal_Witness | 486 | 19,440 | 4 | 576 | 4 | 0 | 0 / 0 / 0 | 0 |
| C2_Scoped_SingleUse | Minimal_Witness | 1,152 | 65,610 | 9 | 3,312 | 14 | 0 | 0 / 0 / 0 | 0 |
| C3_Disjunctive_OneOf | Minimal_Witness | 432 | 17,496 | 25 | 3,200 | 100 | 0 | 0 / 0 / 0 | 0 |
| C4_Shared_Conjunct | Minimal_Witness | 324 | 11,664 | 54 | 3,456 | 432 | 0 | 0 / 0 / 0 | 0 |
| C4_Shared_Conjunct | First_Satisfying | 324 | 11,664 | 54 | 3,456 | 288 | 0 | 0 / 0 / 0 | 0 |
| C4_Shared_Conjunct | Bounded_Minimal_cap2 | 324 | 11,664 | 54 | 3,456 | 336 | 0 | 0 / 0 / 0 | 24 |
| C5_Sigstore_Warn | Minimal_Witness | 432 | 17,496 | 24 | 3,072 | 96 | 0 | 0 / 0 / 0 | 0 |
| C5_Sigstore_Warn | First_Satisfying | 432 | 17,496 | 24 | 3,072 | 64 | 0 | 0 / 0 / 0 | 0 |
| C5_Sigstore_Warn | First_Satisfying_WarnFirst | 432 | 17,496 | 24 | 3,072 | 96 | 0 | 0 / 0 / 0 | 0 |
| C6_Receipt_Export | Minimal_Witness | 216 | 4,860 | 8 | 576 | 8 | 0 | 0 / 0 / 0 | 0 |

按策略计共 **280** 个计划、**27,248** 个计划后状态对，其中 **1,438** 对满足实际 wire 比较。原实现 S0 差异 **0**，I1 / I2 / I3 违例分别为 **0 / 0 / 0**。重复策略的同一对会分别计入。

| 变异 | 删除的比较键 | 检出 | 违例 I1 / I2 / I3 | 最小反例中的变更 |
|---|---|---|---:|---|
| M1_drop_leaf | /calendar/window | 是 | 2 / 2 / 0 | /calendar/window rev 1 → 2 · no_satisfied_justification |
| M6_drop_ledger_guard | /release_ledger/r1 | 是 | 8 / 4 / 8 | /release_ledger/r1 rev 0 → 2 · same_request_body_digest |
| M3_drop_spent | /single_use/g1 | 是 | 14 / 14 / 14 | /single_use/g1 rev 0 → 2 · grant_consumed |
| M2_drop_revoked | /revoked/g1 | 是 | 100 / 100 / 0 | /revoked/g1 rev 0 → 2 · grant_revoked |
| M4_drop_export | /release/provenance | 是 | 0 / 4 / 0 | /release/provenance rev 1 → 2 · published |
| M5_drop_receipt | /verification_receipts/r1 | 是 | 4 / 8 / 0 | /verification_receipts/r1 rev 1 → 2 · untrusted_evidence |

六个变异检出 **6/6**。反例优先最少变更键，再按违例数和固定域顺序选择。原始 JSONL 保留每个反例的完整 S0 / S1、删去的 wire 比较、拟写账本与独立判决。

真实 etcd v3.5.5 交叉复核 **18/18** 一致，覆盖每契约一条正常和一条阻断轨迹，以及每个变异的最小反例。另有 **2/2** CREATE 语义复核。C1 的阻断轨迹实际执行了 D0 → D1 → D0，内容恢复后旧 ModRevision 比较仍失败。

## V2 · Sigstore 全排列延迟诊断

V2-A 紧邻执行，六种排列各四轮。V2-B 每臂有 120 ms 间隔，六种排列各两轮。每轮运行相同六步，四步发出提交事务。E2E 和事务区间以轮为成对 Bootstrap 区组，种子 20270310、10,000 次重采样，p95 取最近秩。非事务列只用有 Txn.If 的请求，包含拒绝请求的版本见原始汇总。

| 组 | 臂 | E2E n | E2E p50 / p95（ms，95% CI） | Txn n | Txn p50 / p95（ms，95% CI） | 非事务 p50 / p95（ms） | >100 ms | 边界账本字节 / 比较键数 |
|---|---|---:|---|---:|---|---:|---:|---|
| V2-A | CSR-Spec v2 | 144 | 16.16 [16.02, 16.80] / 76.65 [57.37, 85.76] | 96 | 15.78 [13.40, 18.56] / 76.90 [62.40, 81.83] | 4.93 / 27.34 | 0 | 50B×96 / 6×96 |
| V2-A | Handwritten_FlatCache | 144 | 16.19 [15.36, 19.48] / 81.38 [57.02, 93.05] | 96 | 18.80 [15.44, 19.97] / 83.45 [57.63, 88.95] | 4.57 / 20.17 | 1 | 50B×96 / 6×96 |
| V2-A | FullReverify_Correct | 144 | 16.10 [15.88, 16.79] / 67.85 [58.98, 83.30] | 96 | 18.18 [15.24, 20.70] / 63.99 [58.36, 122.68] | 5.03 / 8.00 | 2 | 50B×96 / 6×96 |
| V2-B | CSR-Spec v2 | 72 | 16.83 [15.72, 22.42] / 87.73 [71.06, 93.29] | 48 | 19.17 [17.21, 24.25] / 82.67 [79.47, 524.69] | 5.27 / 30.42 | 1 | 50B×48 / 6×48 |
| V2-B | Handwritten_FlatCache | 72 | 16.23 [15.52, 18.97] / 71.33 [63.46, 74.88] | 48 | 19.50 [14.83, 20.39] / 66.31 [58.43, 97.22] | 5.00 / 6.40 | 0 | 50B×48 / 6×48 |
| V2-B | FullReverify_Correct | 72 | 16.15 [15.54, 17.10] / 81.22 [70.60, 98.63] | 48 | 18.42 [12.37, 29.48] / 75.92 [65.07, 175.27] | 5.67 / 29.03 | 1 | 50B×48 / 6×48 |

| 组 | 臂 | 位置 1 / 2 / 3 Txn p50（ms） | 按上一臂分层 Txn p50（ms） | 快照读 RPC | 新 TCP 连接 |
|---|---|---:|---|---:|---:|
| V2-A | CSR-Spec v2 | 18.01 / 14.48 / 14.23 | FIRST 18.01（n=32）；FullReverify_Correct 13.33（n=32）；Handwritten_FlatCache 16.71（n=32） | 144 | 360 |
| V2-A | Handwritten_FlatCache | 18.92 / 19.37 / 15.59 | CSR-Spec v2 20.23（n=32）；FIRST 18.92（n=32）；FullReverify_Correct 15.79（n=32） | 144 | 360 |
| V2-A | FullReverify_Correct | 13.38 / 19.78 / 22.43 | CSR-Spec v2 19.66（n=32）；FIRST 13.38（n=32）；Handwritten_FlatCache 27.07（n=32） | 144 | 360 |
| V2-B | CSR-Spec v2 | 20.28 / 17.76 / 21.62 | FIRST 20.28（n=16）；FullReverify_Correct 21.96（n=16）；Handwritten_FlatCache 16.29（n=16） | 72 | 180 |
| V2-B | Handwritten_FlatCache | 13.35 / 20.86 / 17.26 | CSR-Spec v2 20.31（n=16）；FIRST 13.35（n=16）；FullReverify_Correct 20.01（n=16） | 72 | 180 |
| V2-B | FullReverify_Correct | 18.42 / 17.22 / 19.95 | CSR-Spec v2 27.37（n=16）；FIRST 18.42（n=16）；Handwritten_FlatCache 14.34（n=16） | 72 | 180 |

旧三循环的 Sigstore 事务中位数与尖峰为 CSR-Spec v2 37.58 ms（尖峰 18/80），Handwritten_FlatCache 18.06 ms（尖峰 3/80），FullReverify_Correct 19.96 ms（尖峰 6/80）。平衡排列两组均未复现原中位数翻倍。加间隔后仍有尖峰，且对照未直接跟踪单次后端提交锁的时刻，因此观测支持原差异对调度或运行时条件敏感，尚不足以归因于 100 ms bbolt 锁相。监测到的后端 commit 与 WAL fsync 聚合计数已封存。v3.5.5 的 100 ms 默认值见 [etcd 源码](https://github.com/etcd-io/etcd/blob/v3.5.5/server/mvcc/backend/backend.go#L31-L34)。

三臂经同一 RealEtcd HTTP/1.1 JSON 网关，均为每个实测 RPC 新建 TCP 连接。逐步骤的路径、连接数、range 数、put 数和 wire 比较数在两组中分别一致。Python 侧无需建立独立 gRPC session，服务端网关内部连接不在本次测量范围。

## V3 · Algorithm 1 源码核对快照

gate.py SHA-256 为 214c41fe0ded2a6ea242dec4ede49965efea804dc4fa204791381b27970a2578。CommitGate.execute 位于第 39–167 行。

| 顺序 | 行号 | 源码核对 |
|---:|---|---|
| 1 | 48–73 | 先校验所请求的保证、验证器密钥、请求标识和键模板，并计算规范请求体摘要。 |
| 2 | 75–85 | 单次快照读完声明键和控制键。账本已存在时先处理冲突或幂等返回。 |
| 3 | 86–87 | 仅在账本未提前终止时检查撤销。撤销键存在就拒绝。 |
| 4 | 88–105 | 依次检查一次性消费、授权身份和收据认证，然后构造原始求值帧。 |
| 5 | 107–135 | 按后端与命名空间刷新缓存，定义从同一快照求值的叶子函数。 |
| 6 | 137–148 | 先构造强制比较键集合 M，再求见证并写入返回解释。证明不成立就拒绝。 |
| 7 | 151–167 | 读取账本导出值，组装锁与写集合，执行提交前钩子和一次 Txn.If。比较失败返回拒绝。 |

强制集合 M 总含 ledger 和 revoked，按契约加入 grant、single_use 的 spent、认证收据、账本导出引用的状态键和 evidence 键。M 在见证选择前构造，与见证支持取并集后转成 MOD 比较。proof 与 predicates 在第 146 行写入调用者收到的审计结果。默认账本仅写 action 和 grant，按配置附加导出值及 body_digest 的 req_digest。一次性消费另在同一事务写 spent 记录。

Week 4 与 v2.1 的两种缓存策略共享同一套 Conforma/Bandit 缓存实现，每臂每轮创建独立字典。全量重验关闭缓存命中。实测共有三个不同六步夹具，Conforma、Kargo 与 Sigstore。Week 4 每夹具重复四轮，v2.1 分别重复 16、20、20 轮。V2 两组均只复用一个 Sigstore 夹具。

上述逐项核对表可直接作为 Algorithm 1 的源码基准。工作区中未找到独立论文稿，稿件逐行核对目前无可核验对象。

环境为 Python 3.11.5、etcd v3.5.5。实验与汇总共 58.3 秒。原始记录 SHA-256 为 7af5acba698ba5b5e33ca4114e9e2e28d2e92268bd70b27870d023c84233c409。
