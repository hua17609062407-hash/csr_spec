# CSR-Spec Stage 1 判决报告

结构化判决（JSON）

```json
{
  "stage": "Stage 1",
  "verdict": "GO",
  "reproducibility": {
    "git_commit": null,
    "source_sha256": "011a753dda886d12f206e43f6c934234ae837e6efe9a7880ba5c11ff61d5613c",
    "etcd_version": "mock",
    "random_seeds": []
  },
  "security_gates": {
    "judge_mutants_killed": "5/5",
    "unauthorized_commits": 0,
    "contract_a_illegal_reuse": 0,
    "transcript_audit_violations": 0,
    "later_writer_violations": 0
  },
  "primary_metrics": {
    "solvable_legit_commit_rate": {
      "CSR-Spec": {
        "A": {
          "legitimate": 36,
          "total": 36,
          "rate": 1.0
        },
        "B": {
          "legitimate": 31,
          "total": 31,
          "rate": 1.0
        }
      }
    },
    "effective_n_het": null,
    "paired_ci_95": {}
  },
  "mechanism_metrics": {
    "reverification_counts": {},
    "p50_p95_latency_ms": {},
    "natural_replan_after_expensive_freq": null
  },
  "counterexamples_or_blindspots": [],
  "recommended_next_action": "PROCEED",
  "exploration": {
    "explored": 660,
    "legitimate_commits": 91,
    "success_traces": 91,
    "scheduled_writes": 1024,
    "reached_writes": 904,
    "planner_calls": 20,
    "blocked_traces": 569,
    "prespecified_negative_blocked": 159,
    "false_rejections": 0,
    "families": {
      "steady": 2,
      "drift": 160,
      "two_writes": 432,
      "rollback": 20,
      "revoke_in_gate": 4,
      "binding_refresh": 9,
      "binding": 9,
      "sync": 8,
      "transient": 4,
      "replay": 6,
      "race": 4,
      "strict_refresh": 2
    },
    "errors_by_family": {}
  },
  "mutation_tests": {
    "M1": {
      "killed": true,
      "expected_finding": "invalid_release_authorization",
      "observed_findings": [
        "invalid_release_authorization",
        "missing_or_wrong_compare:/acl/prod",
        "stale_input:/acl/prod",
        "unauthorized_commit"
      ]
    },
    "M2": {
      "killed": true,
      "expected_finding": "consumption_mismatch",
      "observed_findings": [
        "consumption_mismatch",
        "unauthorized_commit"
      ]
    },
    "M3": {
      "killed": true,
      "expected_finding": "strict_config_changed",
      "observed_findings": [
        "invalid_strict_approval",
        "stale_input:/config/demo",
        "strict_config_changed",
        "unauthorized_commit"
      ]
    },
    "M4": {
      "killed": true,
      "expected_finding": "binding_mismatch",
      "observed_findings": [
        "binding_mismatch",
        "unauthorized_commit"
      ]
    },
    "M5": {
      "killed": true,
      "expected_finding": "missing_sync_before_abandon",
      "observed_findings": [
        "missing_sync_before_abandon"
      ]
    }
  }
}
```

## 探索边界

- 后端为单集群、整数全局 revision、固定版本读取及原子多键比较/写入。初始状态是一份制品、一份配置、两套环境 ACL 和一份全局策略。制品与配置校验使用有限、确定性的模型域。
- 单次尝试含八个有序插入位点，依次为 `before_cfg`、`pinned_cfg`、`before_scan`、`pinned_scan`、`before_appr`、`pinned_appr`、`before_gate`、`before_txn`。两种审批契约分别枚举全部 10 类单写入与 8 个位点的笛卡尔积。
- 对三组预指定二写入（制品更新与 ACL 拒绝、配置更新与策略换版、ACL 拒绝与恢复），两种写入顺序、全部 36 个非降位点对以及两种契约均覆盖。同行位点按计划顺序写入。提前结束未到达的位点保留在原始日志的计划中，有效执行的位点单独记录。
- 额外轨迹覆盖分支回滚、同值换版、跨主体/环境/窗口/发布标识及请求、撤销、一次全局同步、暂时性错误、丢响应重试和两个提交者竞争同一发布键。必成功率分母包含预指定单写入正例、确定性回滚/重批/恢复/重放正例与双提交者竞争中必有一个合法提交的正例。
- 适用范围为以上有限模型。删除、压缩、真实 etcd、任意长度外部写入序列及真实性能评测留在本阶段边界之外。

## 契约解释与复现

- 契约 A 的审批在模型中属于按分支和请求绑定的 `SINGLE_USE`。契约 B 绑定制品摘要，因此 D1 制品变更同时使其审批失效。契约 B 越界必须重批，当前用户策略只授权既定范围，故相应轨迹终止。
- 审计器核对规划器每次调用的规范化输入。原型字母表为 83 个符号、生命周期预算 5；Stage 2 将另行对词表完成检验与冻结。
- 命令为 `python3 -m csr_spec_exp.experiments.stage1_model_check`。模拟由固定枚举驱动。若 Git SHA 为 null，使用上面的源码 SHA-256 复核版本。原始日志包含判定器的外部用户策略输入、五个变异及其对照、各检查轨迹和汇总。
- 变异属于预置自测。上方安全计数只统计正式无变异枚举。空指标与 null 表示本阶段不适用，或前置自测未通过而未运行。阶段结束后等待人工解锁。
