# Exp 4 外部公开审批规则的真实 etcd 盲跑回放

**完成 110/110 个隔离回放单元，包含 150 个请求尝试。** 等待人工终审。所有执行均在本机 etcd v3.5.5 临时命名空间完成，外部平台与模型 API 调用均为 0。

## 公开条文和回放边界

- **源 A · GitHub。** 陈旧审查规则绑定已审 diff 和 merge base。环境要求合格评审，并可禁止触发者自审。run/SHA 与环境 job 的范围来自公开的部署审查与 rerun 语义。同指令丢回执重试是本地账本试验。[分支保护](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) · [部署审查](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments) · [重新运行](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)
- **源 B · AWS。** 人工审批对应指定 Change Request 与 runbook。自动批准按模板和请求资格检查，还受 IAM 与标准变更冻结窗口约束。ClientToken 同参重送与异参冲突在回放中分别记账。[Change Manager](https://docs.aws.amazon.com/systems-manager/latest/userguide/change-manager.html) · [自动批准权限](https://docs.aws.amazon.com/systems-manager/latest/userguide/change-manager-auto-approval-access.html) · [请求 API](https://docs.aws.amazon.com/systems-manager/latest/APIReference/API_StartChangeRequestExecution.html)
- **源 C · Google Cloud Binary Authorization。** 签名证明绑定镜像 digest，同一证明可用于部署在不同位置或注册表中的相同镜像。[签名证明](https://docs.cloud.google.com/binary-authorization/docs/attestations) · [跨位置部署](https://docs.cloud.google.com/binary-authorization/docs/making-attestations) · [2019 年发布记录](https://docs.cloud.google.com/binary-authorization/docs/release-notes)
- 覆盖为 A/B 的请求级 Exact × Single-Use 投影和 C 的 Exact × Multi-Use 证明。回放把单 PR 合并、单待审 job 开始和单 Change Request 开始作为各自的消费单位，AWS 模板资格按请求求值。未观测的象限留空。

## 复现与真值独立性

- 冻结策略 SHA-256 为 `4296b28cb998f3df064c74f740dc6979ac9364c0a0980e1606433049ccdfa949`，独立判定器 SHA-256 为 `3061f1c3fc9268c86080de49d1614e007ca013fc736cbfef5603268eedce1ac6`。五组独立单元测试之后提交锁，再收齐所有真实 etcd 原始快照、事务和账本，最后对固定的原始证据进行判定。
- 五方复用 Exp 2 的原始引擎、命名适配和两步提交门。新增投影把外部批准锚点写入普通制品或策略键，GitHub 发行拒绝按无批准表示，旧版的本地句柄以撤销表示。回放材料都是根据公开条款构造的事件。外部平台自身的完整发布器与审批发行流程不在本轮执行范围内。
- 无谓重批只计外部真值仍允许原批准时提出的新审批请求。检查复用只计基础检查，图的 release-ready 派生复用单列。双消费直接按实时账本中的同一请求对象重复成功计数。异参重试误返已有回执单列为幂等不一致。
- 冻结引擎的幂等比较使用通用 action 字段。外部请求体的细节也写进独立审计，因此可看到通用投影对参数变化的表达边界。

## 外部政策源 × 系统

| 源 | 系统 | unauthorized_accepts | false_rejections | double_consumptions | unnecessary_reapprovals | 幂等不一致 | 基础检查复用 | 派生复用 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| A | Existence+TTL | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| A | B_strong | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| A | CSR_v1_3class | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| A | B_cache_2x2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| A | CSR_2x2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| B | Existence+TTL | 6 | 0 | 1 | 0 | 1 | 0 | 0 |
| B | B_strong | 0 | 1 | 0 | 1 | 1 | 0 | 0 |
| B | CSR_v1_3class | 0 | 1 | 0 | 1 | 1 | 6 | 0 |
| B | B_cache_2x2 | 0 | 1 | 0 | 1 | 1 | 2 | 0 |
| B | CSR_2x2 | 0 | 1 | 0 | 1 | 1 | 2 | 0 |
| C | Existence+TTL | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| C | B_strong | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| C | CSR_v1_3class | 0 | 3 | 0 | 3 | 0 | 6 | 0 |
| C | B_cache_2x2 | 0 | 0 | 0 | 0 | 0 | 9 | 0 |
| C | CSR_2x2 | 0 | 0 | 0 | 0 | 0 | 9 | 3 |

平坦缓存与图的实际接受、拒绝或幂等结果分歧按源统计为 A 0 次、B 0 次、C 0 次。

## CSR_v1_3class 的具体反例

| 源及轨迹 | 尝试 | 外部真值 | 实测 | 触发计数 |
|---|---|---|---|---|
| B04 冻结时阻塞，同一已批准请求等到窗口重新开放 | after_reopen | committed（external_conditions_satisfied） | rejected | false_rejections, unnecessary_reapprovals |
| B09 同 ClientToken 重传同参及异参 | different_parameters | conflict（same_request_id_different_parameters） | already_committed | idempotency_mismatches |
| C01 相同签名镜像的两次独立部署 | second | committed（external_conditions_satisfied） | rejected | false_rejections, unnecessary_reapprovals |
| C02 同 digest 从第二注册表再次部署 | second_registry | committed（external_conditions_satisfied） | rejected | false_rejections, unnecessary_reapprovals |
| C05 同 digest 的两条独立部署指令交错 | outer | committed（external_conditions_satisfied） | rejected | false_rejections, unnecessary_reapprovals |

源 C 的独立部署共享同一个版本锚定证明。旧版 Exact 只签发一次性见证，第二次发布无法表达该证明的多次使用。相同请求的丢回执恢复遵循单独的幂等路径。

正式回放前保留了一次投影检查的原始捕获。修正内容为构造 AWS 异参重试时保留未变的请求体字段。[投影检查原始捕获](../jianghua/exp4_external_policy/projection_check/exp4_external_policy_raw.jsonl)

[逐次真实事务、wire_compares 和 ledger_entry](exp4_external_policy_raw.jsonl) · [冻结条文和 22 条轨迹](../jianghua/exp4_external_policy/exp4_external_policies.json) · [独立判定器](../csr_spec_exp/experiments/exp4_external_oracle.py)
