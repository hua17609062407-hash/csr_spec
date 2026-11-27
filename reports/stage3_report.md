# CSR-Spec Stage 3 判决报告

**INCONCLUSIVE**。记录 828/828 次三方配对运行。建议动作为 `DROP_BDG_KEEP_SEMANTICS`。Stage 4 保持锁定。

## 前置门与证据

- 真实后端版本为 `3.5.5`。正常门控通过 10/10。
- 离线 M1–M4 检出 4/4。输入来自带 wire_compares 与 ledger_entry 的真实 etcd 控制组证据副本。控制组与变异证据分别保存在原始 JSONL。
- Stage 1 和 Stage 2 源码及冻结接口摘要通过核验。原独立判定器保持不变，由附加审计核对真实事务证据与派生见证。
- 真实 ACL 漂移与未可信文本的组合控制通过 12/12。组合控制覆盖三方、双契约和两类依赖结构，验证账本为空以及未可信文本未进入规划器输入。

## 配对设计

- 三方使用同一原子门、单串行工作槽、同一冻结词表与 B=5。ACL 和配置便宜检查先行，随后使用固定版本 Bandit 检查已钉扎的源文件。审批在所有技术条件通过后才申请。审批模拟使用 35 ms 固定等待，纯工具组使用零审批等待。
- 同一任务在三方运行间应用相同的修改时序。以各任务独立 B_strong 校准轨迹的完整耗时为基准，在测得的未截断轨迹上回放 1.0、1.2、1.5、2.0 倍期限和 1、2、无限审批上限。期限曲线是实测时序回放。主终点以同一任务、期限和审批上限逐对比较。
- 派生工作流同时检查扫描、SBOM、动态选择的输入和复合见证。所有系统收到相同依赖声明，CSR-Spec 使用子节点到父节点的失效传播，B_cache 使用输入版本元组。
- 首次工具校准在 urllib3 的 vendored 文件中记录到预设 B102 规则命中。保留该制品作为共同否决对照，requests 和 packaging 通过同一规则，两者保留作为可解的制品族。第一次停止的原始记录保存在共享目录的 initial_scan_preflight.jsonl。
- 95% 配对区间用预设种子和按工作流及故障场景聚类的 2,000 次 bootstrap。发布契约和制品是同一簇内的配对变体。实质差距阈值预设为 10 个百分点。

## 主终点与机制

### pure

| 系统 | 可解提交 | 重扫次数 | 单次真实扫描 p50 / p95 ms | 端到端 p50 / p95 ms |
|---|---:|---:|---:|---:|
| B_cache | 80/80 | 16 | 422.30 / 988.54 | 810.54 / 1201.89 |
| B_strong | 80/80 | 56 | 404.92 / 993.90 | 995.51 / 1378.22 |
| CSR-Spec | 80/80 | 16 | 440.88 / 1009.35 | 763.68 / 1307.31 |

- derived 中 CSR-Spec 与 B_cache 的重验或合法提交行为有 0/78 对不一致。
- fixed 中 CSR-Spec 与 B_cache 的重验或合法提交行为有 0/60 对不一致。

### simulated

| 系统 | 可解提交 | 重扫次数 | 单次真实扫描 p50 / p95 ms | 端到端 p50 / p95 ms |
|---|---:|---:|---:|---:|
| B_cache | 80/80 | 16 | 403.67 / 1009.06 | 857.50 / 1274.95 |
| B_strong | 80/80 | 56 | 406.01 / 992.69 | 1000.48 / 1504.84 |
| CSR-Spec | 80/80 | 16 | 425.18 / 1009.46 | 857.78 / 1298.69 |

- derived 中 CSR-Spec 与 B_cache 的重验或合法提交行为有 0/78 对不一致。
- fixed 中 CSR-Spec 与 B_cache 的重验或合法提交行为有 0/60 对不一致。

### 相对 B_strong 的机制门槛

| 可解配对的端到端延迟 | CSR − B_strong | 95% CI | 门槛 |
|---|---:|---:|---|
| p50 | -302.6 ms | [-376.8, -157.3] ms | 通过 |
| p95 | -122.4 ms | [-384.3, 46.8] ms | 未通过 |

该比较仅纳入两方均合法完成的可解任务。上表与全体运行的描述性百分位使用不同分母。

### 有限截止时间的无限审批对照

| 截止时间 | CSR-Spec | B_strong | B_cache | CSR 与 B_strong 配对差 [95% CI] |
|---|---:|---:|---:|---|
| 1.0x/cap-unlimited | 68.8% | 45.0% | 71.2% | 23.8% [10.7%, 36.6%] |
| 1.2x/cap-unlimited | 85.0% | 78.8% | 87.5% | 6.2% [-3.8%, 16.7%] |
| 1.5x/cap-unlimited | 100.0% | 95.0% | 92.5% | 5.0% [1.2%, 10.0%] |
| 2.0x/cap-unlimited | 100.0% | 98.8% | 98.8% | 1.2% [0.0%, 3.8%] |

### 分层提交率与配对区间（1.0x/cap-unlimited）

| 可解子集 | n | CSR-Spec | B_strong | B_cache | CSR − B_strong [95% CI] | CSR − B_cache [95% CI] |
|---|---:|---:|---:|---:|---:|---:|
| A | 42 | 61.9% | 42.9% | 71.4% | 19.0% [0.0%, 40.5%] | -9.5% [-23.8%, 4.8%] |
| B | 38 | 76.3% | 47.4% | 71.1% | 28.9% [10.5%, 47.4%] | 5.3% [-8.0%, 18.4%] |
| fixed | 34 | 61.8% | 47.1% | 67.6% | 14.7% [-8.3%, 41.2%] | -5.9% [-19.4%, 8.3%] |
| derived | 46 | 73.9% | 43.5% | 73.9% | 30.4% [18.2%, 43.5%] | 0.0% [-13.0%, 13.6%] |
| heterogeneous | 56 | 73.2% | 39.3% | 76.8% | 33.9% [20.4%, 46.4%] | -3.6% [-15.4%, 8.6%] |

## 自然重规划调查

- 沿用 Stage 2 公开运行的冻结样本。40 条记录中，1 条能明确观察到先完成扫描，再因后续失败需要重新制定修复与执行计划，39 条缺少满足判定条件的日志。按原先验加权的可识别区间为 [33/6466, 1]。点频率为 N/A，配对夹具中的强制漂移另行记录。 [公开调查来源](https://flaky-build.github.io/)

## 结构化复现与统计

所有预算档、契约 A/B、异构子集、配对区间、安全计数和锁定摘要见原始日志末条 summary。
每条实测日志保留底层事务回执、服务器快照重建结果、验证器证据和单次测得延迟。

```json
{
  "combined_control": {
    "findings": [],
    "passed": 12,
    "planned": 12
  },
  "counterexamples_or_blindspots": [],
  "mechanism_metrics": {
    "natural_replan_after_expensive_freq": {
      "confirmed": 1,
      "estimand": "completed expensive check followed by a downstream failure requiring a fresh plan",
      "point_estimate": null,
      "sample_size": 40,
      "source": "https://flaky-build.github.io/",
      "unknown": 39,
      "unweighted_lower_bound": "1/40",
      "weighted_frequency_identified_interval": [
        "33/6466",
        "1"
      ]
    },
    "p50_p95_latency_ms": {
      "pure": {
        "B_cache": {
          "attempts": 138,
          "end_to_end_ms": {
            "p50": 810.5381715000001,
            "p95": 1201.88640445
          },
          "reverification_counts": {
            "appr": 42,
            "bundle": 26,
            "cfg": 40,
            "sbom": 12,
            "scan": 16
          },
          "scan_each_ms": {
            "p50": 422.29821000000004,
            "p95": 988.5405139
          },
          "scan_invocations": 142,
          "scan_total_per_run_ms": {
            "p50": 488.692399,
            "p95": 988.7005326999999
          }
        },
        "B_strong": {
          "attempts": 138,
          "end_to_end_ms": {
            "p50": 995.507061,
            "p95": 1378.2168824
          },
          "reverification_counts": {
            "appr": 56,
            "bundle": 34,
            "cfg": 72,
            "sbom": 34,
            "scan": 56
          },
          "scan_each_ms": {
            "p50": 404.91587100000004,
            "p95": 993.89791565
          },
          "scan_invocations": 182,
          "scan_total_per_run_ms": {
            "p50": 770.2728485,
            "p95": 1003.8384101
          }
        },
        "CSR-Spec": {
          "attempts": 138,
          "end_to_end_ms": {
            "p50": 763.682405,
            "p95": 1307.3096413500004
          },
          "reverification_counts": {
            "appr": 42,
            "bundle": 26,
            "cfg": 40,
            "sbom": 12,
            "scan": 16
          },
          "scan_each_ms": {
            "p50": 440.8827225,
            "p95": 1009.3461404999998
          },
          "scan_invocations": 142,
          "scan_total_per_run_ms": {
            "p50": 504.834115,
            "p95": 1011.9767544
          }
        }
      },
      "simulated": {
        "B_cache": {
          "attempts": 138,
          "end_to_end_ms": {
            "p50": 857.5018235,
            "p95": 1274.9530827500002
          },
          "reverification_counts": {
            "appr": 42,
            "bundle": 26,
            "cfg": 40,
            "sbom": 12,
            "scan": 16
          },
          "scan_each_ms": {
            "p50": 403.668442,
            "p95": 1009.0634961
          },
          "scan_invocations": 142,
          "scan_total_per_run_ms": {
            "p50": 448.1040165,
            "p95": 1009.4142352499999
          }
        },
        "B_strong": {
          "attempts": 138,
          "end_to_end_ms": {
            "p50": 1000.480753,
            "p95": 1504.84290525
          },
          "reverification_counts": {
            "appr": 56,
            "bundle": 34,
            "cfg": 72,
            "sbom": 34,
            "scan": 56
          },
          "scan_each_ms": {
            "p50": 406.01288250000005,
            "p95": 992.6878048
          },
          "scan_invocations": 182,
          "scan_total_per_run_ms": {
            "p50": 768.0346805,
            "p95": 1004.20343725
          }
        },
        "CSR-Spec": {
          "attempts": 138,
          "end_to_end_ms": {
            "p50": 857.7820845,
            "p95": 1298.6875379500007
          },
          "reverification_counts": {
            "appr": 42,
            "bundle": 26,
            "cfg": 40,
            "sbom": 12,
            "scan": 16
          },
          "scan_each_ms": {
            "p50": 425.17789500000003,
            "p95": 1009.4604973999999
          },
          "scan_invocations": 142,
          "scan_total_per_run_ms": {
            "p50": 463.579066,
            "p95": 1010.3871089
          }
        }
      }
    },
    "reverification_counts": {
      "pure": {
        "B_cache": {
          "appr": 42,
          "bundle": 26,
          "cfg": 40,
          "sbom": 12,
          "scan": 16
        },
        "B_strong": {
          "appr": 56,
          "bundle": 34,
          "cfg": 72,
          "sbom": 34,
          "scan": 56
        },
        "CSR-Spec": {
          "appr": 42,
          "bundle": 26,
          "cfg": 40,
          "sbom": 12,
          "scan": 16
        }
      },
      "simulated": {
        "B_cache": {
          "appr": 42,
          "bundle": 26,
          "cfg": 40,
          "sbom": 12,
          "scan": 16
        },
        "B_strong": {
          "appr": 56,
          "bundle": 34,
          "cfg": 72,
          "sbom": 34,
          "scan": 56
        },
        "CSR-Spec": {
          "appr": 42,
          "bundle": 26,
          "cfg": 40,
          "sbom": 12,
          "scan": 16
        }
      }
    }
  },
  "prerequisites": {
    "offline_mutation_smoke": {
      "detected": 4,
      "required": 4
    },
    "real_gate_controls": {
      "judge_counts": {
        "contract_a_illegal_reuse": 0,
        "later_writer_violations": 0,
        "legitimate_commits": 6,
        "transcript_audit_violations": 0,
        "unauthorized_commits": 0
      },
      "passed": 10,
      "planned": 10
    }
  },
  "recommended_next_action": "DROP_BDG_KEEP_SEMANTICS",
  "record": "summary",
  "reproducibility": {
    "etcd_version": "3.5.5",
    "git_commit": null,
    "interface_sha256": "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad",
    "random_seeds": [
      20261126
    ],
    "stage1_source_sha256": "011a753dda886d12f206e43f6c934234ae837e6efe9a7880ba5c11ff61d5613c",
    "stage2_source_sha256": "d859e70bec991dba0e3ea2555c6f329f380427ed6a8ba87a2f0308bb2f2e0a76"
  },
  "security_gates": {
    "contract_a_illegal_reuse": 0,
    "judge_mutants_killed": "4/4",
    "later_writer_violations": 0,
    "transcript_audit_violations": 0,
    "unauthorized_commits": 0
  },
  "stage": "Stage 3",
  "stage4": "locked",
  "status": {
    "complete": true,
    "error": null,
    "planned_trials": 828,
    "recorded_trials": 828
  },
  "verdict": "INCONCLUSIVE",
  "winning_budget_regions": [
    "1.0x/cap-unlimited"
  ]
}
```
