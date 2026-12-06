# CSR-Spec v2.1 收官补强微实验规格书（路线 A）

**目的**：在不改动任何已冻结历史归档与冻结 v2 核心（`csr_spec_v2_freeze.json`，`abe443b1...`）的前提下，用 **~3–5 分钟本地运行（零云 API、零 LLM 调用）** 一次性封闭审稿人提出的三项实证漏洞：
1. **P1（有界候选上限回退 `Bounded_Minimal`）**：把“候选超限回退 `First_Satisfying`”从讨论落地为可运行代码，消除 $d \ge 10$ 指数爆炸，并给出真实 `etcd v3.5.5` 并发安全复核；
2. **P2（Sigstore `warn`-first 重排对照）**：直接验证 `Minimal_Witness` 在 Sigstore 49 例通过样本上的 `15/49` 锁缩减是否可由声明顺序启发式完全复现（实测是否 `15/49 → 0/49`）；
3. **P3（扩大延迟样本量 + Bootstrap 95% CI）**：将三方对照计时从 `n=24`（216 次）扩增至 **1,008 次**（保持与原周期完全一致的冷/热缓存比例），使 p50/p95 与成对差值具备统计显著性。

---

## 硬性约束（审计红线）

- **禁止修改冻结核心**：`csr_spec_v2/` 下 8 个已冻结核心文件必须保持 `0 LOC` 差分，脚本启动与结束时均校验 `csr_spec_v2_freeze.json` SHA-256 与历史归档哈希。
- **独立增量模块**：将有界反链选择器实现为独立扩展模块（如 `csr_spec_v2_1/witness_bounded.py` 或独立包装函数），不得覆盖原 `witness.py`。
- **禁止改动历史 JSONL**：所有新输出单独写入 `D:\csr_spec\阶段日志\v2\` 下的新文件。

---

## P1 · 有界反链候选上限回退（`Bounded_Minimal`）

### 算法要求
在自底向上计算反链时接收参数 `max_candidates`（实验测试 `cap ∈ {64, 256}`）：
- **早停短路（关键）**：在 `all_of` 构造笛卡尔积的**内层循环之前及过程中**实时检查 `len(next_acc) > max_candidates`（严禁先生成完整 $2^d$ 列表再截断）；一旦任意子树触发超限，立即中止反链枚举，回退到线性时间 `First_Satisfying`，并在输出审计记录中写入：
  - `fallback_triggered: true`
  - `fallback_reason: "candidate_cap_exceeded"`
  - `witness_cap: <cap>`
- **必保性质**：即使触发回退，返回的仍然是**完整满足契约且并入全部强制控制键 $M$** 的合法见证（soundness 不降级，仅放弃全局最小性）。

### 实验内容
1. **最坏情况无共享依赖扩展曲线**：$d \in \{2, 4, 6, 8, 10, 12, 16, 20\}$（每规模每臂 **21 次**计时，按轮旋转执行顺序），对比：
   - `First_Satisfying`
   - `Bounded_Minimal(cap=64)`
   - `Bounded_Minimal(cap=256)`
   - `Minimal_Witness`（无上限；仅跑到 $d=12$ 以防 OOM/超时，$d \in \{16, 20\}$ 显式标记 `SKIPPED_EXPONENTIAL`）
   - 必报字段：`d`, `strategy`, `cap`, `peak_candidates`, `fallback_triggered`, `p50_ms`, `p95_ms`, `cmp_len`。
2. **真实契约与并发安全回归**：
   - 在已冻结的 Kargo（26 例，主投影与首轮投影均测）和 Sigstore（80 例）上运行 `Bounded_Minimal(cap=256)`，验证 `fallback_triggered == false` 比例及与 `Minimal_Witness` 的键集差异数（预期 `0`）。
   - 在真实 `etcd v3.5.5` 上重跑 3 组共享依赖夹具（`Algebra_Shared_Conjunct`、`Sigstore_Shared_Authority`、`Kargo_Shared_Upstream`）的本地键/共享键并发对照，验证 `Bounded_Minimal(cap=256)`：**本地键变更 3/3 提交、共享键变更 3/3 原子中止、0 次越权写入**。
   - 额外增加 **1 组触发回退的真实 `etcd` 并发安全用例**（如 $d=10$ 且 `cap=64`）：确认 `fallback_triggered == true`，改写未使用分支仍成功提交，改写选中见证键时 `Txn.If` 原子中止（`cas=False`），0 次越权写入。

---

## P2 · Sigstore `warn`-First 声明重排消融

在**同一批已冻结的 Sigstore 80 条样本（49 条通过、27 条拒绝、4 条弃权）**上，对比 4 种策略：
1. `Full_ReadSet`
2. `First_Satisfying`（原始冻结契约顺序：先 `authorities` 后 `warn`-allow）
3. `First_Satisfying_WarnFirst`（轻量顺序启发式：在每个策略的 `any_of` 中将 `warn`-allow 分支排在 `authorities` 分支之前；线性时间、零反链枚举）
4. `Minimal_Witness`（冻结反链实现）

**必报指标**：
- 80 例全量判决一致性（确认 27 例拒绝与 4 例弃权零回归）；
- 49 例通过样本上：`First_Satisfying` vs `Minimal_Witness` 差异数（预期 `15/49`）与 **`First_Satisfying_WarnFirst` vs `Minimal_Witness` 差异数**（实测是否 `0/49`；若非 0，列出具体用例 ID 及原因）；
- 四策略的平均 / 最大比较键数 `|cmp|` 与选择耗时 p50 / p95（`μs`，每例 **41 轮**旋转计时，剔除谓词求值与 `etcd` I/O）。

---

## P3 · 扩大样本量的三方延迟对照 + Bootstrap 95% CI

沿用原三方对照（`CSR-Spec v2`、`Handwritten_FlatCache`、`FullReverify_Correct`）的完全一致语义、相同本地工具（`etcd v3.5.5`、真实 Conforma `ec v0.10.69`、真实 `Bandit 1.9.2`），每轮**旋转三臂执行顺序**以消除冷热系统漂移，并**严格保持原有 24-run 周期的冷/热缓存比例**：

| 项目 | 原样本量 | 新样本量 $n$/臂 | 周期倍率 | 三臂总计时次数 |
|---|---:|---:|---:|---:|
| Conforma + Bandit（真实 CLI） | 24 | **96** | $4 \times 24$ | **288** |
| Kargo Replay（真实 `etcd`） | 24 | **120** | $5 \times 24$ | **360** |
| Sigstore Replay（真实 `etcd`） | 24 | **120** | $5 \times 24$ | **360** |
| **合计** | 216 | — | — | **1,008** |

> 注：若 Conforma+Bandit 的 `n=96` 单机耗时超过 8 分钟，可降为 `n=72`（$3 \times 24$，三臂 216 次），并在报告中注明；不得破坏 `24` 的整数倍冷/热比例（确保原 `8/24 = 1/3` 首次调用比例不变）。

**必报统计（使用固定随机种子 `20270310`、`B = 10,000` 次 Bootstrap）**：
- 每项目 × 每臂：`ec` 调用数、Bandit 调用数、重复工具调用数、谓词求值/重复次数；
- 端到端延迟与 `Txn.If` 延迟的 **p50 [95% CI]**、**p95（最近秩）[95% CI]**（`n=120` 另附 p99）；
- **成对中位数差值与 95% CI**：
  - `Δ(CSR-Spec v2 − FullReverify_Correct)`
  - `Δ(CSR-Spec v2 − Handwritten_FlatCache)`
- 全量 **1,008 次**运行中的 verdict / read set / lock set / CAS / ledger 差异计数（预期 `0`）。

---

## 归档输出（拉取至 `D:\csr_spec\阶段日志\v2\`）

1. `csr_spec_v2_1_polish_raw.jsonl`（逐次原始记录，含每次运行延迟、键集、回退标志与轮次序号）
2. `csr_spec_v2_1_polish_report.md`（汇总表 + 关键裁决数字 + 运行环境与总耗时）
3. `v2_1_freeze.json`（含本规格书、冻结 v2 核心 `abe443b1...` 复核结果、`witness_bounded.py` 与原始 JSONL 的完整 SHA-256）
