# CSR-Spec v2 · Week 5 收官微实验规格书：`First-Satisfying` vs. `Minimal-Witness` 对照与全量平台代码盘点

**目的**：精准回应 GPT 终审提出的**最后一项增量验证**（耗时极短、零新项目、零云 API、不修改任何冻结核心与历史日志）：
> *“付出反链枚举成本寻找最小见证，相比按声明顺序拿到第一个成功见证（`First-Satisfying Witness`），在真实 Kargo/Sigstore 契约和共享依赖契约上，实际多获得了什么？”*

---

## 一、W5-A：真实冻结契约上的三策略对比（Kargo + Sigstore）

在**同一批已冻结的 Kargo（26 例）与 Sigstore（80 例）契约及快照事实**上（`core_engine_diff_loc == 0`），对比三种提交比较集策略：
1. **`Full_ReadSet`**：锁定快照读集中全部声明键 + 强制控制键；
2. **`First_Satisfying`**：按声明顺序递归选取每处 `any_of` 的**第一个**满足子分支 + 强制控制键（线性时间、无反链枚举）；
3. **`Minimal_Witness`**（现有 `witness.py` 实现）：自底向上保留按集合包含关系不可缩减的候选反链，在根节点并入强制控制键后取总键数最少者（按排序键名打破平局）。

**必报统计指标（按项目分开报告）**：
- `passing_cases`（原生/门禁通过的独立用例数）；
- `multi_witness_cases`（存在 $>1$ 个不同满足见证的用例数）；
- `first_vs_min_diff_cases`（`First_Satisfying` 与 `Minimal_Witness` **选出不同比较键集**的用例数及具体 ID）；
- 平均 / 最大提交比较键数 `|cmp|`（对比 `Full_ReadSet`、`First_Satisfying`、`Minimal_Witness`）；
- 见证选择耗时（`μs`，p50 / p95）与 `witness.py` 峰值反链候选数 `peak_candidates`。

---

## 二、W5-B：共享依赖受控契约与真实 `etcd v3.5.5` 并发对照 + 最坏情况扩展曲线

1. **真实 `etcd v3.5.5` 并发对照（检验 `(A ∨ B) ∧ B` 及多阶段共享信任/上游依赖）**：
   - 构造 3–4 个典型的共享依赖契约（如 `(A ∨ B) ∧ B`、两策略共享同一 `authority` `(a1 ∨ a2) ∧ (a2 ∨ a3)`、Kargo 两 Stage 共享上游验证键），在 `A`/`B` 均成立时：
     - **注入 `A`（非共享键）并发变更**：对比 `First_Satisfying`（选 `{A, B}` → 预期 **`cas=False` 虚假中止**）vs. `Minimal_Witness`（选 `{B}` → 预期 **`cas=True` 成功提交**）vs. `Full_ReadSet`（**`cas=False` 虚假中止**）；
     - **注入 `B`（共享必需键）并发变更**：验证三者均 **`cas=False` 原子中止**（零越权写入）。
2. **反链枚举最坏情况扩展曲线（诚实披露指数复杂度）**：
   - 在合成 $d \in \{2, 4, 6, 8, 10, 12\}$ 层 `all_of` 嵌套二元 `any_of`（无共享键，$2^d$ 个不可缩减见证）上，记录 `First_Satisfying` 与 `Minimal_Witness` 的 `peak_candidates` 与计算耗时（`ms`），给出实测复杂度边界（以及可选候选上限/回退阈值讨论）。

---

## 三、W5-C：全量平台移植代码盘点（回应 GPT 问题 2）

编写轻量只读统计脚本，逐平台公开**从原始输入到契约提交的完整平台专用代码 LOC**（不再只统计 `adapters/*.py`）：
- `adapters/<platform>.py`（`extract_facts`，AST 审计 0 决策分支）；
- 契约生成 / 归一化 / 映射层（如 `week2_kargo/mapping.py`、`week2_kargo/posthoc.py`、`week3_sigstore/pass1.py`）；
- 上游原生取证器（如 `week3_sigstore/capture.go`、Kargo Go overlay harness）。

---

## 四、标题自动决策规则（完全对齐 GPT 建议）

| W5-A 真实 Kargo / Sigstore 实测结果 | 论文最终标题 |
|---|---|
| 真实 Kargo / Sigstore 契约中 `first_vs_min_diff_cases > 0`（存在可观测的真实键集缩减） | 保留 *CSR-Spec: Compiling Heterogeneous Release-Evidence Contracts into **Minimal-Witness** Atomic Commit Checks* |
| 真实 Kargo / Sigstore 契约中 `first_vs_min_diff_cases == 0`（仅在受控共享依赖契约 W5-B 上拉开差距） | 诚实改为 *CSR-Spec: Compiling Release-Evidence Contracts into **Witness-Based** Atomic Commit Checks*，将反链最小化定位为可证明的编译选项 |

**归档输出**（放回 `D:\csr_spec\阶段日志\v2\`）：
- `csr_spec_v2_w5_witness_raw.jsonl`
- `csr_spec_v2_w5_witness_report.md`
