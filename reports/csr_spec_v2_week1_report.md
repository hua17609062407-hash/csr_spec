# CSR-Spec v2 · Week 1 编译器与真实发布链路

**Week 1 门禁 通过。** 真实 etcd 版本为 v3.5.5。历史阶段有 102 个工作区文件逐一复核，并通过继承的 Exp 6 完整性清单复核其余外部输入。

## W1-A 全量回归

| 检查 | 结果 |
|---|---|
| 真实 etcd 隔离单元 | 166/166 |
| Exp 2 四契约 | 两个缓存策略各 80/80，未授权接受、误拒、重复消费和不必要重批均为 0 |
| Exp 4 外部判决 | 两个缓存策略各 30/30，幂等差异为 0 |
| 平坦缓存与依赖图 | 真实配对 115 次，无分歧 |
| C06 与 Kyverno K01 | 恢复后提交，锁定恢复版本 m3 |
| S04 / C06_race / B04_race / K01_race / K05_race | 14/14 个受控状态变化在真实 Txn.If 原子中止 |
| Kyverno 普通判决 | 11/11。12 个真实隔离单元沿用 Exp 6 的单策略规模 |
| K06 | ABSTAIN_UNSPECIFIED，etcd 操作为 0 |

离线从解释树枚举候选支撑集合，与真实 wire compare 对照了 118 个事务。Kyverno 的两次例外放行均读取了基础规则的状态键，最终锁计划只包含胜出分支支撑键和必要控制键。静态检查确认被引用的 unobservable 键报 UNSUPPORTED_UNOBSERVABLE。

[W1-A 原始 JSONL](csr_spec_v2_w1a_raw.jsonl)

## W1-B Conforma 到账本及 OCI 拉取

四条预声明轨迹通过 4/4。E2E 4 含制品和信任策略两个竞态对照，合计 5 个隔离单元、7 次真实 Conforma v0.10.69 校验。

| 轨迹 | 实测结果 |
|---|---|
| E2E 1 | D0 真实 PASS，提交 r1 并按账本 digest 拉取 |
| E2E 2 | D1 真实 FAIL 且拒绝。回滚 D0 后沿用签名和证明，真实 PASS、提交 r2 并锁定 m3 |
| E2E 3 | 旧回执因公钥哈希变化被拒绝。新公钥的真实 FAIL 回执也被拒绝。两次均无提交事务和账本写入 |
| E2E 4 | 制品与策略分别在求值后更新。两次真实 Txn.If 均拒绝，账本无 r2 |

- `E2E_1_initial_D0` / `r1` 的账本关联原始 ec JSON SHA-256 `e00d84d26e63a73ad9704d70157d7179b55e8906e3551e4a0db3ac12a9164e1e`，并验证了实际拉取的 manifest 与 config digest。
- `E2E_2_rollback_D0` / `r2` 的账本关联原始 ec JSON SHA-256 `42cb40fe9b08abe2a2680c619bddf88ae261d58e81da645f5fa26c5099a068b4`，并验证了实际拉取的 manifest 与 config digest。

归一化回执由本次可信运行器使用独立的 HMAC-SHA256 密钥认证。密钥不作为实验数据发布。原始 JSON 的 SHA-256 可公开复核，回执改写测试均被拒绝。正式发布路径直接锁定持久化回执、制品镜像和策略快照，不需要人工审批键。

etcd 的保证止于已同步的制品镜像键。运行中的外部 OCI 标签可以独立变化。本次执行器从真实账本读取完整 `@sha256:...` 引用，实际按 digest 拉取并验证 OCI 内容。Conforma 与 OCI Registry 运行在独立环回命名空间，使用预注册本机端口 5000。

[W1-B 原始 JSONL](csr_spec_v2_w1b_raw.jsonl)

## 适配器 AST 审计

| 适配模块 | contract_decl_lines | adapter_field_loc | adapter_decision_branches | core_engine_diff_loc |
|---|---:|---:|---:|---:|
| exp2 | 356 | 4 | 0 | 0 |
| github | 74 | 10 | 0 | 0 |
| github_pr | 72 | 10 | 0 | 0 |
| aws | 138 | 12 | 0 | 0 |
| gcp | 58 | 8 | 0 | 0 |
| kyverno | 172 | 9 | 0 | 0 |
| conforma | 59 | 13 | 0 | 0 |

核心根据共享契约语法读取快照和求值。声明支持 JSON 与 YAML。冻结的核心行摘要用于后续差异审计。Week 1 只使用已知回放，Kyverno 不再使用 ConfiguredReadSet 子类。

## 硬门禁与证据哈希

- `adapter_zero_decisions` 通过。
- `w1a_regression` 通过。
- `w1b_end_to_end` 通过。
- `historic_freezes` 通过。
- `csr_spec_v2_w1a_raw.jsonl` SHA-256 为 `79ecc0f2d3c5970c6dcc8149c7994dbf51100efd949f232666a3fa93a4cfb95e`。
- `csr_spec_v2_w1b_raw.jsonl` SHA-256 为 `6f90c28ff4a9f3d4aca0f4b5f1abb68204b341adccfb2e421bfae47b0c14ed91`。

历史轨迹采用受控状态写入验证固定线性化次序。平台原生判决和资源观察范围保持各自来源的边界。
