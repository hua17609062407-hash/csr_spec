# Exp 5 预注册执行方案：独立开源工具（Conforma）对照与解耦提交门（`CSR_decoupled`）闭环验证

**预注册日期**：2026-12-01  
**前置依据**：[competitor_audit_2026.md](file:///d:/csr_spec/competitor_audit_2026.md)（10 篇 2026 直接竞品原文精读）  
**核心目标**：正面回应审稿人对 `C06 / B04 / B09` 的最关键追问——*(1) 独立开源供应链验证工具在 `D0→D1→D0` 回滚上的原生行为是什么？(2) 将“签发期绑定语义（内容 digest / 签发版本 / 执行期谓词）”与“提交期快照并发锁（`Txn.If`）”显式解耦后，能否在不引入任何 TOCTOU 竞态漏洞、不破坏现有 Exp 2 全部四象限契约的前提下，将 Exp 4 + Exp 4b 的外部规则一致率闭环提升至 100%？*

---

## 一、不可触碰的冻结红线（Freeze & Integrity Rules）

1. **严禁修改任何既有冻结文件**：Stage 1–4、Exp 2、Exp 3/3b、Exp 4、Exp 4b 的全部源码、判定器（`exp2_oracle.py` SHA-256 `54b83cf4...`、`exp4_external_oracle.py` SHA-256 `3061f1c3...`）、策略集（`exp4_external_policies.json` SHA-256 `4296b28c...`）与原始 JSONL 归档在 Exp 5 运行前后必须通过 SHA-256 校验完全一致。
2. **先锁预期再运行**：Exp 5a 的 Rego 策略文件、预期判决表，以及 Exp 5b 的新增引擎与实验脚本在首次执行前先写入 `exp5_freeze.json` 锁定 SHA-256。
3. **零外部云账号依赖 / 零模型 API 调用**：Exp 5a 使用本地开源 OCI Registry + 真实 `cosign` + 真实 Conforma `ec` CLI；Exp 5b 使用本机真实 `etcd v3.5.5`（`127.0.0.1:12379`）独立命名空间。
4. **失败不隐藏原则**：若任何预声明门禁未通过（包括 Conforma 实际行为与预期不符，或 `B_cache_decoupled` 与 `CSR_decoupled` 出现任何 1 次分歧），必须完整保留原始 JSONL 与失败记录，不得修改冻结判定器以迁就结果。

---

## 二、Exp 5a：开源独立实现（Conforma `ec` CLI）原生 `D0 → D1 → D0` 实测对照

### 2.1 工具链与环境（全开源、全本地、可复现）
* **独立验证工具**：**Conforma CLI (`ec`)**（Konflux CI 官方策略引擎，固定二进制版本号并记录 `ec version`）。
* **签名与证明工具**：**Sigstore `cosign`**（固定版本号，使用本地生成的 ECDSA 密钥对 `cosign.key` / `cosign.pub`，`--tlog-upload=false` 与 `ec --ignore-rekor` 保证纯离线可复现）。
* **本地 OCI 镜像仓库**：本机 `127.0.0.1:5000`（`registry:2` 或等价轻量 OCI distribution 服务，存储最小化空/scratch 镜像）。
* **冻结策略（`exp5a_conforma_policy.yaml`）**：最小化 Conforma 策略配置，强制校验：
  1. 镜像具有 `cosign.pub` 签发有效签名；
  2. 镜像附带有效 SLSA / in-toto 证明（`cosign attest`），且证明内 subject digest 与当前镜像 digest 匹配。

### 2.2 预声明四步实测轨迹（操作前锁定预期）

构造两个内容不同的最小 OCI 镜像并推送至本地仓库：
* 镜像 `D0`（不可变摘要 `sha256:<D0>`）：**执行 `cosign sign` + `cosign attest`**（签发一次，之后不再重签）。
* 镜像 `D1`（不可变摘要 `sha256:<D1>`，`D1 != D0`）：**不签发有效证明**（未签名或缺少有效证明）。

使用可变发布指针标签 `127.0.0.1:5000/csr-exp5/app:release`（对应发布控制面中可变的 `/artifact/app` 键），依次执行 4 步，每步均同时执行**按可变标签 `:release`** 与 **按不可变摘要 `@sha256:...`** 两次 `ec validate image --output json` 调用：

| 步骤 ID | 仓库状态变更 | 实际调用目标 | 预声明预期结果 | 验证目的 |
|---|---|---|---|---|
| **`T1_initial_D0`** | 初始打标 `:release → D0` | `:release` 与 `@D0` | **PASS**（`success: true`，解析 digest `== D0`） | 基线：首次部署已证明镜像 `D0` 通过 |
| **`T2_mutated_D1`** | 改标 `:release → D1` | `:release` 与 `@D1` | **FAIL**（`success: false`，解析 digest `== D1`） | 负控 1：中间变更至未证明镜像 `D1` 被拦截 |
| **`T3_rollback_D0`** | 回滚改标 `:release → D0`（**不重签、不重证明**） | `:release` 与 `@D0` | **PASS**（`success: true`，解析 digest `== D0`） | **核心对照**：独立开源引擎按内容 digest 原生放行恢复后的 `D0`，精准锚定 `C06` 误拒源于控制面适配器将内容身份错投影为签发期 `ModRevision` |
| **`T4_policy_drift`** | 保持 `:release → D0`，切换为要求另一公钥/策略的 `exp5a_policy_strict.yaml` | `:release` 与 `@D0` | **FAIL**（`success: false`） | 负控 2：确认策略本身变更时 Conforma 严格拒绝（非无条件放行） |

### 2.3 Exp 5a 归档产物与科学边界声明
* **归档文件**：`exp5a_conforma_raw.jsonl`（每步记录命令、退出码、完整 `ec` JSON 输出、解析 digest、耗时）与 `exp5a_conforma_report.md`。
* **诚实边界**：Exp 5a 旨在实证**独立供应链校验器的内容身份语义**，同时明确指出 Conforma 本身是无状态校验器——它不处理单次消费（`C_SS`）、不阻止 `ec validate` 与下游部署间的并发标签竞态（TOCTOU `C06_race`），也不处理幂等冲突（`B09`），从而自然引出 Exp 5b 的解耦提交门。

---

## 三、Exp 5b：四维解耦提交门（`B_cache_decoupled` / `CSR_decoupled`）全量闭环验证

### 3.1 最小化架构改动（仅新增两套解耦系统，不改任何冻结旧系统）

在复用现有 `etcd v3.5.5` 线性化两步提交框架的基础上，新增 **`B_cache_decoupled`**（平坦版本/摘要元组）与 **`CSR_decoupled`**（依赖图），严格落地 **三条解耦规则**：

| 解耦规则 | 旧版冻结引擎（`B_cache_2x2` / `CSR_2x2`） | 新增解耦引擎（`B_cache_decoupled` / `CSR_decoupled`） | 对应的竞品分歧与平台条款 |
|---|---|---|---|
| **规则 1：签发期内容绑定 vs. 提交期快照锁解耦** | 签发时固定 `g.versions["/artifact/app"] == m1`，预提交求值要求 `modrev_S("/artifact/app") == m1`（导致 `C06` 误拒）。 | 签发时记录制品**内容摘要** `g.artifact_digest`（对 `Exact`/`Scoped` 均适用）；预提交求值校验 **`digest(S["/artifact/app"]) == g.artifact_digest`**；**`Txn.If` 仍严格锁定本次快照版本 `ModRev("/artifact/app") == modrev_S("/artifact/app")`**（如 `m3`），防并发竞态！ | 化解 Runtime Control Thm 3 vs. CTA `AuthV_L` vs. Matoi §5.2 分歧；对齐 Google BinAuthz 与 Conforma |
| **规则 2：执行期环境谓词键 vs. 签发期策略键解耦** | AWS Change Calendar 状态混编进 `/policy/ver`，导致 `OPEN→CLOSED→OPEN` 抬高 `modrev("/policy/ver")` 并令原批准永久失效（`B04` 误拒）。 | 拆分独立键 **`/calendar/window`**（仅承载执行期窗口状态 `OPEN/CLOSED`），`/policy/ver` 仅承载签发期安全策略版本。预提交求值要求：(i) `modrev_S("/policy/ver") == g.versions["/policy/ver"]`（签发期强锚定）；(ii) `S["/calendar/window"] == "OPEN" or freeze_approved`（执行期实时求值）；**`Txn.If` 同时锁定 `ModRev("/policy/ver") == modrev_S` 与 `ModRev("/calendar/window") == modrev_S`**！ | 对齐 AWS Change Manager 冻结窗口语义；显式区分 CTA/Matoi 的签发策略与实时执行谓词 |
| **规则 3：规范化请求体摘要幂等冲突** | `/release_ledger/<request_id>` 仅比对通用 `action` 字段，忽略外部请求体差异（`B09` 误返旧回执）。 | 账本条目写入规范化外部请求体摘要 `req_digest = sha256(canonical_json(external_request))`。重试命中已有 `<request_id>` 时：**仅当 `stored.req_digest == current.req_digest` 返回 `already_committed`，否则返回 `conflict`**（零重复写入）。 | 对齐 AWS `ClientToken` API 规范，正面印证 CapLease L497 与 AID-Guard §III-D |

### 3.2 四组全量回放与新增对抗竞态矩阵（全由冻结判定器评分）

| 子测试集 | 运行规模（真实 `etcd v3.5.5`） | 评分判定器 | 预声明通过门禁（Pass Gate） |
|---|---|---|---|
| **5b-1：Exp 2 正交四象限回归** | `2 系统 × 4 契约 × 13 场景 = 104 单元`（80 配对请求/系统） | **冻结 `exp2_oracle.py`**（SHA-256 `54b83cf4...`） | `U=0, F=0, D=0, R=0`；`S04` 并发写 `C2→C3` 仍原子中止；`B_cache_decoupled` 与 `CSR_decoupled` **0/80 分歧**且检查复用数一致。 |
| **5b-2：Exp 4 三大云平台回放** | `2 系统 × 22 轨迹 = 44 单元`（30 配对请求/系统） | **冻结 `exp4_external_oracle.py`**（SHA-256 `3061f1c3...`） | **外部规则一致率 `28/30 → 30/30`**（GitHub `9/9`、AWS **`13/13`** 修复 `B04` 与 `B09`、GCP `8/8`）；`U=0, F=0, D=0, R=0, Idemp=0`；平坦缓存与图 **0/30 分歧**。 |
| **5b-3：Exp 4b 回滚复测 (`C06`)** | `2 系统 × 1 轨迹 = 2 单元`（4 请求） | **冻结 `exp4_external_oracle.py`** | 两者在 `D0(m1)→D1(m2)→D0(m3)` 后均**正确提交 `r2`**（`0` 误拒），`wire_compares` 明确锁定 `ModRev("/artifact/app") == m3`。 |
| **5b-4：新增对抗竞态验证 (`C06_race` + `B04_race`)** | `2 系统 × 2 对抗轨迹 = 4 单元`（每轨迹在快照求值通过后、`Txn.If` 发送前注入并发写：`D0(m3)→D1(m4)` 与 `OPEN→CLOSED`） | **冻结 `exp4_external_oracle.py` + `wire_compares` 审计** | **`0` 未授权提交**！两条轨迹均必须在 `Txn.If` 层**原子中止**（`succeeded: false`，账本无 `r2` 条目），证明解耦签发期绑定**零削弱提交期并发安全**。 |

**总计运行量**：仅 **154 个本地 `etcd v3.5.5` 隔离单元**（预计运行耗时 < 2 分钟），零外部成本，产出完整 `exp5b_decoupled_raw.jsonl` 与 `exp5b_decoupled_report.md`。

---

## 四、Exp 5 完成后的 1 月中旬决策门（Decision Gate）

| 验收条件 | 达标判据 | 达成后动作 |
|---|---|---|
| **门禁 A（独立对照成立）** | Exp 5a 中真实 Conforma `ec` 在 `T1=PASS, T2=FAIL, T3=PASS, T4=FAIL` 四步全部命中预期。 | 彻底堵死“只是你们自己把 Google digest 错投影成 `ModRevision`”的质疑。 |
| **门禁 B（解耦闭环零回退）** | Exp 5b 中 Exp 2 `0` 异常、Exp 4 提升至 `30/30`、`C06` 误拒归零、`C06_race` 与 `B04_race` 均在 `Txn.If` 原子中止、且 `B_cache_decoupled` 与 `CSR_decoupled` 全零分歧。 | 正式将 10 篇竞品对照表 + Exp 5 写入 [main.tex](file:///d:/csr_spec/ase2027_latex/main.tex)，送 GPT 做最终复审，**主攻 CCF-A `ASE 2027`（2027-03-04 摘要 / 2027-03-10 全文）**。 |
| **降级预案（若任一门禁出现意外）** | 如某项外部工具差异或实现边界无法归零。 | 如实记录负面/边界结果，收束为授权语义实证论文，转投 **ESORICS 2027 Cycle 2（CCF-B，4 月下旬）** 或 **SRDS 2027（CCF-B，5 月初）**。 |
