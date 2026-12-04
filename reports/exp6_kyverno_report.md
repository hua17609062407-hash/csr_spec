# Exp 6 · 冻结绑定规则在 Kyverno CLI 上的留出验证

**COMPLETE_AWAITING_REVIEW**。Kyverno v1.18.2 的文档预期命中 13/13。真实 etcd v3.5.5 的普通判决与原生结果一致 11/11，补充竞态原子中止 2/2。K06 按 R6 保留为 AMBIGUOUS。

## 明确拒绝推断 K06 的消费次数

Kyverno 文档描述了每次 admission 请求的策略求值及 PolicyException 的适用条件。缺失的条款包括可跨请求追踪的持久授权标识、执行成功时是否原子消费该授权，以及同 token 重试时是否按规范请求体冲突或返回旧回执。K06 的两次 CLI 调用只测同一资源每次能否进入，在本实验中对该消费条款没有发放、提交或消费 etcd 授权。[工作机制](https://release-1-18-0.kyverno.io/docs/introduction/how-kyverno-works/) · [策略例外](https://release-1-18-0.kyverno.io/docs/guides/exceptions/)

## 文档判据与实测

| 步骤 | Kyverno JSON 判决 | etcd 结果 | 一致 |
|---|---|---|---|
| K01_initial | `pass` / allow | `committed` | 是 |
| K01_changed | `fail` / deny | `rejected` | 是 |
| K01_restored | `pass` / allow | `committed` | 是 |
| K02_rotated | `fail` / deny | `rejected` | 是 |
| K05_initial_open | `skip` / allow | `committed` | 是 |
| K05_closed | `fail` / deny | `rejected` | 是 |
| K05_reopened | `skip` / allow | `committed` | 是 |
| K01_race | `fail` / deny（并发变更后的原生对照） | `rejected` | 是 |
| K05_race | `fail` / deny（并发变更后的原生对照） | `rejected` | 是 |
| K03_staging_4 | `skip` / allow | `committed` | 是 |
| K03_staging_5 | `skip` / allow | `committed` | 是 |
| K04_staging_8 | `fail` / deny | `rejected` | 是 |
| K04_prod_4 | `fail` / deny | `rejected` | 是 |
| K06_repeat_1 | `skip` / allow | R6，消费判决留空 | — |
| K06_repeat_2 | `skip` / allow | R6，消费判决留空 | — |

`skip` 在本表表示命中明确的 PolicyException，或条件为假的拒绝规则没有执行。原始 CLI 退出码、完整 JSON 和适用规则消息保留在证据中。

## 规则映射与提交锁

| 案例 | 规则与绑定类 | 键 |
|---|---|---|
| K01 · artifact digest | R2 `CONTENT_IDENTITY` | `/artifact/app` |
| K01 · signature authority | R1 `ISSUANCE_PINNED_REVISION` | `/policy/ver` |
| K01_race · artifact digest | R2 `CONTENT_IDENTITY` | `/artifact/app` |
| K02 · public key in verifyImages | R1 `ISSUANCE_PINNED_REVISION` | `/policy/ver` |
| K03 · exception definition | R1 `ISSUANCE_PINNED_REVISION` | `/policy/ver` |
| K03 · replicas and namespace | R4 `SCOPED_ENVELOPE` | `/config/demo`、`/acl/staging` |
| K04 · replicas and namespace | R4 `SCOPED_ENVELOPE` | `/config/demo`、`/acl/staging`、`/acl/prod` |
| K05 · rule definition | R1 `ISSUANCE_PINNED_REVISION` | `/policy/ver` |
| K05 · window ConfigMap status | R3 `EXECUTION_TIME_PREDICATE` | `/calendar/window` |
| K05_race · window ConfigMap status | R3 `EXECUTION_TIME_PREDICATE` | `/calendar/window` |
| K06 · consumption and retry contract | R6 `AMBIGUOUS` | — |

冻结的 Exp 5 引擎及比较器源码变更为 0，新增引擎内 Kyverno 特例为 0。具体适配增量是 `ConfiguredReadSet.acquire` 将声明的执行期谓词键加入共享快照读集，以及夹具把 OCI digest、公钥变化、副本范围和 ConfigMap 状态投影到既有键。因此运行仍需要一个新桥接层，不能宣称完全零适配。普通回放每个单元至多成功一次，K05 的关闭和重新开放共用同一签发记录。见证消费只用于试验隔离，未计为 Kyverno 的 R5 证据。

- K01 恢复 D0 时，签发期制品版本为 6976，回滚后事务锁定版本 6979。
- K01_race 的变更键为 `/artifact/app`，`succeeded=False`，账本写入为 无。
- K05_race 的变更键为 `/calendar/window`，`succeeded=False`，账本写入为 无。

## 复核材料

角色 A 和 B 分别读取冻结输入并写独立原始流。两路完成后才合并，这是输入与执行的隔离，由同一实现者准备，不能计作独立人员复现。
Kyverno 运行于环回隔离网络，没有集群调用。K05 使用 CLI Values 注入 ConfigMap 状态。
规则书 SHA-256 为 `0656568b31115641b6da50211ddc86330a9241fdf8325b96a7c4ba1da4ffc647`。
冻结清单 SHA-256 为 `8a951849d0345c60053b25e3c6180431dcaf0950f1d4bf9c0b657c9d224fea2c`。
Kyverno 二进制 SHA-256 为 `791e5a4a68e50823f0c101761acfa7976f49c4c073a8b3d1e15b4461a4e21124`。
合并 JSONL SHA-256 为 `033a680721c95f3bfdbee0d4c220f86458d769d13bbef45cc877141a29d13e09`。[完整 JSONL](exp6_kyverno_raw.jsonl)

[镜像签名与 digest](https://release-1-18-0.kyverno.io/docs/policy-types/cluster-policy/verify-images/overview/) · [条件行为](https://release-1-18-0.kyverno.io/docs/policy-types/cluster-policy/preconditions/) · [CLI](https://release-1-18-0.kyverno.io/docs/subprojects/kyverno-cli/) · [v1.18.2 发布版本](https://github.com/kyverno/kyverno/releases/tag/v1.18.2)
