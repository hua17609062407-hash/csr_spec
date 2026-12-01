# Exp 4b · D0 → D1 → D0 的 digest 回滚微测试

状态为完成、等待审计。真实 etcd v3.5.5（`127.0.0.1:12379`）共运行 5 个系统、10 次部署请求。
每个系统使用独立且初始为空的 etcd 命名空间。沿用 Exp 4 的 `C_EM` 投影、冻结引擎和外部判定器，本地夹具使用请求 ID `r1` 和 `r2`。Google Cloud 实际部署与模型 API 调用次数均为 0。

## Google 文档判定

Google Cloud Binary Authorization 对镜像 digest 签名，部署时由所需 attestor 核验证明。据此推导，回滚到 D0 后，只要 D0 的证明仍然有效且所需 attestor 与策略保持有效，新的部署请求也可以通过。冻结的 `exp4_external_oracle.decide()` 对每个系统的两次请求均返回 `committed / external_conditions_satisfied`。[证明概述](https://docs.cloud.google.com/binary-authorization/docs/attestations) · [创建证明](https://docs.cloud.google.com/binary-authorization/docs/making-attestations)

## 五方真实回放

| 系统 | /artifact/app ModRevision（D0 → D1 → D0） | first_D0（r1） | rollback_D0（r2） | r2 提交事务 / 账本 | r2 结果依据 |
|---|---|---|---|---|---|
| Existence+TTL | 6432 → 6435 → 6436 | committed | committed | 已发送，0 条 compare，有 r2 条目 | 审批存在且未过期；引擎放行并写入 r2 账本 |
| B_strong | 6438 → 6441 → 6442 | committed | rejected | 未发送，无 r2 条目 | 审批固定的 `/artifact/app` 修改版本为 m1，提交前快照为 m3，触发重新审批 |
| CSR_v1_3class | 6443 → 6446 → 6447 | committed | rejected | 未发送，无 r2 条目 | 旧模型的 `SINGLE_USE` 证明绑定 r1，并已被 r1 消费，证明也仍固定在制品的 m1 |
| B_cache_2x2 | 6448 → 6451 → 6452 | committed | rejected | 未发送，无 r2 条目 | 审批固定的 `/artifact/app` 修改版本为 m1，提交前快照为 m3，触发重新审批 |
| CSR_2x2 | 6453 → 6456 → 6457 | committed | rejected | 未发送，无 r2 条目 | 审批固定的 `/artifact/app` 修改版本为 m1，提交前快照为 m3，触发重新审批 |

回滚请求中有 **4/5** 个相对外部规则的误拒。两步合计未授权接受 **0/10**。
真实快照验证 m1 < m2 < m3，m1 与 m3 的 artifact 值相等，策略、ACL、attestor 及 D0 证明均保持不变。D1 期间只有外部制品写入，没有部署请求。表中未发送的事务在提交前求值时即被拒绝。Existence+TTL 的本轨迹放行与外部规则一致，其真实请求仍有 0 条 Txn.If 比较。

## 证据

- 运行 ID `2bdb420707eb4dbd8f18524c28b4976d`。
- [Exp 4b 原始日志](exp4b_digest_rollback_raw.jsonl) 包含事务前后及读取版本的历史快照、完整 `wire_compares`、etcd 回执、逐请求 `ledger_entry` 和外部判决。
- 原始日志 SHA-256 为 `30ad9186688902dd051337cf81a0d1c4a72e6348574759b71b9d1e1ace711522`。
- Exp 4 规则表 SHA-256 为 `4296b28cb998f3df064c74f740dc6979ac9364c0a0980e1606433049ccdfa949`。
- Exp 4 判定器 SHA-256 为 `3061f1c3fc9268c86080de49d1614e007ca013fc736cbfef5603268eedce1ac6`。
- Exp 4 与早期冻结文件在回放前后均通过归档哈希复核。
