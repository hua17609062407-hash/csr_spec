# CSR-Spec v2 · Week 5 见证策略微实验

**论文标题裁决：保留 Minimal-Witness。**

> CSR-Spec: Compiling Heterogeneous Release-Evidence Contracts into Minimal-Witness Atomic Commit Checks

## W5-A · 冻结契约与快照

使用 Kargo 26 条、Sigstore 80 条封存样本。Kargo 主对照沿用 Week 4 使用的冻结事后字段投影，另以原始 Pass 1 投影做敏感性对照。对比从已核验的叶子和同一读取快照开始。通过数要求原生允许且门禁提交。多见证数按合并强制键后的不同键集计，包括包含冗余键的满足见证。拒绝及超出 DSL 的用例保留在 JSONL，键数和选择耗时以通过用例为分母。

| 项目 | 用例数 | 原生允许 | 门禁提交 | passing_cases | multi_witness_cases | first_vs_min_diff_cases | 严格少锁键 ID |
|---|---:|---:|---:|---:|---:|---|---|
| Kargo | 26 | 11 | 10 | 10 | 0 | 0（无） | 无 |
| Sigstore | 80 | 51 | 49 | 49 | 15 | 15（S006, S012, S020, S026, S028, S030, S036, S038, S040, S044, S050, S058, S062, S064, S066） | S006, S012, S020, S026, S028, S030, S036, S038, S040, S044, S050, S058, S062, S064, S066 |
| Kargo 原始投影敏感性 | 26 | 11 | 7 | 7 | 0 | 0（无） | 无 |

Sigstore 15 例键集差异中，15 例只移除了 `warn` 策略的授权键。冻结契约按顺序先尝试授权分支，警告模式另有允许提交的分支。最小见证仍锁定策略布局，因此该结果描述警告模式下的提交充分性。

| 项目 | 策略 | 平均 / 最大比较键数 | 选择 p50 / p95（μs） | 峰值反链候选数 |
|---|---|---:|---:|---:|
| Kargo | Full_ReadSet | 6.30 / 7 | 0.861 / 0.949 | — |
| Kargo | First_Satisfying | 5.00 / 6 | 18.316 / 21.596 | 1 |
| Kargo | Minimal_Witness | 5.00 / 6 | 123.050 / 168.574 | 1 |
| Sigstore | Full_ReadSet | 6.59 / 9 | 0.835 / 0.942 | — |
| Sigstore | First_Satisfying | 6.14 / 9 | 13.855 / 18.625 | 1 |
| Sigstore | Minimal_Witness | 5.55 / 9 | 84.353 / 140.300 | 2 |
| Kargo 原始投影敏感性 | Full_ReadSet | 6.29 / 7 | 0.774 / 1.074 | — |
| Kargo 原始投影敏感性 | First_Satisfying | 4.86 / 6 | 15.256 / 23.237 | 1 |
| Kargo 原始投影敏感性 | Minimal_Witness | 4.86 / 6 | 115.534 / 149.777 | 1 |

每个通过用例每臂计时 41 次，按轮旋转执行顺序，p95 取最近秩。Full_ReadSet 使用现成的快照键集，First_Satisfying 保留单条路径，Minimal_Witness 直接调用冻结实现并生成解释树。计时包含两者各自的选择开销，排除谓词求值、历史读取和 etcd I/O。峰值取解释树中任一子树保留的最大反链大小，临时排序输入未计入。

## W5-B · 共享依赖与最坏情况

在真实 etcd v3.5.5 完成 **18 次**原子提交对照。共 **6 次**虚假中止、**0 次**越权写入。非共享键和必需共享键分别在快照求值后、提交前改写。判定器复核了真实 ModRevision、提交比较条件和历史账本。

| 夹具 | 改写 | Full_ReadSet CAS | First_Satisfying CAS | Minimal_Witness CAS |
|---|---|---:|---:|---:|
| Algebra_Shared_Conjunct | local | false | false | true |
| Algebra_Shared_Conjunct | shared | false | false | false |
| Sigstore_Shared_Authority | auth1 | false | false | true |
| Sigstore_Shared_Authority | auth2 | false | false | false |
| Kargo_Shared_Upstream | local_upstream | false | false | true |
| Kargo_Shared_Upstream | shared_upstream | false | false | false |

Sigstore 第三授权在夹具中初始未通过，使共享授权成为第二条策略的必要条件。Kargo 夹具的第二个阶段明确要求共享上游键。以上均为独立受控试验。

| d | First 峰值 | First p50 / p95（ms） | Minimal 峰值 | Minimal p50 / p95（ms） |
|---:|---:|---:|---:|---:|
| 2 | 1 | 0.0152 / 0.0165 | 4 | 0.1547 / 0.1624 |
| 4 | 1 | 0.0209 / 0.0257 | 16 | 0.4235 / 0.5499 |
| 6 | 1 | 0.0212 / 0.0317 | 64 | 1.6024 / 2.2023 |
| 8 | 1 | 0.0272 / 0.0290 | 256 | 14.1898 / 14.3272 |
| 10 | 1 | 0.0397 / 0.0901 | 1024 | 205.4854 / 207.3302 |
| 12 | 1 | 0.0465 / 0.0583 | 4096 | 3058.3535 / 3126.5522 |

每种规模计时 7 次。不同 OR 节点的键互不重叠，根反链随 2^d 增长。冻结实现还需排序及检测集合包含关系。候选上限可以作为后续设计参数，超限时可回退到带强制键的已满足见证。本轮只测冻结算法。

## W5-C · 按平台统计完整移植代码

| 平台 | 字段适配 LOC | 归一化／生成／提交接线 LOC | 原生取证 LOC | 平台实验接线 LOC | 专用代码总 LOC | 契约物理／展开 LOC | 适配器 AST 分支 |
|---|---:|---:|---:|---:|---:|---:|---:|
| GitHub | 24 | 0 | 0 | 0 | 24 | 146 / 146 | 0 |
| AWS | 14 | 0 | 0 | 0 | 14 | 138 / 138 | 0 |
| GCP | 10 | 0 | 0 | 0 | 10 | 58 / 58 | 0 |
| Kyverno | 11 | 47 | 299 | 30 | 387 | 172 / 172 | 0 |
| Conforma | 15 | 94 | 210 | 151 | 470 | 59 / 59 | 0 |
| Kargo | 14 | 284 | 212 | 377 | 887 | 11 / 1126 | 0 |
| Sigstore | 3 | 89 | 263 | 194 | 549 | 12 / 1069 | 0 |
| Exp 2（合成） | 6 | 12 | 0 | 62 | 80 | 356 / 356 | 0 |
| 外部平台共享（GitHub / AWS / GCP） | 0 | 60 | 0 | 100 | 160 | 0 / 0 | — |

统计非空、非纯注释代码行并排除 Python docstring。混合文件按 AST 定位符号区间，外部平台共享接线单列。YAML 按源码行计，紧凑 JSON 同时列物理行与两空格展开行。Kargo 与 Sigstore 的上游测试复制体单列，作者编写的 Go 捕获逻辑计入取证 LOC。GitHub、AWS 与 GCP 采用封存文档回放。平台清单不计通用核心、共享测试工具、第三方库和 Week 4 手写对照臂。逐文件、符号及生成 overlay 行数在原始日志中。

冻结核心差分 **0 LOC**。运行耗时 **40.6 s**。实验计划 SHA-256 `9012b64583a21a83f81ba6c77b61cc9b34873090d695182b98ed3df18065b6b0`。原始记录 SHA-256 `d6a1bcd166e15561af73cea4b71e8a00d398d38b13ab8298f8c1b5306a4e78a5`。
