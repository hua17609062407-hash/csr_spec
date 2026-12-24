# CSR-Spec v3 预注册实验规格书：提交时授权与账本导出完整性（P0-A / P0-B / P1-A / P1-B）

**版本与日期**：`v3.0-prereg`（2026-12-24）  
**目标会议**：ASE 2027 Research Track（全文截止 `2027-03-10 AoE`）  
**核心研究问题（主线重构）**：
- **RQ1（充分性与分离机制）**：如何从同一份发布证据契约，为异构授权条件、声明的账本导出义务与消费/幂等约束自动编译充分的 `Txn.If` 比较集与完整写集合？当授权仍然成立但导出事实变化时，仅保护授权依据为何会导致 `Auth=True, Export=False`？
- **RQ2（分层保障与价值隔离）**：在同等外部语义与可见性下，单源编译器（Compiler）、独立翻译验证器（Independent Validator）与上游原生差分预言机（Native Oracle）各自能预防/检出哪一层错误、各自会合法漏掉哪一层错误（TCB 边界）？
- **RQ3（输出完整性与并发/成本权衡）**：不同粒度的输出承诺（仅授权、带快照版本号的历史观察、提交时逐组告警/导出、提交时粗粒度告警）如何改变真实策略上的最小见证收益、并发竞争下的安全有效吞吐（safe goodput）及跨请求热缓存安全边界？

---

## 0. 硬性约束与审计红线（不可违背）

1. **冻结核心零改动**：`csr_spec_v2/` 下 8 个已冻结核心文件必须严格保持 **`core_engine_diff_loc == 0`**。运行前后均须校验历史封存哈希：
   - `csr_spec_v2_freeze.json`（`abe443b1...`）与 `gate.py`（`214c41fe...`）
   - `w5_freeze.json`（`79ede55f...`）、`v2_1_freeze.json`（`e4a79bd4...`）、`v2_2_freeze.json`（`raw: 7af5acba...`）
   - 全部历史归档 JSONL/报告哈希不得发生变化。
2. **代码隔离**：所有 v3 新增实验代码、独立验证器扩展、手写基线扩展与运行脚本全部置于 **`csr_spec_v3/`**；冻结的 `csr_spec_v2/`、`csr_spec_v2_1/`、`csr_spec_v2_2/` 保持只读。
3. **纯本地、零外部 AI**：全程本地运行，**云 API 调用 = 0、LLM 调用 = 0**；使用固定版本本地工具链：`etcd v3.5.5`、Conforma `ec v0.10.69`、Cosign `v2.6.1`、OCI Distribution `v3.1.2`、Kargo `0928db6d`、Sigstore `policy-controller` `36603894`。
4. **反作弊与如实披露铁律**：
   - **严禁将构造夹具冒充原生字段**：每个测试案例必须显式标注 `origin ∈ {"native_upstream", "native_supplement", "constructed_external_export"}` 并分层汇总；
   - **严禁将拒绝/中止计入“输出正确”**：所有错误率必须同时报告分子与适用分母（仅在成功写入账本的提交上计算陈旧导出率）；
   - **严禁混算不变量违例**：严格区分 `I1`（授权违例）、`I2_strict`（**授权成立但账本导出值错误**：`Auth=True ∧ Export!=Expected`）、`I2_all`（全通过状态账本不等）、`I3`（消费/幂等覆写）与 `I4`（完整写集合/拒绝零写入违例）；
   - **如实报告原生警告能力**：先在固定版本的 Sigstore Go `policy-controller` (`36603894`) 上实测验证其 `warn` 模式是否直接返回结构化警告列表；若原生测试入口仅返回布尔/原因列表，则明确标注“由原生每组验证结果派生”，绝不伪装成原生告警文本；
   - **双盲匿名规范**：新生成的 `v3_freeze.json` 与报告中仅使用仓库相对路径，**禁止出现个人用户名或绝对宿主目录路径**。

---

## E0 · 历史 118 次 `Txn.If` 事务最小见证逐条核验补证（~5 秒）

**目的**：闭合冷审 Reviewer #2 对 `Section V-A` 的核查意见（原报告仅写“对照了 118 个事务”，原始 JSONL 未逐条输出 118 个事务 ID、成功/中止状态与离线最小性比对结果）。

- **输入**：只读加载 `reports/csr_spec_v2_w1a_raw.jsonl`（114 次事务：`92` 成功含 `12` `response_lost`、`22` 中止）与 `reports/csr_spec_v2_w1b_raw.jsonl`（4 次事务：`2` 成功、`2` 中止）。
- **动作**：对全部 **118 次发出的 wire `Txn.If` 事务**逐条重建最小见证集合（结合各契约强制控制键），与实际发出的 `compares` 逐条比对。
- **必报输出**：
  - 逐条记录（`record: "e0_txn_audit"`）：`batch ∈ {"w1a", "w1b"}`、`unit_id`、`attempt_id`、`outcome`、`succeeded: bool`、`wire_compare_count`、`expected_min_count`、`exact_match: bool`；
  - 汇总：总数（118）、成功数（94）、中止数（24）、与离线最小见证完全一致数（`?/118`），以及 W1-A 22 次中止按实际变更键的精确分类（确认 `18` 状态变更 + `4` 单次消费竞争）。

---

## E1（P0-A）· 真实平台输出承诺与“授权 vs. 账本导出完整性”实证（核心实验）

### 1.1 形式化待检不变量（覆盖完整 `(C, L, P)` 线协议事务）

设同一快照修订为 $S$，事务执行前的 `etcd` 状态为 $T$，请求 $q$ 与契约 $K$ 固定，实际序列化的 `Txn.If` 比较条件为 $C$，拟写账本值为 $L$，事务完整写集合为 $P$（含成功分支 `then` 与失败分支 `else`）。待验证充分性目标：

$$\operatorname{Reach}(S, T) \land C(T) \;\Longrightarrow\; \underbrace{A_K(q, T)}_{\text{I1}} \;\land\; \underbrace{\bigl[\operatorname{ExportFields}(L) = E_K(q, T)\bigr]}_{\text{I2}} \;\land\; \underbrace{F_K(q, T)}_{\text{I3}} \;\land\; \underbrace{\bigl[P = \operatorname{ExpectedWrites}_K(q, T)\bigr]}_{\text{I4}}$$

- **`I1`（授权有效）**：状态 $T$ 下参考语义仍允许提交；
- **`I2_strict`（授权正确但导出陈旧）**：`I1` 成立（$A_K(q, T)=\text{True}$），但实际写入账本的提交时承诺导出字段 $\operatorname{ExportFields}(L) \neq E_K(q, T)$；
- **`I3`（首次写入/防重放）**：单次消费键未消费、幂等账本键未被覆写；
- **`I4`（写集合完整与失败零写入）**：成功分支写集合与预期完全相等（无漏写 `spent`、无写错键、无额外越权写），且拒绝/中止/`cas=False` 时在 `etcd` 真实回读确认 **0 字节写入**。

### 1.2 四级输出承诺（Output Commitments，同一输入与时序下对比）

| 承诺等级 | 账本导出语义 | 预期所需额外保护 |
|---|---|---|
| **`O0_auth_only`** | 仅写入 `{action, grant}`（原 v2 基线） | 无需额外导出键 |
| **`O1_snapshot_audit`** | 写入求值期观察到的告警/来源摘要，**并显式绑定 `observed_at_revision = rev(S)`**（历史观察语义，不承诺提交时现势性） | 无需额外比较键（诚实区分历史观察与提交时事实） |
| **`O2_commit_per_group`** | 承诺提交时 $T$ 每个受声明导出事实的精确值（Sigstore：每个 `warn` 组的合规标志 `warn_flags`；Kargo：胜出晋级依据/来源注解；Conforma：实测 `ec` 收据摘要 + 独立可变发布来源元数据） | 必须保护全部导出字段依赖键（即使位于未选中的授权分支） |
| **`O3_commit_any_warn`**（Sigstore 专属） | 仅承诺提交时粗粒度布尔值 `has_any_warning`（是否存在至少一个触发告警的 `warn` 组） | 对比两种实现：<br>① **`O3_static_fields`**（冻结 v2 `ledger_fields` 静态全锁所有 `warn` 键，保守正确）；<br>② **`O3_witness_aware`**（`csr_spec_v3` 析取输出见证规划器：若快照已有 $\ge 1$ 个 `warn` 组失败，仅锁其中 1 个失败组即可保真 `has_any_warning=True`；若全部通过，则须锁全部 `warn` 组以保真 `False`！） |

### 1.3 四组对照臂（全部在真实 `etcd v3.5.5` 上执行真实写入 + `commit_rev` 回读验证）

1. **`Full_ReadSet`**：锁定快照全读集 + 控制键；
2. **`Auth_Only_Witness`**：仅锁定授权最小见证 + 基础控制键（**在 `O2`/`O3` 下明确标注为故意缺乏导出保护的欠保护对照，不作为功能等价的性能竞争者**）；
3. **`CSR_Spec_AuthExport`**：由单源契约同时编译授权见证 + `ledger_fields` 导出依赖 + 控制键（同承诺等级下再细分子策略：`First_Satisfying`、`First_Satisfying_WarnFirst`、`Bounded_Minimal(cap=256)`，以及 `O3` 下的 `O3_witness_aware`）；
4. **`Handwritten_Correct`**：复用/扩展 `Handwritten_FlatCache` 风格，在同一输出承诺下手工维护与契约等价的完整比较键集与账本写入逻辑。

### 1.4 三个真实平台轨道（Track A / B / C）+ 独立验证器实契约扩展（Track D）

- **Track A · Sigstore `policy-controller`（`36603894`）**：
  1. **原生告警能力预检**：先在固定 Go 源码（`36603894`）上用最小 Go 探针检查 `warn`-mode 评估返回的原生字段（`warnings` / `reasons` / `verified`），如实记录到报告与 JSONL。
  2. **双样本层**：
     - **冻结原生集（`origin="native_upstream"` / `"native_supplement"`）**：覆盖原有全部 **49** 个通过用例（含 `S006` 正反两向：原通过→提交前失败，以及一个原失败 `warn` 组→提交前变为通过），在 `O0 / O1 / O2 / O3` 四级承诺下执行真实 `etcd` 写入与回读；
     - **新增结构补充集（`origin="native_supplement_v3"`，8 例，单独统计）**：预注册 8 个通过原生 Go 探针获取真值的新场景，专门覆盖：① 多 authority `warn` 组（单组内含 2–3 个 authority）、② 混合 `warn` + `enforce`、③ `enforce` 与 `warn` 跨策略共享 authority、④ 多 `warn` 组中恰有 1 组或 2 组失败（用于精确分离 `O2` 与 `O3_witness_aware`！）、⑤ 无匹配策略（`no_match_mode=warn`）。
  3. **每案例 5 种实测 `etcd` 变体时序**（隔离命名空间、先固定快照 $S$、生成计划、注入可控写后独立计算状态 $T$ 的参考判决与期望输出、执行真实 `Txn.If` 写入并在对应 `commit_rev` 回读账本与消费键）：
     - `R0_no_mutation`（无变化：均应提交且回读一致）；
     - `R1_unused_sibling`（仅修改未选中授权分支且非导出键：Witness 臂提交，`Full_ReadSet` 误中止）；
     - `R2_auth_invalidate`（破坏授权必需键：所有保护授权的臂均原子中止、回读 0 写入）；
     - `R3_export_only`（**核心检验**：授权仍为 `True`，仅修改 `warn` 组状态或导出元数据 → 验证 `Auth_Only_Witness` 真实提交且回读出现 **`Auth=True, Export=False` 陈旧账本**，而 `CSR_Spec_AuthExport`、`Handwritten_Correct`、`Full_ReadSet` 原子中止、0 陈旧写入）；
     - `R4_same_value_new_rev`（$a \to b \to a$ 恢复到同值新 `ModRevision`：观察 `MOD` 版本守卫行为，区分值等价与修订推进）。

- **Track B · Conforma 真实密码学端到端链路（`ec v0.10.69` + Cosign `v2.6.1` + OCI `v3.1.2` + 真实 `etcd`）**：
  - 在原有 W1-B 真实镜像签名/验证/HMAC 回执/不可变 `@sha256` 拉取链路基础上，加入一个由独立发布元服务维护、可独立变化且被下游发布记录读取的**发布来源/工单证明键**（如 `/release/provenance_ref`，明确标注 `origin="constructed_external_export"`，与真实 `ec` 回执字段区分）。
  - 执行 `R0 / R2 / R3_export_only / R4` 真实 `etcd` 写入与回读（及成功后的不可变镜像拉取确认），实证展示：即使真实 `ec` 回执与镜像 digest 完全有效（`Auth=True`），`R3_export_only` 下 `Auth_Only_Witness` 会将陈旧来源写入真实 `etcd` 账本，而 `CSR_Spec_AuthExport` 原子中止并阻止陈旧发布记录落地。

- **Track C · Kargo 原生晋级（`0928db6d`）**：
  - 覆盖修正映射后的全部 **10** 个真实通过用例（`origin="native_upstream"` / `"native_supplement"`），对比 `O0`（仅 `{action, grant}`）与 `O2`（导出晋级审计记录：批准/胜出上游证据来源字段 + 独立可变发布注记，分别标注原生派生字段与构造外部字段），在真实 `etcd` 上执行 5 种变体时序与回读验证，量化 Kargo `OneOf` 在导出审计义务下的锁集变化与陈旧账本拦截。

- **Track D · 独立翻译验证器（`independent_spec_v3.py`）扩展到真实平台契约**：
  - 继承 `v2.2` 独立性铁律（**纯 Python 标准库，0 导入 `csr_spec_v2` / `csr_spec_v2_1`**），并升级检查四项完整不变量 **`I1`、`I2_strict`、`I2_all`、`I3`、`I4`（完整写集合 + 失败分支 0 写入）**。
  - **覆盖范围**：
    1. 保留原 `C1–C6` 6 份片段回归校验（确认 0 退化）；
    2. **新增直接校验真实平台导出契约**：从真实 Conforma（`O2`）、Kargo（3 个代表性结构族：`OneOf` 多上游、`All` 多上游、显式批准 + 上游混合，`O0` 与 `O2`）与 Sigstore（4 个代表性结构族：单/双 `warn`、混合 `warn+enforce`、多 authority `OR`、共享 authority，`O0`、`O2`、`O3`）共 **8 份真实平台契约**，在显式公布的有限状态域上穷举验证实际序列化产生的 `(C, L, P)`，并在真实 `etcd v3.5.5` 上对代表性正常轨迹与 `Auth=True, Export=False` 变异反例执行**真实写入 + 回读交叉验证**（不再仅做只读 Range）。

### E1 必报指标
- 按平台与 `origin` 分层报告：`unauthorized_commit_rate`（I1）、`stale_export_commit_rate`（`I2_strict`：分子=授权成立但回读账本导出错误的提交数，分母=所有 `Auth=True` 并发/变体测试数，并单列所有成功提交数作分母）、`write_set_violation_rate`（I4）、`overwrite_rate`（I3）、`spurious_abort_rate`（授权与承诺输出在 $T$ 仍完全正确却 `cas=False`）；
- Sigstore `49` 例（及官方 `45` 例）与 `8` 个补充例在 `O0 / O1 / O2 / O3_static / O3_witness_aware` 五种配置下的总比较键次、节省键次、存在缩减的案例数、以及 `First_Satisfying` vs `WarnFirst` vs `Bounded_Minimal` 的键集差异；
- Track D 真实平台契约的独立穷举汇总表（初态数、计划数、计划形状数、后继对数、比较通过对数、`I1 / I2_strict / I3 / I4` 违例数、实时 `etcd` 写入回读交叉核验数）。

---

## E2（P0-B）· 对称 `2×2` 消融：单源编译器 × 独立验证器 × 分层映射预言机

**目的**：正面回答 Reviewer #2 的核心质疑（R2.2 & R2.3）——彻底拆分**单源编译器**、**独立翻译验证器**与**上游原生差分测试**各自预防或发现哪些错误，且公平评估“手写实现 + 独立验证器”的能力与额外规格维护成本。

### 2.1 实验矩阵（四臂同输入、同外部语义、同 `etcd` 线协议、同缓存与重试）

| 臂 | 计划生成方式 | 独立验证器（`independent_spec_v3`） | 外部原生差分检查（仅作分层对照，不混入单臂计数） |
|---|---|---|---|
| **Arm A** | `Handwritten`（手写比较与写入逻辑） | OFF | 单独记录 |
| **Arm B** | `CSR-Spec Compiler`（单源契约自动生成） | OFF | 单独记录 |
| **Arm C** | `Handwritten` + 独立维护的参考契约 | ON | 单独记录 |
| **Arm D** | `CSR-Spec Compiler` | ON | 单独记录 |

> **公平性要求**：Arm C 中，手写实现同样输出真实序列化的 `(C, L, P)` 交给**同一个** `independent_spec_v3` 检查器；同时如实记录 Arm C 为了启用该检查器而必须额外编写/同步维护参考契约文件的 LOC 成本（与 Arm B/D 共享单份契约形成透明对比）。

### 2.2 四层预注册故障/对照注入算子（按缺陷根因 + 契约族去重汇总，绝不刷案例总数）

| 注入层 | 预注册算子（含真实历史错误 + 合成变异 + 阴性对照） | 理论归属与核验目标 |
|---|---|---|
| **L1 · 平台→契约映射层（6 个根因）** | ① **真实历史错误重放**：Kargo `longestSoak` 字段路径错读；<br>② 缺省值错配（缺失字段误作 `True`）；<br>③ 时间/窗口单位错配；<br>④ 作用域键错配；<br>⑤ Sigstore `warn`/`enforce` 模式反转；<br>⑥ 策略布局丢失一个策略组。 | **TCB 诚实边界检验**：编译器与契约→事务验证器**合法地漏掉**（均只见已映射契约）；须由**上游原生 Go 差分预言机**检出。 |
| **L2 · 契约→计划编译层（7 个根因）** | ① `drop_winning_leaf`（漏锁胜出分支叶子）；<br>② `drop_export_dep`（**`M4`-类**：在真实平台导出契约上漏锁导出依赖，授权测试全过但 `I2_strict` 违例）；<br>③ `drop_revoked`；<br>④ `drop_spent`；<br>⑤ `drop_ledger_guard`；<br>⑥ `wrong_key_alias`（比较键别名拼错指向无关路径）；<br>⑦ `stale_modrev`（使用了过期的历史修订号）。 | 区分两类数据：<br>• **正常运行时**：Arm B/D 因单源自动生成而**按构造直接排除**上述手写易错面（0 违例），Arm A 注入即漏过，Arm C 由验证器拦截；<br>• **编译器自身故障模拟**：向编译器后端注入同类缺陷，验证 Arm D 的独立验证器能否在不信任编译器的前提下 100% 检出！ |
| **L3 · 写入集合与返回语义层（5 个根因）** | ① `wrong_export_value_written`（`C` 全对，但写入账本的导出值取错字段/常量）；<br>② `wrong_ledger_target_key`（写到错误账本路径）；<br>③ `missing_spent_write`（`single_use` 事务漏写消费标记）；<br>④ `extra_unauthorized_write`（事务附带未声明的额外 key 写入）；<br>⑤ `idempotent_replay_as_fresh`（将 `already_committed` 幂等返回误标为新提交触发下游）。 | 检验 `I4` 完整写集合检查、真实 `etcd` 回读与跨请求历史检查器对“比较条件没错但写操作/返回出错”的检出率。 |
| **L4 · 保语义 / 保安全阴性对照（4 个根因，防误报检验）** | ① `compare_clause_reordering`（`Txn.If` 比较项重排）；<br>② `equivalent_json_encoding`（账本字段键序/空白差异但语义等价）；<br>③ `alternative_sufficient_witness`（选出另一条同样满足契约的合法见证，例如 `First_Satisfying` vs `Minimal_Witness`）；<br>④ `redundant_conservative_compare`（多加一条无害冗余比较，如 `Bounded_Minimal` 回退或 `Full_ReadSet`）。 | **严格误报检验**：验证器必须对 ①–③ 报 **0 安全误报**（证明验证器检验的是**语义充分性**而非死板字节比对）；对 ④ 标记为“安全通过，仅保守降低可用性”，不误报安全违例。 |

### E2 必报指标
- 四臂（A / B / C / D）+ 上游原生差分层在 L1 / L2 / L3 / L4 全部 **22 个预注册根因**上的完整检出矩阵（按根因计数 + 按契约族计数，单列“仅由编译器排除”、“仅由验证器检出”、“仅由原生差分检出”、“任一机制均未检出”）；
- L4 阴性对照的**误报数（须为 0）**；
- 独立验证器的逐契约检查耗时（`ms`，p50 / p95）与最小可读反例样本；
- Arm C（Handwritten + Validator）维护外部参考契约的额外 LOC 与同步变更点统计（与单源编译对比）。

---

## E3（P1-A）· 真实 `etcd v3.5.5` 并发竞争与安全有效吞吐（Safe Goodput）

**目的**：直接检验 RQ3——“更小的比较集”在真实多线程并发写竞争下，究竟能换来多少**安全有效提交吞吐（safe goodput）**，以及加入导出保护（`O2` / `O3`）后并发收益如何变化。

1. **先报静态共享键频率**：统计冻结 Kargo（26 例）与 Sigstore（80 例）真实契约中，跨析取/合取分支共享状态键的实际出现比例（如实报告，不夸大）。
2. **真实 `etcd v3.5.5` 并发负载设计**（固定种子 `20270310`）：
   - **客户端并发度**：`concurrency ∈ {1, 4, 16}` 个并发提交工作线程；
   - **重试策略**：每条发布请求配统一重试预算 `max_retries = 3`（每次 `cas=False` 后重新拉取快照并重算见证/导出），同一请求序列喂给各策略臂；
   - **独立轮次**：每组配置跑 **5 轮**独立实验（每轮隔离命名空间、固定持续请求批大小，例如每轮 48–64 次发布请求，总计约 2–3 分钟内可控完成），按独立轮次计算均值/中位数与 95% 区间；
   - **4 种定向后台写竞争模式（背景写线程以可控速率注入变更）**：
     - `C_unused_sibling`：高频改写未选中的冗余兄弟分支键（检验 Witness vs `Full_ReadSet` 的正向收益）；
     - `C_warn_churn`：高频改写 Sigstore `warn`-mode authority 键（在 `O0`、`O2`、`O3_static`、`O3_witness_aware` 下直接观测并发吞吐与陈旧告警率的三难权衡！）；
     - `C_export_churn`：中频改写独立导出元数据键（如 `/release/provenance_ref`，对比 `Auth_Only_Witness` 高吞吐但产生陈旧账本 vs `CSR_Spec_AuthExport` 零陈旧账本的真实吞吐代价）；
     - `C_shared_hotspot`：高频改写共享依赖拓扑中的热点非共享键 vs 共享键（检验 `Minimal_Witness`/`Bounded_Minimal` vs `First_Satisfying` 在真实竞争下的有效提交率差异，同时验证“高热点单键 vs 低变动双键”的代价边界）。
3. **对比策略**：`Full_ReadSet`、`Auth_Only_Witness`（标注欠保护对照）、`AuthExport_First`（或 `WarnFirst`）、`AuthExport_BoundedMin`。
4. **必报指标**：
   - **安全有效吞吐（safe valid commits/sec）**：仅统计 `I1 ∧ I2_strict ∧ I3 ∧ I4` 全满足的提交（陈旧账本提交**不计入**安全吞吐，单列为 `stale_export_commits`！）；
   - `spurious_abort_rate`（提交前状态仍满足授权与承诺输出，但因过度锁键而 `cas=False`）；
   - `mean_retries_per_valid_commit`；
   - `E2E completion p50 / p95 (ms)`（按独立轮次报告波动区间）。

---

## E4（P1-B）· 跨请求交错历史、幂等载荷范围与控制键删除/重建边界（~15 秒）

**目的**：直接回应 Reviewer #2 的 R2.4 与答辩问题 #3/#4，把此前“每次新建 `CommitGate` 的单次计划验证”补齐为有历史的跨请求实证与显式边界界定。

在**同一个持久化 `CommitGate` 实例 + 真实 `etcd v3.5.5`** 上执行以下 6 组双请求/多请求交错轨迹（每组均与冷重算和独立历史参考模型比对）：
1. **`H1_warm_cache_hit_parity`**：请求 $q_1$ 预热缓存后，状态未变或 $a\!\to\!b\!\to\!a$ 恢复时发出 $q_2$，验证热缓存复用与冷重算 100% 一致；
2. **`H2_policy_key_rotation`**：$q_1$ 预热后轮换策略版本或签名信任根公钥，验证 $q_2$ 绝不误用旧缓存，按新状态重算并拒绝/中止；
3. **`H3_lost_response_idempotent_retry`**：$q_1$ 写入成功但模拟 `response_lost`，随后重发相同 `request_id` 与相同规范载荷的 $q_1'$ → 返回 `already_committed`（**不触发新的下游写/消费**）；
4. **`H4_same_id_payload_scope`**：重发相同 `request_id` 但分别篡改：① **已列入 `body_digest` 的关键字段**（如 `target_env`）→ 必须报 `conflict`；② **未列入 `body_digest` 的非关键元数据字段**（如 `trace_note`）→ 明确实测并记录契约当前行为，为正文显式说明“幂等保护仅覆盖声明的规范载荷字段”提供直接证据；
5. **`H5_single_use_cross_request`**：两个不同 `request_id` 串行与并发争抢同一 `single_use` 授权，验证恰好 1 次提交且消费键永久阻断第二次；
6. **`H6_control_key_delete_recreate_boundary`（诚实边界实测）**：在真实 `etcd v3.5.5` 上对已写入的 `/single_use/<grant>` 键执行**显式 `DELETE` 删除**后再发起第二次提交，实证记录 `MOD == 0` / `CREATE == 0` 在无墓碑（tombstone）且允许删除控制键时的失效行为——从而以实测证据坐实论文的形式化前提：“控制键（`spent`、`revoked`、`ledger`）必须属于单调只追加/禁删命名空间（或配合墓碑/世代号管理），否则单次 `Txn.If` 无法区分从未消费与删后重建。”

---

## 自动判定门禁与诚实报告规则

| 门禁 | 检验条件 | 触发异常时的处理 |
|---|---|---|
| **G0 · 冻结完好** | `core_engine_diff_loc == 0`，全部 v2 / w5 / v2.1 / v2.2 历史哈希前后一致 | 任何非 0 立即中止，绝不覆盖历史数据 |
| **G1 · E0 闭环** | 118/118 历史事务全部产出逐条核验记录，精确分解成功/中止与 `18+4` 竞态 | 如发现任何一条非最小计划，必须如实上报并标注 |
| **G2 · E1 实证分离** | 在 `R3_export_only` 上如实记录 `Auth_Only_Witness` 与 `CSR_Spec_AuthExport` 的 `I2_strict` 差异及回读账本 | 若某平台原生字段不支持独立可变导出，明确标注构造边界，绝不编造 |
| **G3 · E2 零误报与真实 TCB** | L4 阴性对照安全误报 = 0；L1 映射错误由原生差分检出、不被契约验证器谎报检出 | 若验证器对 L4 产生任何误报，必须记录为“结构一致性检查器”而非“语义检查器” |
| **G4 · E3 统计透明** | 按独立轮次报告 CI；陈旧账本提交严格排除出 `safe_goodput` 分子 | 如某竞争模式下 `O2` 使吞吐退化回 `Full_ReadSet`，如实作为“完整性 vs 并发”主发现报告 |

---

## 归档输出（拉取至 `D:\csr_spec\阶段日志\v3\`）

1. `csr_spec_v3_raw.jsonl`（全量逐条原始记录：E0 118 条事务核验、E1 四级承诺×三平台×五时序实时 `etcd` 写入回读 + Track D 真实平台独立穷举、E2 `2×2` 22 类根因矩阵、E3 并发竞争逐轮原始计时与计数、E4 6 组跨请求交错记录）
2. `csr_spec_v3_report.md`（结构化汇总表、每项必报指标、最小可读反例样本、原生 Go 警告预检原文与完整运行环境说明）
3. `v3_freeze.json`（含本规格书 SHA-256、所有 `csr_spec_v3/*.py` SHA-256、历史冻结清单复核哈希、`core_engine_diff_loc == 0` 断言、以及纯相对匿名路径清单）
