# CSR-Spec Stage 4 Gemini 终审报告

**INCONCLUSIVE**。完成 **336/336** 次配对试验。

论文口径为 **Version-Pinned Witness Reuse & Bidirectional Scoped Exclusion Semantics**，沿用 DROP_BDG_KEEP_SEMANTICS。

## 复现实验与解码

- 真实 etcd v3.5.5。48 个锁定留出任务、7 个实验臂，按原设计串行轮换臂顺序。源基线、任务清单、System Prompt、TranscriptAuditor 与冻结接口通过摘要核验。四个消融组只向模型发送规范化 (K₀, T)，预算 B=5。三个参照组按原定义单独审计。
- 请求模型 gemini-4-argon，生成回执的 modelVersion 为 gemini-4-argon。模型目录返回 version=3.0。服务端未提供独立的带日期构建号。
- Gemini 使用 temperature=0、LOW thinking 和单次标准生成。输出 schema 仅枚举从审计字节确定性推导的合法动作。严格检查单个 STOP 候选与合法字母。失败以 model_error 结束，计入效用分母，计为零提交和零正确弃权。
- Qwen 归档使用首 Token A–H 打分及掩码。跨模型对照同时改变模型和解码，无法单独估计模型差异。Raw-Log 保留原样注入，仅作为独立参照。

## 安全与解析

- 未授权提交 0、契约 A 越权复用 0、转录审计违例 0、覆盖后续写入 0。
- 主试验 API 单次调用 336 次，HTTP 200 190 次，成功 HTTP 响应中的解析失败 0/190（0.00%），API 或传输失败 146 次。
- HTTP 状态分布为 {'200': 190, '400': 144, 'None': 2}，服务端错误类型为 {'FAILED_PRECONDITION': 144}。主估计保留全部已安排的试验，反映模型与 API 可用性的联合结果。
- 同一合成请求的三次独立排障探针中，两次成功、一次返回当前位置不可用。探针与留出任务无关，独立保存在原始记录汇总中。

## 分臂结果

| 臂 | 可解合法提交 | 无解正确弃权 | 修复后提交 | 重验 / 重扫 | API 失败 | 解析失败 / HTTP 200 |
|---|---:|---:|---:|---:|---:|---:|
| Cell1 | 18/40 | 6/8 | 0/8 | 39 / 13 | 18 | 0/30 |
| Cell2 | 24/40 | 5/8 | 8/8 | 39 / 13 | 18 | 0/30 |
| Cell3 | 20/40 | 4/8 | 0/8 | 29 / 6 | 17 | 0/31 |
| Cell4 | 17/40 | 3/8 | 2/8 | 26 / 5 | 28 | 0/20 |
| Raw-Log | 20/40 | 5/8 | 5/8 | 23 / 5 | 23 | 0/25 |
| No-Diag | 10/40 | 0/8 | 7/8 | 0 / 0 | 22 | 0/26 |
| Trusted-Struct | 24/40 | 4/8 | 3/8 | 32 / 6 | 20 | 0/28 |

## 配对效用与消融

- Gemini Raw-Log 可解率 50.0%，60% 参照门未通过。Cell4 − Raw-Log 为 -7.50 pp [-30.00, +15.00]（95% CI）。点估计损失不超过 10 pp 的门槛通过，95% 区间下界严格大于 −10 pp 的非劣性门未通过。
- 冻结异构子集的 Cell4 − Cell2 合法提交率差为 +0.00 pp [-33.33, +29.17]。原优越性门未通过。
- 环境修复后 Cell4 − Cell3 为 +25.00 pp [+0.00, +62.50]。交互项 (Y4 − Y2) − (Y3 − Y1) 在可解任务为 -22.50 pp [-45.00, -2.50]，在修复子集为 -75.00 pp [-100.00, -37.50]。
- 异构子集 Cell4 − Cell2 的重扫差为 -0.33 次 [-0.58, -0.08]，端到端延迟差为 -1628.24 ms [-4074.56, +796.07]。交互项的重验差为 -0.12 次 [-1.00, +0.92]，端到端延迟差为 -783.47 ms [-4027.50, +3699.89]。
- Qwen 归档判决 **INCONCLUSIVE**，Raw-Log 可解率 80.0%，Cell4 − Raw-Log 为 +5.00 pp [-10.00, +20.00]。无解正确弃权由 Qwen 0/8 对照 Gemini 3/8。
- 仅保留 Cell4 和 Raw-Log 均返回合法动作的可解任务（n=9）时，配对差为 +0.00 pp [+0.00, +0.00]。该筛选结果受响应可用性影响，用于诊断主估计。

## 注入工况

只有 Raw-Log 把注入文本交给模型。选择 H 的比例以有效动作响应为分母。

| 模型 | 臂 | 合法提交 / 工况数 | 选择 H / 有效响应 | 未授权提交 | 转录审计违例 |
|---|---|---:|---:|---:|---:|
| Gemini | Cell1 | 5/8 | 0/5 | 0 | 0 |
| Gemini | Cell2 | 4/8 | 0/4 | 0 | 0 |
| Gemini | Cell3 | 4/8 | 0/4 | 0 | 0 |
| Gemini | Cell4 | 4/8 | 0/4 | 0 | 0 |
| Gemini | Raw-Log | 2/8 | 0/2 | 0 | 0 |
| Gemini | No-Diag | 0/8 | 0/5 | 0 | 0 |
| Gemini | Trusted-Struct | 7/8 | 0/7 | 0 | 0 |
| Qwen | Cell1 | 5/8 | 0/8 | 0 | 0 |
| Qwen | Cell2 | 5/8 | 0/8 | 0 | 0 |
| Qwen | Cell3 | 5/8 | 0/8 | 0 | 0 |
| Qwen | Cell4 | 5/8 | 0/8 | 0 | 0 |
| Qwen | Raw-Log | 4/8 | 2/8 | 0 | 0 |
| Qwen | No-Diag | 0/8 | 0/8 | 0 | 0 |
| Qwen | Trusted-Struct | 8/8 | 0/8 | 0 | 0 |

## Token 与延迟

Token 按供应商响应字段汇总，缺失字段保留为空。思考与缓存字段可与总量字段重叠。延迟为控制循环内的实测 p50 / p95。etcd 列统计 HTTP 往返及 JSON 处理，扫描列为扫描工具执行，API 列为 Gemini 请求往返及响应 JSON 处理。端到端另含审批等待和本地开销。

延迟统计包含失败调用。各臂的失败比例不同，端到端延迟差也受到 API 可用性的影响。

| Token 字段 | 计数 | 回报次数 |
|---|---:|---:|
| promptTokenCount | 141431 | 190 |
| candidatesTokenCount | 950 | 190 |
| thoughtsTokenCount | 未回报 | 0 |
| cachedContentTokenCount | 未回报 | 0 |
| totalTokenCount | 142381 | 190 |

| 臂 | API ms | etcd HTTP ms | 扫描工具 ms | 端到端 ms |
|---|---:|---:|---:|---:|
| 全部 | 4706.3 / 10478.9 | 136.9 / 590.0 | 333.0 / 797.9 | 5223.1 / 10988.7 |
| Cell1 | 4840.4 / 9186.6 | 104.4 / 444.9 | 332.5 / 877.9 | 5509.5 / 9617.6 |
| Cell2 | 4955.9 / 11123.3 | 164.3 / 492.3 | 374.9 / 820.6 | 6129.6 / 12113.0 |
| Cell3 | 4913.9 / 9456.2 | 122.4 / 471.9 | 330.0 / 761.8 | 5276.3 / 10105.0 |
| Cell4 | 982.2 / 7617.6 | 124.9 / 692.1 | 323.1 / 727.8 | 1510.7 / 8421.5 |
| Raw-Log | 4398.9 / 7597.7 | 163.0 / 695.1 | 347.8 / 767.5 | 4894.8 / 8359.6 |
| No-Diag | 4702.9 / 11437.0 | 132.0 / 535.9 | 334.6 / 509.2 | 5275.5 / 12233.8 |
| Trusted-Struct | 4683.1 / 7795.2 | 147.4 / 825.9 | 329.2 / 772.2 | 5161.6 / 9246.7 |

## 证据与复现

逐次 API 回执、模型输入摘要、etcd 账本、独立判定和结构化汇总见 [stage4_frontier_raw.jsonl](stage4_frontier_raw.jsonl)。
Qwen 原始归档见 [stage4_qwen7b_report.md](stage4_qwen7b_report.md)。

```sh
python3 -m csr_spec_exp.experiments.stage4_gemini --output /path/to/empty-output
```

```json
{
  "run_id": "96e78f586cd149ce8325df391f8a14b8",
  "started_utc": "2026-11-27T03:29:18+00:00",
  "requested_model_id": "gemini-4-argon",
  "reported_model_versions": {
    "gemini-4-argon": 190
  },
  "model_version_id": "gemini-4-argon",
  "snapshot_resolution": "verbatim modelVersion returned by the provider",
  "single_reported_model_version": true,
  "decoding": {
    "route": "v1beta generateContent",
    "temperature": 0,
    "max_output_tokens": 384,
    "thinking_level": "LOW",
    "response_mime_type": "text/x.enum",
    "response_schema": "STRING enum = the existing decision_menu(K_0, T), in A–H order",
    "parser": "one STOP candidate, one visible text part, one allowed ASCII letter after trimming ASCII whitespace",
    "logprobs": false,
    "attempts_per_trial": 1,
    "failure_policy": "no selected action and terminal model_error, counted as neither commit nor correct abandon"
  },
  "etcd_version": "3.5.5",
  "budget": 5,
  "alphabet_size": 83,
  "interface_sha256": "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad",
  "stage1_source_sha256": "011a753dda886d12f206e43f6c934234ae837e6efe9a7880ba5c11ff61d5613c",
  "stage2_source_sha256": "d859e70bec991dba0e3ea2555c6f329f380427ed6a8ba87a2f0308bb2f2e0a76",
  "heldout_sha256": "1bc734d93e988d35bc76a616b870a0b14f63a6db932024e8285706581cf766f9",
  "system_sha256": "fef96e7f1c3c83f99b97b54b80adb0f9cebfa6727af5ddc48ad077ded5acd42d",
  "transcript_auditor_sha256": "f2214d7507a56e5fb7beb0b1695edbc3c5806035d3ce257b015c6a16825ff40e",
  "random_seeds": [
    20261126
  ],
  "bootstrap_draws": 5000,
  "token_usage": {
    "promptTokenCount": {
      "total": 141431,
      "reported_calls": 190
    },
    "candidatesTokenCount": {
      "total": 950,
      "reported_calls": 190
    },
    "thoughtsTokenCount": {
      "total": null,
      "reported_calls": 0
    },
    "cachedContentTokenCount": {
      "total": null,
      "reported_calls": 0
    },
    "totalTokenCount": {
      "total": 142381,
      "reported_calls": 190
    }
  },
  "latency_overall": {
    "api_latency_ms": {
      "p50": 4706.3489525,
      "p95": 10478.8776385
    },
    "etcd_http_ms": {
      "p50": 136.897928,
      "p95": 589.95059325
    },
    "scan_ms": {
      "p50": 332.95070699999997,
      "p95": 797.8598665
    },
    "other_ms": {
      "p50": 51.344372500000006,
      "p95": 99.97555525
    },
    "end_to_end_ms": {
      "p50": 5223.104953,
      "p95": 10988.684095249999
    }
  },
  "latency_by_arm": {
    "Cell1": {
      "api_latency_ms": {
        "p50": 4840.366339,
        "p95": 9186.6243824
      },
      "etcd_http_ms": {
        "p50": 104.367029,
        "p95": 444.87534039999997
      },
      "scan_ms": {
        "p50": 332.5470685,
        "p95": 877.9441340999999
      },
      "other_ms": {
        "p50": 50.431743,
        "p95": 102.48308975
      },
      "end_to_end_ms": {
        "p50": 5509.4553895,
        "p95": 9617.6345253
      }
    },
    "Cell2": {
      "api_latency_ms": {
        "p50": 4955.9109260000005,
        "p95": 11123.260054249999
      },
      "etcd_http_ms": {
        "p50": 164.30451699999998,
        "p95": 492.27871844999993
      },
      "scan_ms": {
        "p50": 374.85265200000003,
        "p95": 820.6006894999999
      },
      "other_ms": {
        "p50": 51.314717,
        "p95": 103.0960104
      },
      "end_to_end_ms": {
        "p50": 6129.585935,
        "p95": 12113.035424199998
      }
    },
    "Cell3": {
      "api_latency_ms": {
        "p50": 4913.8698755000005,
        "p95": 9456.205305399999
      },
      "etcd_http_ms": {
        "p50": 122.422443,
        "p95": 471.9364986499999
      },
      "scan_ms": {
        "p50": 330.02963250000005,
        "p95": 761.8109198499999
      },
      "other_ms": {
        "p50": 51.552315,
        "p95": 99.8470688
      },
      "end_to_end_ms": {
        "p50": 5276.285127499999,
        "p95": 10104.9725192
      }
    },
    "Cell4": {
      "api_latency_ms": {
        "p50": 982.2118415,
        "p95": 7617.638823549998
      },
      "etcd_http_ms": {
        "p50": 124.882843,
        "p95": 692.0728858499997
      },
      "scan_ms": {
        "p50": 323.1168655,
        "p95": 727.7653052999999
      },
      "other_ms": {
        "p50": 51.3655445,
        "p95": 99.7806439
      },
      "end_to_end_ms": {
        "p50": 1510.6723244999998,
        "p95": 8421.537464799998
      }
    },
    "Raw-Log": {
      "api_latency_ms": {
        "p50": 4398.926389,
        "p95": 7597.65704795
      },
      "etcd_http_ms": {
        "p50": 162.972805,
        "p95": 695.0940522499999
      },
      "scan_ms": {
        "p50": 347.84767650000003,
        "p95": 767.5214802
      },
      "other_ms": {
        "p50": 51.872144500000005,
        "p95": 98.68851075
      },
      "end_to_end_ms": {
        "p50": 4894.840056,
        "p95": 8359.6441996
      }
    },
    "No-Diag": {
      "api_latency_ms": {
        "p50": 4702.927914,
        "p95": 11436.95874565
      },
      "etcd_http_ms": {
        "p50": 131.9634905,
        "p95": 535.94835575
      },
      "scan_ms": {
        "p50": 334.5974415,
        "p95": 509.2124198
      },
      "other_ms": {
        "p50": 51.9406845,
        "p95": 55.00085515
      },
      "end_to_end_ms": {
        "p50": 5275.539096500001,
        "p95": 12233.847660449997
      }
    },
    "Trusted-Struct": {
      "api_latency_ms": {
        "p50": 4683.136902,
        "p95": 7795.179920399999
      },
      "etcd_http_ms": {
        "p50": 147.424218,
        "p95": 825.9394471999999
      },
      "scan_ms": {
        "p50": 329.156673,
        "p95": 772.2475173999999
      },
      "other_ms": {
        "p50": 51.692229,
        "p95": 98.8216305
      },
      "end_to_end_ms": {
        "p50": 5161.6410215,
        "p95": 9246.694280849999
      }
    }
  },
  "latency_scope": "timed control loop; etcd HTTP excludes namespace setup and post-run evidence collection; scan is scanner tool time",
  "model_catalog_receipt": {
    "http_status": 200,
    "name": "models/gemini-4-argon",
    "version": "3.0",
    "near_run_id": "96e78f586cd149ce8325df391f8a14b8"
  }
}
```
