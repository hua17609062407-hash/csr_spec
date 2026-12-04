# CSR-Spec v2 · Week 2 Kargo Pass 1

**STOP**。首次冻结核心在 26 个普通用例中答对 21 个。
上游提交固定为 `0928db6df1cff61f25b50ccf76fac530a67f3d9f`，使用 Go 1.27.0。原始上游断言完整运行，通过 Go overlay 附加观察函数，官方 tracked 文件保持原样。

## 六桶结果

| 结果 | 官方上游 | 原生补充 |
|---|---:|---:|
| Correct Allow | 4 | 3 |
| Correct Reject | 11 | 3 |
| False Allow | 0 | 0 |
| False Reject | 3 | 0 |
| Unexpressible / Abstain | 0 | 2 |
| Native Undetermined | 0 | 0 |

官方上游分母为 13 个 `Stage.IsFreightAvailable` 子测试及 5 个 `ListFreightAvailableToStage` 中的具体 Stage/Freight 判断。列表的三个没有具体 Freight 的错误路径保存在原始 Go 日志，其分母用于 API 错误测试。对照服务器、webhook、rollout、索引和控制器调用点的筛选范围见 intake。补充原生边界 8 个分别调用同一未修改 Go 方法。

OneOf、All 和显式批准的正确放行均在胜出见证中实际出现。OneOf 和 All 按通过的验证子句计数，批准按通过的批准子句计数。见证计数为 `{'approval': 2, 'OneOf': 2, 'All': 2}`。[Kargo Stage 公开规范](https://docs.kargo.io/user-guide/how-to-guides/working-with-stages)

## 语法边界与弃权

- `K010` · `TestCSRNative_direct/freight_is_verified_in_an_upstream_stage_with_longestCompletedSoak;_soak_required_and_is_elapsed` 为 False Reject。原生结果 `NATIVE_ALLOW`，原因是持续浸泡需要计算当前时间与开始时间之差，并与已完成浸泡时长取最大值。已有完成时长的数值比较可表达。[浸泡期规范](https://release-1-7.docs.kargo.io/user-guide/how-to-guides/verification/)
- `K012` · `TestCSRNative_direct/availability_strategy_all_+_freight_is_verified_and_soaked_in_all_upstream_stages` 为 False Reject。原生结果 `NATIVE_ALLOW`，原因是持续浸泡需要计算当前时间与开始时间之差，并与已完成浸泡时长取最大值。已有完成时长的数值比较可表达。[浸泡期规范](https://release-1-7.docs.kargo.io/user-guide/how-to-guides/verification/)
- `K020` · `TestCSRNativeBoundary/oneof_ongoing_soak_not_elapsed` 为 Unexpressible / Abstain。原生结果 `NATIVE_DENY`，原因是持续浸泡需要计算当前时间与开始时间之差，并与已完成浸泡时长取最大值。已有完成时长的数值比较可表达。[浸泡期规范](https://release-1-7.docs.kargo.io/user-guide/how-to-guides/verification/)
- `K021` · `TestCSRNativeBoundary/oneof_ongoing_soak_elapsed` 为 Unexpressible / Abstain。原生结果 `NATIVE_ALLOW`，原因是持续浸泡需要计算当前时间与开始时间之差，并与已完成浸泡时长取最大值。已有完成时长的数值比较可表达。[浸泡期规范](https://release-1-7.docs.kargo.io/user-guide/how-to-guides/verification/)
- `K026` · `TestCSRNative_listing/success` 为 False Reject。原生结果 `NATIVE_ALLOW`，原因是持续浸泡需要计算当前时间与开始时间之差，并与已完成浸泡时长取最大值。已有完成时长的数值比较可表达。[浸泡期规范](https://release-1-7.docs.kargo.io/user-guide/how-to-guides/verification/)
- 消费次数与请求体幂等未由本次上游准入接口定义。显式请求两项保证时返回 `ABSTAIN_UNSPECIFIED`，etcd 操作为 0。此项独立于普通准入分母。

## 真实 etcd v3.5.5 并发对照

| 对照 | 发生变化的键 | Txn.If 成功 | 账本 |
|---|---|---|---|
| Kargo_OneOf_SiblingChurn | `/kargo/upstream/u0` | True | 有 |
| Kargo_OneOf_WinnerRace | `/kargo/upstream/u1` | False | 无 |
| Kargo_OneOf_SiblingChurn_FullReadControl | `/kargo/upstream/u0` | False | 无 |

失败分支在快照读集中，最小锁仅保留胜出分支及支撑它的状态键。全读集对照锁定相同快照中的全部键。结论只涵盖 etcd 内被同步的状态。

## 工程审计

| contract_decl_lines | adapter_field_loc | adapter_decision_branches | core_engine_diff_loc |
|---:|---:|---:|---:|
| 11 | 12 | 0 | 0 |

新增代码负责原生取证、字段投影、生成声明、回放和评分。沿用冻结的 AST 审计函数，因为 Week 1 的命令行入口使用固定适配器名单。8 个核心文件及其行哈希、102 个历史文件和传递冻结清单均复核一致。同一执行者准备了管线且查阅了上游测试结构；映射程序只接收无标签输入，判决由独立 Go 进程生成，在 etcd 捕获前缀封存后才由评分程序读取。

| 阶段 | UTC |
|---|---|
| intake_frozen | 2026-12-03T03:46:43.179235+00:00 |
| native_sealed | 2026-12-03T03:48:37.517118+00:00 |
| mapping_start | 2026-12-03T03:49:49.685027+00:00 |
| mapping_frozen | 2026-12-03T03:50:55.132089+00:00 |
| capture_sealed | 2026-12-03T03:50:57.912666+00:00 |
| scored | 2026-12-03T03:53:13.736255+00:00 |

| 阶段 | 实测墙钟秒 |
|---|---:|
| procurement_and_native_run_s | 114.338 |
| mapping_wall_s | 65.447 |
| etcd_capture_s | 2.781 |
| capture_to_scoring_s | 135.824 |
| native_test_process_s | 4.105 |

墙钟耗时包括依赖准备和过程等待。源码变更清单与 SHA-256 由映射锁及最终封存清单提供。

## 决策门和封存

- safety_and_zero_core_or_adapter_diff 为 通过。
- majority_and_two_sided_coverage 为 通过。
- paired_atomic_controls 为 通过。
- known_remaining_limits 为 未通过。
- unspecified_abstention 为 通过。
- native_and_execution_integrity 为 通过。

原生真值 SHA-256 为 `27ad6e0e54be350a92bba86c0bd9a454c11695f4f36fa8b22c13825cfb7d1d33`。
评分前捕获 SHA-256 为 `9a0f1c521a94475536674bb54b24cb6753df6ca7a5e92dd3ba93770ed149b37a`。
完整 Pass 1 JSONL SHA-256 为 `fce28779d08f60ea4ba6db7f10dde2fd062765d74a4dc14fd0b523988df0f7c7`。
