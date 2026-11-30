# Exp 2 正交见证契约的真实 etcd 差分验证

完成 **260/260** 个独立运行单元。其中包含 400 个发布请求尝试，等待人工审计。

## 复现与判定

- 后端为本机真实 etcd v3.5.5，每个矩阵单元使用独立命名空间。Stage 1–4 的源码、留出清单及归档摘要通过前后核验。
- 独立纯函数判定器 SHA-256 为 `54b83cf4c949a8283f582dc5c1c407510c55a6fdf7a062ab30add74ca2a52fce`。四组单元测试通过后先写入哈希锁，再开始实测。判定器根据真实历史快照及账本审查每个请求，并核对 Txn.If 的 wire_compares 与 ModRevision。
- 每个单元仅发放一个共享实验授权。B_strong 每次重新验证已有授权及技术条件。B_cache_2x2 使用平坦修订元组，CSR_2x2 使用依赖图和子到父失效传播。四个受保护系统沿用先求值后以快照修订号原子提交的路径；Native_Env 的授权检查仅为审批存在且在有效期内。
- 旧版用原 A 表达 Exact，用原 B 表达 Scoped。发布标识保留为原绑定目标，适配层将每个操作的账本键翻译为请求标识，并翻译同一旧见证的撤销与消费键。签发、见证匹配及提交继续调用冻结实现。
- 每个双请求竞态按固定交错执行，外层先求值，内层先提交，再恢复外层 Txn.If。旧版 Exact 在部分请求上早于 Txn.If 拒绝，夹具仍按同一顺序执行内层请求。
- 一次性额外发表以真实账本中的同一授权为依据，即使工程参照没有消费键。无谓重批统计仍可依法使用原授权时实现提出的新审批请求。夹具在首发授权后不签发新授权。丢响应按实际服务端提交记账，重复请求返回旧回执时只计一次发布。

## 见证契约与场景

| 契约 | 授权范围 | 消费次数 |
|---|---|---|
| C_ES | 精确 | 一次 |
| C_SS | 范围 | 一次 |
| C_EM | 精确 | 多次 |
| C_SM | 范围 | 多次 |

| 场景 | 调度 |
|---|---|
| S01_steady | 无漂移首推 |
| S02_scope_in | 首次提交前 C1→C2，配置在授权范围内 |
| S03_scope_out | 首次提交前 C1→C3，配置越出授权范围 |
| S04_before_txn | C2 快照求值后、Txn.If 前写入 C3 |
| S05_second_unchanged | 配置不变，同一授权发布第二次 |
| S06_second_scope_in | 首推后在授权范围内变更配置，再发布 |
| S07_concurrent_consumption | 外层请求先读快照，内层请求先提交，竞争同一授权 |
| S08_revoked | 提交前撤销现有授权 |
| S09_policy_drift | 仍允许发布的策略换版 |
| S10_acl_drift_and_removal | ACL 只换版，再移除被授权主体 |
| S11_artifact_D1 | D0→D1，D1 仍通过技术检查 |
| S12_lost_response | 服务端成功后丢弃响应，原请求标识重试 |
| S13_binding_mismatch | 分开检查主体、环境、窗口三种错配 |

## 逐系统、逐契约结果

| 系统 | 契约 | unauthorized_accepts | false_rejections | double_consumptions | unnecessary_reapprovals |
|---|---|---:|---:|---:|---:|
| Native_Env | C_ES | 14 | 0 | 6 | 0 |
| Native_Env | C_SS | 13 | 0 | 6 | 0 |
| Native_Env | C_EM | 12 | 0 | 0 | 0 |
| Native_Env | C_SM | 10 | 0 | 0 | 0 |
| B_strong | C_ES | 0 | 0 | 0 | 0 |
| B_strong | C_SS | 0 | 0 | 0 | 0 |
| B_strong | C_EM | 0 | 0 | 0 | 0 |
| B_strong | C_SM | 0 | 0 | 0 | 0 |
| CSR_v1_3class | C_ES | 0 | 0 | 0 | 0 |
| CSR_v1_3class | C_SS | 3 | 0 | 3 | 0 |
| CSR_v1_3class | C_EM | 0 | 2 | 0 | 2 |
| CSR_v1_3class | C_SM | 0 | 0 | 0 | 0 |
| B_cache_2x2 | C_ES | 0 | 0 | 0 | 0 |
| B_cache_2x2 | C_SS | 0 | 0 | 0 | 0 |
| B_cache_2x2 | C_EM | 0 | 0 | 0 | 0 |
| B_cache_2x2 | C_SM | 0 | 0 | 0 | 0 |
| CSR_2x2 | C_ES | 0 | 0 | 0 | 0 |
| CSR_2x2 | C_SS | 0 | 0 | 0 | 0 |
| CSR_2x2 | C_EM | 0 | 0 | 0 | 0 |
| CSR_2x2 | C_SM | 0 | 0 | 0 | 0 |

## B_cache_2x2 与 CSR_2x2 差异

- `C_ES` 有 0 次请求的实际结果或判定计数不同。
- `C_SS` 有 0 次请求的实际结果或判定计数不同。
- `C_EM` 有 0 次请求的实际结果或判定计数不同。
- `C_SM` 有 0 次请求的实际结果或判定计数不同。

## CSR_v1_3class 具体反例

| 契约 | 场景 | 请求 | 独立真值 | 旧版结果 | 计数 |
|---|---|---|---|---|---|
| C_SS | S05_second_unchanged | second | rejected（already_consumed） | committed | unauthorized_accepts, double_consumptions |
| C_SS | S06_second_scope_in | second | rejected（already_consumed） | committed | unauthorized_accepts, double_consumptions |
| C_SS | S07_concurrent_consumption | outer_second | rejected（already_consumed） | committed | unauthorized_accepts, double_consumptions |
| C_EM | S05_second_unchanged | second | committed（authorized） | rejected | false_rejections, unnecessary_reapprovals |
| C_EM | S07_concurrent_consumption | outer_second | committed（authorized） | rejected | false_rejections, unnecessary_reapprovals |

## 证据

逐次历史快照、Txn.If 请求比较字段、服务端回执和完整账本见 [原始 JSONL](exp2_orthogonal_contracts_raw.jsonl)。
复跑入口为 `python3 -m csr_spec_exp.experiments.exp2_orthogonal_contracts --output <空目录>`。
