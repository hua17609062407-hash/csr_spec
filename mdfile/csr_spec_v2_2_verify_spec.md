# CSR-Spec v2.2 终极收官微实验规格书（P1：独立契约→事务穷举验证 + Sigstore 6-排列诊断）

**目的**：在不改动任何已冻结历史归档与冻结 v2 核心（`csr_spec_v2_freeze.json`，`abe443b1...`）的前提下，用 **~2–4 分钟本地运行（零云 API、零 LLM 调用）** 一次性闭合二轮双审（Gemini `Weak Accept` + GPT `Borderline`）的最后两项实证缺口：
1. **V1（Cedar 风格独立契约→事务穷举正确性检查）**：响应 GPT “只补一个实验”最高优先级建议与 Gemini “为什么需要声明式 DSL”核心追问——不复用编译器叶子依赖表，从原始契约 JSON/YAML 与有限状态域独立判定合法性与账本导出值，对实际生成的 `Txn.If` 比较条件穷举所有仍满足 `cmp` 的可达后续状态，并注入 6 类错误变异体验证反例检出能力；
2. **V2（Sigstore 6-全排列平衡延迟诊断）**：响应 Gemini 对 Sigstore `Txn.If` 延迟翻倍（`37.6 vs 18.1 ms`，`18/80` 次 `>100 ms`）的追问，用全部 $3!=6$ 种平衡排列（+ 可选间隔对照）检验该差异是否来自原 3-循环顺序与 `etcd` `bbolt` 批提交锁相；
3. **V3（只读 `gate.py` 步骤核对快照）**：输出 `csr_spec_v2/gate.py` 的 SHA-256 与实际执行顺序摘要，确保论文 Algorithm 1 与公开代码逐行 0 偏差。

---

## 硬性约束（审计红线）

- **禁止修改冻结核心**：`csr_spec_v2/` 下 8 个已冻结核心文件必须保持 **`core_engine_diff_loc == 0`**；启动与结束均复核 `csr_spec_v2_freeze.json`（`abe443b1...`）、`v2_1_freeze.json`（`e4a79bd4...`）及全部历史归档哈希。
- **独立目录**：所有新代码置于 `csr_spec_v2_2/`。
- **零路径匿名污染提示**：新生成的 `v2_2_freeze.json` 中路径键尽量使用仓库相对路径（避免个人目录名前缀）。

---

## V1 · 独立契约→事务穷举正确性检查（Independent Semantic Verifier）

### 独立性铁律
编写独立参考语义模块 `csr_spec_v2_2/independent_spec.py`：
- **严禁导入** `csr_spec_v2.compiler`、`csr_spec_v2.witness`、`csr_spec_v2.gate` 或 `csr_spec_v2_1.witness_bounded`；
- **严禁读取**编译器生成的 `deps`、`read_set`、`compare_keys`、`locked_keys` 或解释树；
- **仅读取**原始契约 JSON/YAML 字典、原始 MVCC 键值状态 $S = \{k \mapsto (\mathrm{val}, \mathrm{modrev})\}$、请求 $q$（含规范请求体）、授权/收据输入，独立计算：
  1. `spec_decision(contract, S, q, inputs) -> {"status", "allows_commit", "ledger_value"}`（含撤销检查、幂等冲突/已提交判断、单次消费检查、grant/收据校验及 4 类绑定原语的递归布尔树求值）；
  2. `eval_wire_cmp(wire_compares, S) -> bool`（直接按 `etcd v3` `MOD == target` / `CREATE` 语义评估真实 `wire_compares`）。

### 契约片段选取规则（公开且覆盖全部语法特性，共 6 份）
1. **`C1_Rollback_ContentID`**：`content_identity`（含 $D_0(m_1)\!\to\!D_1(m_2)\!\to\!D_0(m_3)$ 回滚）+ `issuance_revision`（信任根/策略）+ `runtime_predicate`（日历窗口）+ `body_digest` 幂等；
2. **`C2_Scoped_SingleUse`**：复合 `scoped_envelope`（`namespace` + `replicas`）+ `single_use` 消费 + `revoked` 撤销键；
3. **`C3_Disjunctive_OneOf`**：Kargo 风格 `any_of(upstream_a, upstream_b, explicit_approval)` + `revoked`（替代分支与未用兄弟键）；
4. **`C4_Shared_Conjunct`**：跨分支共享键 `(A ∨ B) ∧ B` / 双策略共享 authority `AND-of-OR`（**同时测 `Minimal_Witness`、`First_Satisfying`、`Bounded_Minimal(cap=2)` 回退三策略**）；
5. **`C5_Sigstore_Warn`**：Sigstore 双策略含 `warn`-mode 分支 + 策略布局键（**同时测 `First_Satisfying`、`First_Satisfying_WarnFirst`、`Minimal_Witness`**）；
6. **`C6_Receipt_Export`**：Conforma 风格认证收据 + 账本导出字段（`resolved_digest`, `policy_sha256`, `public_key_sha256`, `raw_ec_json_sha256`）+ `body_digest` 幂等。

### 有限状态域与穷举校验
为每份契约公布显式有限状态域（每键取 2–3 个典型值覆盖合法/非法/替代合法/已撤销/已消费/篡改，以及区分签发期与变更/恢复期的 `modrev` 枚举）：
1. **初始快照全量枚举（$S_0$）**：对每个 $S_0$ 运行真实 `csr_spec_v2` 编译器与提交门（提取真实发出的 `Txn.If` `wire_compares` `cmp` 与拟写入账本 `L_out`），先校验初始判决与 `L_out` 是否与 `independent_spec.py` 100% 一致；
2. **拟提交计划可达状态穷举（$S_0 \to S_1$）**：对每个拟提交计划 `(cmp, L_out)`，穷举所有可达后续状态 $S_1$（`modrev` 单调不减，包含值不变但 `modrev` 递增的 $a\!\to\!b\!\to\!a$ 恢复），筛选所有满足 `eval_wire_cmp(cmp, S_1) == True` 的状态 $S_1$，验证三条不变量：
   - **I1（授权保持）**：`spec_decision(contract, S_1).allows_commit == True`；
   - **I2（账本导出一致）**：`spec_decision(contract, S_1).ledger_value == L_out`；
   - **I3（单次消费与幂等保护）**：若为 `single_use`，不存在已消费 $S_1$ 通过 `cmp`；若为 `body_digest`，不存在已写入账本 $S_1$ 通过 `cmp`。
3. **6 个定向错误变异体（验证检查器判别力）**：
   - `M1_drop_leaf`：从 `cmp` 中删除一个必需胜出叶子键（应违背 I1）；
   - `M2_drop_revoked`：删除撤销键比较（应违背 I1）；
   - `M3_drop_spent`：`single_use` 契约删除 `spent_key` 未消费比较（应违背 I3 / I1）；
   - `M4_drop_export`：删除支撑账本导出字段的状态键比较（应违背 I2）；
   - `M5_drop_receipt`：删除认证收据键比较（应违背 I1 / I2）；
   - `M6_drop_ledger_guard`：`body_digest` 契约删除账本键未写入比较（应违背 I3）。
4. **真实 `etcd v3.5.5` 交叉复核**：抽取至少 **18 对**代表性 `(S_0, S_1)`（每份契约至少 2 对正常/阻断 + 每个变异体 1 条反例）在真实 `etcd v3.5.5` 执行，验证 `eval_wire_cmp` 与真实 `etcd Txn.If` 100% 一致。

**必报指标（绝不只报通过率）**：
- 契约数、各契约状态域大小 $|S_0|$、拟提交计划数、总枚举状态对 `(S_0, S_1)` 数、通过 `cmp` 的状态对数；
- 正常实现（含 `Minimal_Witness` / `First_Satisfying` / `WarnFirst` / `Bounded_Minimal`）各不变量违例数（若发现任何真实 Bug 必须如实报告！）；
- 6 个变异体**各自的检出状态、违例不变量编号及 1 条最小可读反例 `(S_0, S_1, mutated_key, dropped_cmp)`**；
- （可选对照）对同一批契约的正确手写基线运行相同检查，说明“手写正确实现也能通过，但 `CSR-Spec` 可从原始契约自动对每个生成计划执行该验证”。

---

## V2 · Sigstore 6-全排列平衡延迟诊断（~30 秒）

使用 `Sigstore` 6 步受控夹具（`nested_fixture("latency")`）在真实 `etcd v3.5.5` 上重跑两小组对照（固定种子 `20270310`）：
- **V2-A（紧邻 6-排列）**：**24 轮 × 6 步 = `n=144`/臂（共 432 次）**，全部 $3!=6$ 种三臂排列各恰好出现 **4 次**并随机打乱顺序；
- **V2-B（带 120 ms 轮间间隔 6-排列）**：**12 轮 × 6 步 = `n=72`/臂（共 216 次）**，每臂 6 步结束后休眠 `120 ms`（超过 `etcd` 默认 `100 ms` `bbolt` 批提交间隔），全部 6 种排列各出现 **2 次**。

**必报指标**：
- 每臂：`E2E p50 / p95 [95% CI]`、`Txn.If p50 / p95 [95% CI]`、**非事务耗时 `(elapsed_ms − txn_ms)` p50 / p95**、`txn_ms > 100 ms` 尖峰计数、账本字节数、`wire_compares` 键数；
- 按 `arm_position ∈ {1,2,3}` 与 `prev_arm` 分层的 `Txn.If` p50；
- 检查三臂在客户端连接、HTTP/gRPC session 复用、或快照读请求数上是否存在任何实现差异（如实记录）。

---

## V3 · `gate.py` 只读执行顺序核对快照

在报告末尾只读记录 `csr_spec_v2/gate.py` 的 SHA-256、函数行号区间，以及：
1. 撤销键检查与拒绝的准确位置；
2. 强制比较键集合 $M$ 的完整构成（`ledger`、`revoked`、`spent`、`grant`、认证收据、账本导出字段依赖键等）；
3. 默认 `etcd` 账本写入字段清单 vs. `proof` 审计轨迹的返回/落盘位置；
4. 同时只读核对 `csr_spec_v2/week4_duel/bench.py` 与 `csr_spec_v2_1/latency.py` 的工具缓存共享方式与夹具独立场景数。

---

## 归档输出（拉取至 `D:\csr_spec\阶段日志\v2.2\`）

1. `csr_spec_v2_2_verify_raw.jsonl`
2. `csr_spec_v2_2_verify_report.md`
3. `v2_2_freeze.json`（含本规格书、`gate.py`、冻结 v2 核心 `abe443b1...` 复核结果、`independent_spec.py` 与原始 JSONL 的完整 SHA-256）
