# Route X — 第 2 周决定性盲测协议：冻结 CSR-Spec v2 在未见上游 Kargo 上的首发迁移

**前置冻结门禁**：`csr_spec_v2_freeze.json`（SHA-256 `abe443b11ec14ef45d74a4a6f49aef570758511b37a2caddb6c28002f5807447`，冻结于 `2026-12-02T04:06:18Z`，`status: GO_WEEK1`）。  
**盲测铁律**：Kargo 官方仓库（`akuity/kargo`）在冻结校验通过后才克隆且源码尚未检出。**Pass 1（首次盲测）严禁修改 `csr_spec_v2` 8 个核心文件中的任何一行（`core_engine_diff_loc == 0`），严禁在 Kargo 适配器中编写任何放行/拒绝分支（`adapter_decision_branches == 0`）。**

---

## 一、机械纳入标准与上游原生 Go 真值封存（防挑例、零手写模拟器）

为彻底消除“单人挑例 / 作者自写模拟器”的有效性威胁，所有用例与真值必须遵循以下四步不可逆流水线：

1. **步骤 1（检出并锁定 Kargo 提交）**：
   - 从已克隆的 Kargo Git 对象检出 `HEAD` 并记录完整 commit SHA、Go 工具链版本与 `go.mod` 校验和，写入 `csr_spec_v2_w2_kargo_intake.json`。
   - 运行冻结校验脚本，确认 `csr_spec_v2_freeze.json` 中的全部 8 个核心文件（`core_sha256` & `core_line_sha256`）与 102 个历史基线文件零变更。
2. **步骤 2（机械纳入 Kargo 原生晋级/可用性测试集）**：
   - 在 Kargo 官方源码中定位控制 **Freight 可用性与 Stage 晋级准入** 的核心 Go 函数与官方单元测试（重点覆盖 `pkg/controller/freight/...`、`pkg/controller/stages/...`、`pkg/indexer/...` 或 `api/v1alpha1` 中处理 `RequestedFreight`、`AvailabilityStrategy` [`OneOf`/`All`]、`VerifiedIn`、`ApprovedFor`、`SoakTime`、`Warehouse` origin 匹配与拒绝路径的真实原生代码）。
   - **机械纳入标准（事前锁定，不得事后删题）**：
     - 纳入目标函数配套的**全部官方上游单元测试用例**中涉及“给定 Stage 策略 + 候选 Freight 状态 + 批准/验证/浸泡时间，判定该 Freight 是否允许晋级该 Stage”的所有独立用例；
     - 若官方单测缺少某个关键边界的组合（如多上游 `OneOf` 显式热修复批准、`All` 部分失效、`SoakTime` 尚未到期 vs. 到期、验证撤销/回退、Origin 不匹配），允许额外补充最多 6–8 条直接调用 **Kargo 原生未修改 Go 函数** 得出真值的边界用例，但**必须与上游原装单测用例分开计数、分开汇报**（严禁混池）。
3. **步骤 3（调用原生 Kargo Go 逻辑封存真值）**：
   - 通过轻量 Go harness 直接调用 Kargo **未修改的官方导出函数**（或 `go test -json` 捕获），对每条独立策略用例记录原生真值（`NATIVE_ALLOW` / `NATIVE_DENY` / `NATIVE_UNDETERMINED`）与上游返回原因，输出 `csr_spec_v2_w2_kargo_native_truth.jsonl` 并**先锁 SHA-256**！
   - **硬规则**：真值文件一旦封存，Pass 1 结束前严禁再改真值或删减用例。

---

## 二、Pass 1 严格首次盲测（核心零改动 + 适配器零分支）

仅凭 Kargo 公开规范与允许读取的配置字段，完成以下两项工作（记录完整工时与修改记录）：
1. 编写纯字段读取适配器 **`csr_spec_v2/adapters/kargo.py`**（必须通过 `audit_adapter_loc.py` 校验：**`adapter_decision_branches == 0`**，只提取 `freight_id`、`origin`、`verified_stages`、`verified_at`、`approved_stages`、`stage_sources`、`clock` 等类型化字段）。
2. 编写纯声明式 **`CSR-Spec v2` YAML/JSON 契约**，将 Kargo 的晋级语义映射到既有冻结原语（`all_of`/`any_of`、`content_identity`/`issuance_revision`/`runtime_predicate`/`scoped_envelope`、`consumption`/`idempotency`）。
   - **诚实弃权/不可表达规则**：若某条 Kargo 原生语义（例如 `SoakTime` 时间差算术、跨仓库/正则过滤、或未定义消费次数）无法用**冻结的 CSR-Spec v2 语法**无损表达，**禁止偷改核心引擎或塞进适配器**！必须明确标为 **`UNEXPRESSIBLE`** 或由编译器输出 **`ABSTAIN_UNSPECIFIED` / `UNSUPPORTED_GUARANTEE`**，并记录缺失的具体语言原语。

### 必含的两组高辨识度并发与最小见证测试（发挥 CSR-Spec v2 算法优势）
在真实 `etcd v3.5.5` 上对 Kargo 契约同步执行一组**成对的 `OneOf` 并发对照**（与普通原生准入测试分开统计）：
1. **`Kargo_OneOf_SiblingChurn`（非胜出分支并发抖动——最小见证锁亮点）**：Stage 要求 `OneOf([UpstreamA, UpstreamB])`。快照求值时 `UpstreamA` 未验证（失败分支），`UpstreamB` 已验证（胜出分支）。在求值后、`Txn.If` 发送前，向 `etcd` 注入对 **`UpstreamA`**（失败分支）的并发写入。
   - **预期**：由于 `UpstreamA` 不在最小见证集合 $W$ 内，**`CSR-Spec v2` 仍成功提交**（对比朴素全读集锁的虚假中止！）。
2. **`Kargo_OneOf_WinnerRace`（胜出分支并发撤销——并发安全底线）**：与上同条件，但在求值后、`Txn.If` 发送前，注入对 **`UpstreamB`**（胜出分支）的并发撤销/变更。
   - **预期**：`UpstreamB` 位于最小见证集合 $W$ 内，**真实 `Txn.If` 返回 `cas=False` 原子中止**，零越权账本写入！

---

## 三、Pass 1 必须公开汇报的六桶指标与工时/LOC 账本

Pass 1 结束后立即封存 **`csr_spec_v2_w2_kargo_pass1_raw.jsonl`**（含评分前捕获前缀 SHA-256），按 **独立策略用例**（与重试/并发排列分开计数）报告全部六桶结果：

| 指标桶 | 定义 | 说明 |
|---|---|---|
| **1. Correct Allow** | Native `ALLOW` 且 CSR-Spec `COMMIT` | 证明非“全拒绝系统” |
| **2. Correct Reject** | Native `DENY` 且 CSR-Spec `REJECT` | 证明准确拦截非法晋级 |
| **3. False Allow** | Native `DENY` 且 CSR-Spec `COMMIT` | **安全红线（目标 0）** |
| **4. False Reject** | Native `ALLOW` 且 CSR-Spec `REJECT` | 表达力/语义保守性缺口 |
| **5. Unexpressible / Abstain** | 冻结 v2 语法无法表达或静态检查器 `ABSTAIN` | 必须逐条注明缺失的语言原语 |
| **6. Native Undetermined** | Kargo 原生函数本身无明确准入判决 | 如实单列 |

同时公开 **AST / LOC 与工程审计表**：
- `contract_decl_lines`（Kargo 契约声明行数）
- `adapter_field_loc`（`kargo.py` 纯字段提取行数）
- `adapter_decision_branches`（**必须为 `0`**）
- `core_engine_diff_loc`（**Pass 1 必须为 `0`**，核验 `core_line_sha256` 全一致）
- 若 Pass 1 暴露出清晰的语言原语缺口（如缺少时间差运算符），**允许在封存 Pass 1 之后单独记录 Pass 2（最小核心扩展后的修复成绩）**，但论文必须把 **Pass 1 首次盲测成绩放在主表第一位**，Pass 2 单独标为事后修复！

---

## 四、第 2 周结束时的硬 Go / Stop 决策门（定生死）

| 判决 | 达成判据 | 下一步动作 |
|---|---|---|
| **GO（全速冲刺 ASE 2027 CCF-A）** | 1. **Pass 1 `False Allow == 0`** 且 `adapter_decision_branches == 0`、`core_engine_diff_loc == 0`；<br>2. 同一冻结核心在 Pass 1 即可声明式覆盖 Kargo 多数晋级策略（Correct Allow 与 Correct Reject 双侧均有实质命中，涵盖 `OneOf`、`All`、显式 `approval` 旁路）；<br>3. `Kargo_OneOf_SiblingChurn`（提交）vs. `Kargo_OneOf_WinnerRace`（`Txn.If` 原子中止）成对通过；<br>4. 任何剩余 `Unexpressible` / `False Reject` 均能归因到具体、可泛化的原语边界。 | 立刻进入 **第 3–5 周**：<br>• 第 3 周：接入第二个未见原生项目 **Sigstore `policy-controller`**（策略间 `AND` + 策略内 `OR`）；<br>• 第 4 周：完成 **实验三（对决懂策略的手写平坦缓存适配器 + 正确全量重验）**（配对正确性 + 封存策略变更维护代价 + 最终版真实复用延迟）；<br>• 第 5–6 周：切换至 **ASE 2027 官方 `IEEEtran` 10 页模板**，重写聚焦主文（诊断实验拆分另投），送独立终审冲刺 `2027-03-10` 截稿！ |
| **STOP（及时止损转 CCF-B）** | Pass 1 中多数 Kargo 策略无法用冻结核心表达（被迫大量改动核心或写手写分支），或无法稳定调用 Kargo 原生 Go 评估函数。 | 立刻停止通用工具 ASE 冲刺，保留已全部通过审计的 Exp 2–6 + W1-B Conforma 端到端链路，收束为高质量实证研究，稳投 **ESORICS 2027 Cycle 2（CCF-B，4 月底）** 或 **SRDS 2027（CCF-B，5 月初）**。 |
