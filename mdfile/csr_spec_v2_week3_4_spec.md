# Route X — 第 3–4 周终盘冲刺协议：Sigstore `policy-controller` 盲测 + 实验三（对决懂策略的手写平坦缓存基线）

**前置状态**：Week 1 冻结核心（`abe443b1...`）已通过 Kargo Week 2 首次盲测评估（Pass 1 `21/26`、0 误放、0 核心改动、0 适配分支、3/3 真实 `etcd` 最小见证竞态对照全过；事后仅修 1 处 `longestSoak` 字段名拼写即达官方上游 **18/18**、合计 **24/26**，余 2 例持续浸泡诚实弃权）。  
**核心原则**：继续**严禁修改冻结核心 `csr_spec_v2` 的 8 个文件**（`core_engine_diff_loc == 0`，沿用 `csr_spec_v2_freeze.json` `abe443b1...`），确保 Kargo 与 Sigstore 均共享同一冻结核心完成跨项目验证！

---

## 一、第 3 周（实验一 B）：第二未见原生项目 — Sigstore `policy-controller` 严格盲测

### 1.1 为什么 Sigstore `policy-controller` 与 Kargo 高度互补？
* **Kargo** 考验“单策略内 `OneOf` / `All` + 显式 `approval` 旁路 + 浸泡期”；
* **Sigstore `policy-controller`**（`sigstore/policy-controller` 官方 Go 仓库）考验**两层嵌套布尔组合**：
  - **外层 `all_of`（AND）**：镜像匹配的所有 `ClusterImagePolicy` 策略必须**全部通过**；
  - **内层 `any_of`（OR）**：每条 `ClusterImagePolicy` 内部的多个 `authorities`（如公钥 A、公钥 B、keyless Fulcio/OIDC 身份）只需满足**至少一个**；
  - 同时测试**同一镜像在不同信任配置/策略组下的判决差异**（注意：论文统计证据时将其与 Conforma 明确区分，标注共享 Sigstore 签名生态、作为独立的 K8s 准入策略评估实现计数）。

### 1.2 机械纳入与双阶段严格流程（与 Kargo 完全同构）
1. **锁定上游提交并机械纳入官方单测**：克隆 `sigstore/policy-controller`（在 `csr_spec_v2_freeze.json` 之后），锁定 commit SHA 与 Go 版本；机械纳入 `pkg/webhook` / `pkg/policy` 中评估多 `ClusterImagePolicy` × 多 `authorities`（含 key/keyless/attestation/glob 匹配与拒绝路径）的官方原生 Go 测试用例（如另补边界组合，与官方单测严格分开计数）。
2. **先封存原生 Go 真值**（`csr_spec_v2_w3_sigstore_native_truth.jsonl` + SHA-256）。
3. **Pass 1 首次盲测（`core_engine_diff_loc == 0`，`adapter_decision_branches == 0`）**：
   - 仅写纯字段读取适配器 `csr_spec_v2/adapters/sigstore.py`（AST 审计确认 0 决策分支）+ 声明式 `CSR-Spec v2` 契约（外层 `all_of` 嵌套内层 `any_of`）。
   - 同步在真实 `etcd v3.5.5` 上运行成对的**两层嵌套最小见证并发对照**：
     - **`Sigstore_AND_of_OR_SiblingChurn`**：Policy 1（`auth1` 失败、`auth2` 胜出）AND Policy 2（`auth3` 胜出）；在快照求值后并发修改未胜出的 **`auth1`** → 最小见证锁**仍成功提交**，同快照全读集锁**误中止**；
     - **`Sigstore_AND_of_OR_Policy2Revoke`**：求值后并发撤销 **`auth3`**（外层 `all_of` 必需分支）→ 真实 `Txn.If` **`cas=False` 原子中止**。
   - 保留完整 Pass 1 六桶成绩（以及消费/幂等请求下的 `ABSTAIN_UNSPECIFIED`），若事后发现字段名错读，与 Kargo 一样严格单列事后诊断。

---

## 二、第 4 周（实验三）：与“同样懂策略”的手写平坦缓存基线 + 正确全量重验对决

这是 **ASE 2027 决定工程说服力的最后一块拼图**（正面回答 GPT 实验三的三个问题）。

### 2.1 三方公平对决对象（共享同一原生证据、同一读集、同一真实 `etcd v3.5.5` 提交门）
1. **`CSR-Spec v2`（声明式编译版，flat 缓存）**：通过声明式 YAML/JSON 契约自动生成预提交求值、最小见证 `Txn.If` 锁与解释记录。
2. **`Handwritten_FlatCache`（强基线：同样懂策略的工程师手写平坦缓存适配器）**：拥有完全相同的策略知识、完全相同的缓存粒度与同一个原子提交门，但在每个平台手写条件判断与 `Txn.If` 锁构造（代表现实工程中“不引入契约编译器、直接手写适配代码”的最强对手）。
3. **`FullReverify_Correct`（全量重验对照）**：使用完全正确的解耦策略语义，但每次发布请求都关闭证据缓存、全量重跑校验（含真实 Conforma `ec` / Bandit / 策略检查），用于精确量化**最终版**的复用收益。

### 2.2 三项硬指标（全部事前封存测试集，零作弊）

| 指标维度 | 具体实验设计 | ASE 2027 期望的诚实结论 |
|---|---|---|
| **1. 配对正确性对照** | 在 **Exp 4（GitHub/AWS/GCP）+ Kargo + Sigstore** 全部留出策略上，逐例对比 `CSR-Spec v2` 与 `Handwritten_FlatCache` 的判决结果及 `Txn.If` 行为（含 `SiblingChurn` 与 `WinnerRace`），公开所有分歧及归因。 | 两者常规判决打平（或揭露手写全读集锁在 `OneOf`/`OR` 下的虚假中止）。 |
| **2. 策略演化维护成本（核心 ASE 亮点！）** | 事前封存 **8–10 项真实策略演化变更**（例如：① 新增一个 `OneOf` 上游 Stage；② 给某条 `ClusterImagePolicy` 新增第 3 个可选 `authority`；③ 将 `Exact` 改为 `Scoped` 副本上限；④ 给某 AWS 模板新增一个执行期维护窗口键；⑤ 切换消费模式 `Multi-Use → Single-Use`；⑥ 将某制品键从签发期版本切换为内容 digest），分别在 `CSR-Spec v2` 与 `Handwritten_FlatCache` 上实施修改，**机械统计**：<br>• 修改文件数 / 修改位置数（hunks）/ 修改 LOC（声明 vs. 平台代码 vs. 核心代码）；<br>• 同步更新锁定集合的遗漏风险（是否必须在求值逻辑与 `Txn.If` 锁构造**两处以上同步改动**，以及若只改求值漏改锁构造是否被自动回归捕获）。 | **即使两者正确性完全打平**，手写基线必须在求值、锁构造、解释记录多处同步修改（且易遗漏锁键导致 TOCTOU 回归），而 `CSR-Spec v2` 仅改**一处声明式契约（0 核心改动）**，由编译器自动同步生成校验与最小见证锁！ |
| **3. 最终版复用与延迟实测** | 在**最终版 `CSR-Spec v2`** 上，直接对比 `CSR-Spec v2`、`Handwritten_FlatCache` 与 `FullReverify_Correct` 在真实调用链路（如真实 Conforma `ec` 校验 + 真实 `etcd` 提交 / Kargo & Sigstore 重复与部分失效场景）下的：**总验证调用数、重复调用数、中位延迟（p50）与 p95 延迟（按项目分开报告，不混池）**。 | 给出**最终版**自身的真实复用收益（不再借用旧版 Stage 3 `CSR_v1` 的 `-71.4%`）；若 `CSR-Spec v2` 与 `Handwritten_FlatCache` 延迟相近，如实报告“编译层几乎零额外延迟开销”。 |

---

## 三、第 5–6 周收官（冲击 ASE 2027 2027-03-04 摘要 / 2027-03-10 全文）

* 全部实验落地审计通过后，立即将论文切换为 **ASE 2027 官方 `\documentclass[10pt,conference]{IEEEtran}` 10 页模板**，彻底剥离 Stage 2 / Stage 4 / Exp 3/3b（另拆独立短文投稿），聚焦三个干净的 ASE 问题：**（RQ1）哪些有效性绑定语义容易混淆？（RQ2）冻结声明式契约能否跨未见项目（Kargo + Sigstore）迁移并端到端落地（Conforma→`etcd`）？（RQ3）相对懂策略的手写平坦缓存基线，它节省了多少维护代价与验证开销？**
* 完成新稿后于 1 月下旬送 GPT 终审，留足 5–6 周精细打磨与匿名 Artifact 打包，从容冲刺 **ASE 2027（CCF-A）录用**！
