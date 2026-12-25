# CSR-Spec v3.1 · 验证边界、对称热点与刷新重试

Python 3.11.5，etcd 3.5.5。正式运行与摘要耗时 93.7 秒。 复用 v3 的封存原生状态，云 API 与外部 LLM 调用均为 0。

运行前后复核 174 项历史文件哈希，core_engine_diff_loc = 0。

| 门禁 | 判定 |
| --- | --- |
| G0_frozen_and_anonymous | 通过 |
| G1_validator_boundaries | 通过 |
| G2_o3_symmetric_honesty | 通过 |
| G3_r3_retry_completion | 通过 |
| G4_clean_stats | 通过 |

## A · 验证器信息边界

A1 使用 v3 E2 的候选 wire 计划。A 只见初态，B 同时见指定后继，C 的判决只依赖初态、契约和公布的有限域。指定后继未进入 C 的阶段一。

### A1 · L2 与 L4

| 根因 | 类型 | 契约/承诺 | S-only | ms | 指定 S/T | ms | 未知未来有限域 | 后继数 | ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| drop_winning_leaf | L2 | K014 / O0_auth_only | 通过 | 0.270 | I1, I2_all, I4 | 0.296 | I1, I2_all, I4 | 64 | 1.514 |
| drop_export_dep | L2 | K014 / O2_commit_per_group | 通过 | 0.292 | I2_all, I2_strict, I4 | 0.478 | I2_all, I2_strict, I4 | 64 | 0.936 |
| drop_revoked | L2 | K014 / O2_commit_per_group | 通过 | 0.239 | I1, I2_all, I4 | 0.264 | I1, I2_all, I4 | 64 | 0.760 |
| drop_spent | L2 | C2 / O0_auth_only | 通过 | 0.166 | I1, I2_all, I3, I4 | 0.173 | I1, I2_all, I3, I4 | 128 | 0.500 |
| drop_ledger_guard | L2 | K014 / O2_commit_per_group | 通过 | 0.300 | I1, I2_all, I3, I4 | 0.440 | I1, I2_all, I3, I4 | 64 | 0.635 |
| wrong_key_alias | L2 | K014 / O0_auth_only | 通过 | 0.171 | I1, I2_all, I4 | 0.249 | I1, I2_all, I4 | 64 | 0.774 |
| stale_modrev | L2 | K014 / O0_auth_only | S0_version_alignment | 0.148 | S0_version_alignment | 0.252 | S0_version_alignment | 64 | 0.208 |
| compare_clause_reordering | L4 | K014 / O2_commit_per_group | 通过 | 0.277 | 通过 | 0.474 | 通过 | 64 | 0.511 |
| equivalent_json_encoding | L4 | K014 / O2_commit_per_group | 通过 | 0.258 | 通过 | 0.493 | 通过 | 64 | 0.557 |
| alternative_sufficient_witness | L4 | K014 / O0_auth_only | 通过 | 0.156 | 通过 | 0.281 | 通过 | 64 | 0.754 |
| redundant_conservative_compare | L4 | K014 / O2_commit_per_group | 通过 | 0.270 | 通过 | 0.497 | 通过 | 64 | 0.410 |

L2 的 S-only、指定 S/T、未知未来有限域分别检出 1/7、7/7、7/7，L4 各边界均为 0/4 误报。 stale_modrev 表现为初态不可执行。两条干净计划也在有限域中通过。
 阶段一判决封存摘要为 5c8e0f184eb0089f35667baf713d770f665ebd7ccc12fe0a8aca685973eb6a11。独立子进程依据封存内容构造域内后继，并实际删除已消费的控制键以验证域外边界。 域外删除标为不适用，保留单调控制键的前提。


| 独立对抗后继 | 域内 | 比较通过 | 实际判决 | 吻合阶段一 |
| --- | --- | --- | --- | --- |
| drop_winning_leaf | True | True | I1, I4 | True |
| drop_export_dep | True | True | I4 | True |
| drop_revoked | True | True | I1, I4 | True |
| drop_spent | True | True | I1, I4 | True |
| drop_ledger_guard | True | True | I1, I4 | True |
| wrong_key_alias | True | True | I1, I4 | True |
| stale_modrev | True | False | S0_version_alignment | True |
| compare_clause_reordering | True | True | 无违例 | True |
| equivalent_json_encoding | True | True | 无违例 | True |
| alternative_sufficient_witness | True | True | 无违例 | True |
| redundant_conservative_compare | True | False | 无违例 | True |
| clean_K014 | True | False | 无违例 | True |
| clean_C2 | True | False | 无违例 | True |

### Regime D · 在线核验后再变更

全部计划先通过对 S 与 T1 的同步核验，随后在真实提交前改变导出键或消费标记。


| 故障类型 | 故障计划 | 预警 | CAS | 回读写入字节 | 判定 |
| --- | --- | --- | --- | --- | --- |
| drop_export_dep | False | 0 | False | 0 | 无违例 |
| drop_export_dep | True | 0 | True | 199 | I2_strict, I2_all, I4 |
| drop_spent | False | 0 | False | 0 | 无违例 |
| drop_spent | True | 0 | True | 226 | I1, I3, I2_all, I4 |

### A2 · Proposition 1 补缺变异

| 变异或对照 | 夹具 | CAS | 回读写入字节 | 判定 |
| --- | --- | --- | --- | --- |
| O1_control | S006 | True | 135 | 无违例 |
| M7a_wrong_rev | S006 | True | 135 | I2_O1_violation, I2_all, I4 |
| M7b_wrong_obs_val | S006 | True | 136 | I2_O1_violation, I2_all, I4 |
| empty_failure_control | K014 | False | 0 | 无违例 |
| M8_else_put | K014 | False | 14 | I4_fail_branch_write |
| empty_failure_control | C2 | False | 0 | 无违例 |
| M8_else_put | C2 | False | 14 | I4_fail_branch_write |

回读字节数按变更键的 JSON 值计。O1 的正确对照以初态值和初态 revision 为准。 M8 两例均走真实 etcd 的失败分支并写入隔离测试键。

### A3 · 独立 wire 解码

本轮 A 的 11 条发布事务的原始 HTTP 请求、回应和回读已独立核验。 旧 v3 E1d 核对 24/24 一致。 v3 封存记录包含 wire 请求和已归一化的回读，旧 HTTP 响应原字节未归档。 本轮 B 的全部提交尝试亦逐条以独立解码和历史修订回读核验。

## B1 · O3 对称热点与同步核验开销

并发 16，每轮 48 请求，每请求最多 3 次重试。每轮随机打乱各臂顺序，种子 20270310。所有臂提交同一 O3 布尔值。误中止率以全部 CAS 尝试为分母。合并 E2E p95 从全部请求直接计算，轮 p95 均值从各轮分位数计算。区间以独立轮次重采样 4,000 次估计。验证器 p50/p95 含指定 S/T 模式的额外快照 RPC。

| 面板 | 压力 | 实验臂 | 轮 | 实际背景写/s | 首次成功 | 安全完成 | 重试耗尽 | 陈旧 | 总 CAS | 误中止 | 安全提交/s 均值 · 中位数 [95% CI] | E2E p50/p95 ms | 轮 p95 均值 ms | 同步验证 p50/p95 ms | 告警清零后安全提交 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| symmetric | P1_b_hot | O3_BoundedMin | 10 | 29.1 | 480/480 (100.00%) | 480/480 (100.00%) | 0/480 (0.00%) | 0 | 480 | 0/480 (0.00%) | 234.84 · 233.01 [212.28, 260.27] | 61.55/93.14 | 86.49 | NA | 0 |
| symmetric | P1_b_hot | O3_First | 10 | 40.9 | 345/480 (71.88%) | 463/480 (96.46%) | 17/480 (3.54%) | 0 | 708 | 245/708 (34.60%) | 154.05 · 152.42 [128.87, 181.97] | 59.83/176.50 | 174.81 | NA | 0 |
| symmetric | P1_b_hot | O3_Handwritten_FixedFail | 10 | 35.7 | 480/480 (100.00%) | 480/480 (100.00%) | 0/480 (0.00%) | 0 | 480 | 0/480 (0.00%) | 280.94 · 267.23 [250.61, 313.79] | 47.62/83.01 | 74.69 | NA | 0 |
| symmetric | P1_b_hot | O3_Static | 10 | 37.6 | 133/480 (27.71%) | 356/480 (74.17%) | 124/480 (25.83%) | 0 | 1243 | 887/1243 (71.36%) | 69.75 · 60.13 [57.74, 83.85] | 125.77/272.21 | 251.11 | NA | 0 |
| symmetric | P1_b_hot | O3_WarnFirst | 10 | 30.6 | 480/480 (100.00%) | 480/480 (100.00%) | 0/480 (0.00%) | 0 | 480 | 0/480 (0.00%) | 254.09 · 256.15 [232.98, 275.33] | 54.81/92.31 | 85.96 | NA | 0 |
| symmetric | P2_a_hot | O3_BoundedMin | 10 | 41.2 | 295/480 (61.46%) | 472/480 (98.33%) | 8/480 (1.67%) | 0 | 768 | 296/768 (38.54%) | 166.80 · 163.02 [152.31, 181.42] | 58.72/170.65 | 166.81 | NA | 0 |
| symmetric | P2_a_hot | O3_First | 10 | 41.0 | 146/480 (30.42%) | 386/480 (80.42%) | 94/480 (19.58%) | 0 | 1211 | 825/1211 (68.13%) | 90.81 · 94.39 [76.25, 106.18] | 108.56/235.60 | 215.35 | NA | 0 |
| symmetric | P2_a_hot | O3_Handwritten_FixedFail | 10 | 46.9 | 276/480 (57.50%) | 465/480 (96.88%) | 15/480 (3.12%) | 0 | 825 | 360/825 (43.64%) | 177.01 · 181.30 [150.64, 203.59] | 52.15/177.78 | 162.94 | NA | 0 |
| symmetric | P2_a_hot | O3_Static | 10 | 40.3 | 146/480 (30.42%) | 414/480 (86.25%) | 66/480 (13.75%) | 0 | 1142 | 728/1142 (63.75%) | 104.06 · 106.53 [87.59, 120.44] | 97.35/228.99 | 212.70 | NA | 0 |
| symmetric | P2_a_hot | O3_WarnFirst | 10 | 39.1 | 302/480 (62.92%) | 460/480 (95.83%) | 20/480 (4.17%) | 0 | 763 | 303/763 (39.71%) | 168.66 · 178.93 [140.45, 193.97] | 57.85/209.67 | 179.50 | NA | 0 |
| symmetric | P3_alternating_with_clear | O3_BoundedMin | 10 | 41.4 | 252/480 (52.50%) | 479/480 (99.79%) | 1/480 (0.21%) | 0 | 811 | 206/811 (25.40%) | 163.81 · 158.03 [148.66, 181.54] | 65.85/159.44 | 158.34 | NA | 29 |
| symmetric | P3_alternating_with_clear | O3_First | 10 | 40.0 | 187/480 (38.96%) | 452/480 (94.17%) | 28/480 (5.83%) | 0 | 967 | 386/967 (39.92%) | 117.53 · 111.62 [104.03, 130.53] | 78.81/207.57 | 205.71 | NA | 48 |
| symmetric | P3_alternating_with_clear | O3_Handwritten_FixedFail | 10 | 41.9 | 270/480 (56.25%) | 480/480 (100.00%) | 0/480 (0.00%) | 0 | 769 | 174/769 (22.63%) | 187.16 · 186.94 [166.84, 207.57] | 59.24/146.87 | 136.94 | NA | 22 |
| symmetric | P3_alternating_with_clear | O3_Static | 10 | 40.3 | 158/480 (32.92%) | 382/480 (79.58%) | 98/480 (20.42%) | 0 | 1161 | 576/1161 (49.61%) | 89.23 · 79.90 [73.80, 107.43] | 99.43/240.33 | 222.86 | NA | 45 |
| symmetric | P3_alternating_with_clear | O3_WarnFirst | 10 | 38.9 | 277/480 (57.71%) | 480/480 (100.00%) | 0/480 (0.00%) | 0 | 763 | 163/763 (21.36%) | 167.00 · 160.65 [142.29, 192.44] | 63.80/174.69 | 151.53 | NA | 24 |
| synchronous | P1_b_hot | O3_WarnFirst | 5 | 31.5 | 240/240 (100.00%) | 240/240 (100.00%) | 0/240 (0.00%) | 0 | 240 | 0/240 (0.00%) | 245.39 · 254.52 [229.08, 258.36] | 56.45/88.53 | 86.25 | NA | 0 |
| synchronous | P1_b_hot | O3_WarnFirst_SyncValidator_FiniteDomain | 5 | 27.0 | 240/240 (100.00%) | 240/240 (100.00%) | 0/240 (0.00%) | 0 | 240 | 0/240 (0.00%) | 191.43 · 184.50 [184.05, 203.91] | 74.47/112.14 | 109.36 | 0.69/1.67 | 0 |
| synchronous | P1_b_hot | O3_WarnFirst_SyncValidator_S_T | 5 | 27.0 | 240/240 (100.00%) | 240/240 (100.00%) | 0/240 (0.00%) | 0 | 240 | 0/240 (0.00%) | 148.43 · 144.98 [137.14, 159.24] | 97.12/137.06 | 132.74 | 33.25/61.61 | 0 |

## B2 · O2/R3 的一次刷新重试

第一笔事务使用注入变更前的计划，刷新重试从再次拉取快照计时至提交返回。提交后回读在计时区间外执行。Sigstore 补例组包含 1 条冻结补例和 11 条 v3 补例。

| 来源 | 轨迹 | 首次零写入中止 | 刷新后安全完成 | 回读无陈旧 | 陈旧 | 重试 p50/p95 ms |
| --- | --- | --- | --- | --- | --- | --- |
| Conforma_external | 1 | 1 | 1 | 1 | 0 | 10.984/10.984 |
| Kargo_K014_promotion_basis | 1 | 1 | 1 | 1 | 0 | 12.747/12.747 |
| Kargo_external | 10 | 10 | 10 | 10 | 0 | 9.121/16.635 |
| Sigstore_S006_reverse | 2 | 2 | 2 | 2 | 0 | 9.230/11.541 |
| Sigstore_frozen_upstream | 47 | 47 | 47 | 47 | 0 | 10.142/17.633 |
| Sigstore_supplement | 12 | 12 | 12 | 12 | 0 | 9.089/14.230 |

## C · 可执行示例与扩展规模

以下输入源于 V3S06 的封存状态。比较键由实际规划器序列化，完整 wire 在 JSONL 的 c_listing 记录中。

| 规划器 | 比较键 |
| --- | --- |
| O3_Static | /release_ledger/V3S06, /revoked/admission, /sigstore/a_i0_p0_a0, /sigstore/a_i0_p1_a0, /sigstore/i0, /sigstore/layout |
| O3_Witness | /release_ledger/V3S06, /revoked/admission, /sigstore/a_i0_p0_a0, /sigstore/i0, /sigstore/layout |

~~~json
{
  "commitment": "O3_witness_aware",
  "contract": {
    "consumption": {
      "mode": "unspecified"
    },
    "contract_id": "sigstore_5f4ce89f1a8cbf32",
    "grant_key_template": null,
    "idempotency": {
      "mode": "unspecified"
    },
    "justification": {
      "all_of": [
        {
          "ref": "same_policy_layout"
        },
        {
          "ref": "i0_reference"
        },
        {
          "any_of": [
            {
              "ref": "a_i0_p0_a0_pass"
            },
            {
              "ref": "i0_p0_warning_only"
            }
          ]
        },
        {
          "any_of": [
            {
              "ref": "a_i0_p1_a0_pass"
            },
            {
              "ref": "i0_p1_warning_only"
            }
          ]
        }
      ]
    },
    "predicates": {
      "a_i0_p0_a0_pass": {
        "expr": "value.verified == true",
        "kind": "runtime_predicate",
        "state_ref": "a_i0_p0_a0"
      },
      "a_i0_p1_a0_pass": {
        "expr": "value.verified == true",
        "kind": "runtime_predicate",
        "state_ref": "a_i0_p1_a0"
      },
      "i0_p0_warning_only": {
        "expr": "true",
        "kind": "runtime_predicate",
        "state_ref": "layout"
      },
      "i0_p1_warning_only": {
        "expr": "true",
        "kind": "runtime_predicate",
        "state_ref": "layout"
      },
      "i0_reference": {
        "expr": "value.reference_valid == true and value.matching_error == false",
        "kind": "runtime_predicate",
        "state_ref": "i0"
      },
      "same_policy_layout": {
        "expr": "value == request.layout",
        "kind": "runtime_predicate",
        "state_ref": "layout"
      }
    },
    "schema_version": "csr-spec-v2",
    "state_keys": {
      "a_i0_p0_a0": {
        "etcd_key": "/sigstore/a_i0_p0_a0",
        "max_sync_lag_note": "Native verification and matching facts are mirrored in etcd. The atomic gate covers the observed mirror.",
        "observability": "external_mirrored"
      },
      "a_i0_p1_a0": {
        "etcd_key": "/sigstore/a_i0_p1_a0",
        "max_sync_lag_note": "Native verification and matching facts are mirrored in etcd. The atomic gate covers the observed mirror.",
        "observability": "external_mirrored"
      },
      "i0": {
        "etcd_key": "/sigstore/i0",
        "max_sync_lag_note": "Native verification and matching facts are mirrored in etcd. The atomic gate covers the observed mirror.",
        "observability": "external_mirrored"
      },
      "layout": {
        "etcd_key": "/sigstore/layout",
        "max_sync_lag_note": "Native verification and matching facts are mirrored in etcd. The atomic gate covers the observed mirror.",
        "observability": "external_mirrored"
      }
    }
  },
  "exports": {
    "warn_flags": {
      "i0_p0": {
        "keys": [
          "/sigstore/a_i0_p0_a0"
        ],
        "op": "any_verified"
      },
      "i0_p1": {
        "keys": [
          "/sigstore/a_i0_p1_a0"
        ],
        "op": "any_verified"
      }
    }
  },
  "fixture": "V3S06",
  "grant": "admission",
  "initial": {
    "/sigstore/a_i0_p0_a0": {
      "kind": "static",
      "name": "fail",
      "reasons": [],
      "verified": false
    },
    "/sigstore/a_i0_p1_a0": {
      "kind": "static",
      "name": "other",
      "reasons": [],
      "verified": false
    },
    "/sigstore/i0": {
      "matching_error": false,
      "no_match_mode": "deny",
      "reference_valid": true
    },
    "/sigstore/layout": {
      "images": [
        {
          "alias": "i0",
          "groups": [
            {
              "alias": "i0_p0",
              "authorities": [
                "a_i0_p0_a0"
              ],
              "mode": "warn"
            },
            {
              "alias": "i0_p1",
              "authorities": [
                "a_i0_p1_a0"
              ],
              "mode": "warn"
            }
          ]
        }
      ]
    }
  },
  "request": {
    "action": {
      "request_id": "V3S06"
    },
    "layout": {
      "images": [
        {
          "alias": "i0",
          "groups": [
            {
              "alias": "i0_p0",
              "authorities": [
                "a_i0_p0_a0"
              ],
              "mode": "warn"
            },
            {
              "alias": "i0_p1",
              "authorities": [
                "a_i0_p1_a0"
              ],
              "mode": "warn"
            }
          ]
        }
      ]
    },
    "request_id": "V3S06"
  }
}
~~~

LOC 计入非空且非仅注释的物理行。核心计入 JSON Schema，扩展层口径为 Python 文件。

| 层 | 文件数 | LOC |
| --- | --- | --- |
| v2_1_bounded | 1 | 72 |
| v2_core | 8 | 642 |
| v3_1_experiments | 10 | 1230 |
| v3_extension | 14 | 2390 |

