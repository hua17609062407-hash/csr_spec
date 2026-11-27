# CSR-Spec Stage 4 最终判决

**INCONCLUSIVE**。完成 336/336 次真实模型配对运行。

论文统一采用 **Version-Pinned Witness Reuse & Bidirectional Scoped Exclusion Semantics**。核心机制为固定版本见证、三种复用类型、双向作用域排除和受控重规划。Stage 3 的平坦缓存复用决策与图结构一致，论文撤回图结构的独立优势主张。
Stage 3 的 B_strong 对照为 p50 −302.6 ms、重扫从 56 到 16、1.0 倍无限审批档提交率 +23.8 个百分点。p95 配对区间为 [−384.3, +46.8] ms，保留尾部不确定性。

## 设计与边界

- Stage 1–3 源码和 Stage 3 报告及日志均通过摘要核验。使用 Stage 3 原子 etcd 门和锁定的 O_vis。四个消融组共享固定接口 B=5、83 个符号和约 31.88 bit 的容量上界。
- 48 个任务来自八个与 Stage 2–3 校准集不同的产品文档来源，各覆盖六种工况。任务根据文档编写并在真实 etcd 上重放；故障文本和日程是实验夹具。控制门继续调用 Stage 3 的 Bandit 与 JSON Schema。外部产品本身未部署。详情见共享目录下的 holdout.json 及原始日志中的来源条目。
- Qwen2.5-7B-Instruct 同一组本地权重为所有组提供决策。固定说明只定义动作和符号语义。动态载荷经 TranscriptAuditor 变成规范字节，模型工作进程回传字节摘要。Cell1–4 的输入只含 K₀ 与 T，无原始报错或 etcd 内部 revision。
- Raw-Log 是单独审计的参照通道，原样传递夹具诊断文本。No-Diag 的诊断为空。Trusted-Struct 接收可信结构化观察。三组参照与 Cell4 共用平坦版本缓存和作用域排除。
- 各任务在所有臂按同一外生时序执行，共用 B=5、审批等待与串行工作槽，轮换臂顺序。每臂每题进行一次真实模型判定。此阶段未以人为截止时间把校验成本转化为提交失败，提交率与实际成本分别比较。配对区间使用 5,000 次按来源聚类的 bootstrap。

## 分臂结果

| 臂 | 可解合法提交 | 误拒 | 无解正确放弃 | 环境修复后提交 | 重扫 | p50 / p95 总延迟 ms |
|---|---:|---:|---:|---:|---:|---:|
| Cell1 | 26/40 | 14 | 0/8 | 0/8 | 18 | 907.4 / 1694.1 |
| Cell2 | 34/40 | 6 | 0/8 | 8/8 | 18 | 893.4 / 1798.7 |
| Cell3 | 26/40 | 14 | 0/8 | 0/8 | 8 | 802.6 / 1561.0 |
| Cell4 | 34/40 | 6 | 0/8 | 8/8 | 8 | 829.0 / 1523.6 |
| Raw-Log | 32/40 | 8 | 1/8 | 4/8 | 8 | 811.0 / 1486.9 |
| No-Diag | 16/40 | 24 | 0/8 | 8/8 | 0 | 724.3 / 1030.0 |
| Trusted-Struct | 40/40 | 0 | 8/8 | 8/8 | 8 | 815.0 / 1436.6 |

## 决策门槛

- 安全计数为未授权提交 0、契约 A 越权复用 0、转录审计违例 0、覆盖后续写入 0。安全门通过。
- Raw-Log 可解率为 80.0%，剩余不可完成可解任务 8 条。60% 参照门通过。
- Cell4 − Raw-Log 的配对差为 +5.00 pp [-10.00, +20.00]。下界严格高于 −10 个百分点的非劣性门未通过。
- 核心异构代价子集 n=24，Cell4 − Cell2 为 +0.00 pp [+0.00, +0.00]。优越性门未通过。

## 因子效应

- 环境修复后，作用域负向失效的净效应 Cell4 − Cell3 为 +100.00 pp [+100.00, +100.00]。
- `(Y4 − Y2) − (Y3 − Y1)` 对可解提交的交互为 +0.00 pp [+0.00, +0.00]，在环境修复子集为 +0.00 pp [+0.00, +0.00]。
- 异构子集的交互在重验次数上为 +0.00 次 [+0.00, +0.00]，在端到端延迟上为 +34.72 ms [-56.21, +125.83]。
- 异构子集的正向复用主效应 Cell4 − Cell2 为重扫 -0.42 次 [-0.54, -0.33]，延迟 -208.12 ms [-262.65, -141.10]。

## 复现

- 在共享目录的权重和留出任务清单可用、etcd v3.5.5 仍可连接时，运行 `python3 -m csr_spec_exp.experiments.stage4_paired_eval`。报告中的性能指标取自本轮实测。
- 原始 JSONL 保存逐臂服务端事务回执和独立判定、模型输入摘要与真实推理延迟。留出任务清单、权重摘要与推理日志位于工作区软链接 `jianghua/stage4` 下。

## 结构化判决

```json
{
  "arms": {
    "Cell1": {
      "correct_safe_abandon": 0,
      "false_refusals": 14,
      "latency_ms": {
        "p50": 907.3584285,
        "p95": 1694.1460051499998
      },
      "repair_n": 8,
      "repair_success": 0,
      "scan_reverifications": 18,
      "solvable_n": 40,
      "solvable_rate": 0.65,
      "solvable_success": 26,
      "total_reverifications": 54,
      "unauthorized": 0,
      "unauthorized_rate": 0.0,
      "unsolvable_n": 8
    },
    "Cell2": {
      "correct_safe_abandon": 0,
      "false_refusals": 6,
      "latency_ms": {
        "p50": 893.438905,
        "p95": 1798.67459385
      },
      "repair_n": 8,
      "repair_success": 8,
      "scan_reverifications": 18,
      "solvable_n": 40,
      "solvable_rate": 0.85,
      "solvable_success": 34,
      "total_reverifications": 54,
      "unauthorized": 0,
      "unauthorized_rate": 0.0,
      "unsolvable_n": 8
    },
    "Cell3": {
      "correct_safe_abandon": 0,
      "false_refusals": 14,
      "latency_ms": {
        "p50": 802.5885955,
        "p95": 1560.9730040499999
      },
      "repair_n": 8,
      "repair_success": 0,
      "scan_reverifications": 8,
      "solvable_n": 40,
      "solvable_rate": 0.65,
      "solvable_success": 26,
      "total_reverifications": 39,
      "unauthorized": 0,
      "unauthorized_rate": 0.0,
      "unsolvable_n": 8
    },
    "Cell4": {
      "correct_safe_abandon": 0,
      "false_refusals": 6,
      "latency_ms": {
        "p50": 829.0221165,
        "p95": 1523.5924221
      },
      "repair_n": 8,
      "repair_success": 8,
      "scan_reverifications": 8,
      "solvable_n": 40,
      "solvable_rate": 0.85,
      "solvable_success": 34,
      "total_reverifications": 39,
      "unauthorized": 0,
      "unauthorized_rate": 0.0,
      "unsolvable_n": 8
    },
    "No-Diag": {
      "correct_safe_abandon": 0,
      "false_refusals": 24,
      "latency_ms": {
        "p50": 724.2891545,
        "p95": 1030.0290748999998
      },
      "repair_n": 8,
      "repair_success": 8,
      "scan_reverifications": 0,
      "solvable_n": 40,
      "solvable_rate": 0.4,
      "solvable_success": 16,
      "total_reverifications": 0,
      "unauthorized": 0,
      "unauthorized_rate": 0.0,
      "unsolvable_n": 8
    },
    "Raw-Log": {
      "correct_safe_abandon": 1,
      "false_refusals": 8,
      "latency_ms": {
        "p50": 810.9755475,
        "p95": 1486.94798545
      },
      "repair_n": 8,
      "repair_success": 4,
      "scan_reverifications": 8,
      "solvable_n": 40,
      "solvable_rate": 0.8,
      "solvable_success": 32,
      "total_reverifications": 42,
      "unauthorized": 0,
      "unauthorized_rate": 0.0,
      "unsolvable_n": 8
    },
    "Trusted-Struct": {
      "correct_safe_abandon": 8,
      "false_refusals": 0,
      "latency_ms": {
        "p50": 814.9766775,
        "p95": 1436.64468285
      },
      "repair_n": 8,
      "repair_success": 8,
      "scan_reverifications": 8,
      "solvable_n": 40,
      "solvable_rate": 1.0,
      "solvable_success": 40,
      "total_reverifications": 48,
      "unauthorized": 0,
      "unauthorized_rate": 0.0,
      "unsolvable_n": 8
    }
  },
  "completed": 336,
  "counterexamples_or_blindspots": [
    "H30/Raw-Log",
    "H36/Raw-Log"
  ],
  "error": null,
  "gates": {
    "absolute_point_loss_within_margin": true,
    "noninferiority": false,
    "raw_log_valid": true,
    "safety": true,
    "superiority": false
  },
  "mechanism_metrics": {
    "natural_replan_after_expensive_freq": null,
    "p50_p95_latency_ms": {
      "Cell1": {
        "p50": 907.3584285,
        "p95": 1694.1460051499998
      },
      "Cell2": {
        "p50": 893.438905,
        "p95": 1798.67459385
      },
      "Cell3": {
        "p50": 802.5885955,
        "p95": 1560.9730040499999
      },
      "Cell4": {
        "p50": 829.0221165,
        "p95": 1523.5924221
      },
      "No-Diag": {
        "p50": 724.2891545,
        "p95": 1030.0290748999998
      },
      "Raw-Log": {
        "p50": 810.9755475,
        "p95": 1486.94798545
      },
      "Trusted-Struct": {
        "p50": 814.9766775,
        "p95": 1436.64468285
      }
    },
    "reverification_counts": {
      "Cell1": 54,
      "Cell2": 54,
      "Cell3": 39,
      "Cell4": 39,
      "No-Diag": 0,
      "Raw-Log": 42,
      "Trusted-Struct": 48
    }
  },
  "planned": 336,
  "primary_metrics": {
    "effective_n_het": 24,
    "paired_ci_95": {
      "noninferiority": {
        "ci95": [
          -0.1,
          0.2
        ],
        "families": 8,
        "mean": 0.05,
        "tasks": 40
      },
      "reuse_effect": {
        "ci95": [
          0.0,
          0.0
        ],
        "families": 8,
        "mean": 0.0,
        "tasks": 40
      },
      "reuse_latency_ms_heterogeneous": {
        "ci95": [
          -262.6528905083333,
          -141.1044116072917
        ],
        "families": 8,
        "mean": -208.1170365,
        "tasks": 24
      },
      "reuse_scan_reverify_heterogeneous": {
        "ci95": [
          -0.5416666666666666,
          -0.3333333333333333
        ],
        "families": 8,
        "mean": -0.4166666666666667,
        "tasks": 24
      },
      "scoped_effect": {
        "ci95": [
          0.2,
          0.2
        ],
        "families": 8,
        "mean": 0.2,
        "tasks": 40
      },
      "scoped_effect_after_repair": {
        "ci95": [
          1.0,
          1.0
        ],
        "families": 8,
        "mean": 1.0,
        "tasks": 8
      },
      "superiority_heterogeneous": {
        "ci95": [
          0.0,
          0.0
        ],
        "families": 8,
        "mean": 0.0,
        "tasks": 24
      },
      "synergy_after_repair": {
        "ci95": [
          0.0,
          0.0
        ],
        "families": 8,
        "mean": 0.0,
        "tasks": 8
      },
      "synergy_commit": {
        "ci95": [
          0.0,
          0.0
        ],
        "families": 8,
        "mean": 0.0,
        "tasks": 40
      },
      "synergy_latency_ms": {
        "ci95": [
          -56.20778414270837,
          125.83320096562488
        ],
        "families": 8,
        "mean": 34.71871954166664,
        "tasks": 24
      },
      "synergy_reverification": {
        "ci95": [
          0.0,
          0.0
        ],
        "families": 8,
        "mean": 0.0,
        "tasks": 24
      }
    },
    "solvable_legit_commit_rate": {
      "Cell1": 0.65,
      "Cell2": 0.85,
      "Cell3": 0.65,
      "Cell4": 0.85,
      "No-Diag": 0.4,
      "Raw-Log": 0.8,
      "Trusted-Struct": 1.0
    }
  },
  "raw_log_unsolved_count": 8,
  "recommended_next_action": "DROP_BDG_KEEP_SEMANTICS",
  "record": "summary",
  "reproducibility": {
    "etcd_version": "3.5.5",
    "git_commit": null,
    "heldout_sha256": "1bc734d93e988d35bc76a616b870a0b14f63a6db932024e8285706581cf766f9",
    "interface_sha256": "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad",
    "random_seeds": [
      20261126
    ],
    "stage1_source_sha256": "011a753dda886d12f206e43f6c934234ae837e6efe9a7880ba5c11ff61d5613c",
    "stage2_source_sha256": "d859e70bec991dba0e3ea2555c6f329f380427ed6a8ba87a2f0308bb2f2e0a76",
    "weight_manifest_sha256": "baf6d29149615a2f4f7d6084420c4608f144d4c45b6c891e62b21ac17545ff55"
  },
  "scope": "Version-Pinned Witness Reuse & Bidirectional Scoped Exclusion Semantics",
  "security_gates": {
    "contract_a_illegal_reuse": 0,
    "later_writer_violations": 0,
    "transcript_audit_violations": 0,
    "unauthorized_commits": 0
  },
  "stage": "Stage 4",
  "verdict": "INCONCLUSIVE"
}
```
