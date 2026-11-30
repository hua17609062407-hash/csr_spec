# Exp 3 冻结词表下的故障机制诊断泛化 · 终审

**COMPLETE**。Phase 3.2 完成 264/264 个模型试验。DeepSeek 预检 HTTP 200 为 10/10。轮次结束后暂停，等待人工终审。

- 基准 SHA-256 为 `e49f42ede0b7b7f16b7b5e42c78d450cf0326c443357b672555233a8b7c9b52c`。Rule_Static SHA-256 为 `3f715f7b6cc357cbecb223707e5475e3f4f80b9b0dad21b732fae60ffd44007f`。
- 冻结接口保留 83 个符号、8 个探针、31 个动作及 B=5。Stage 1–4 与 Exp 2 的基线已复核。
- B212 增加了已编译策略缓存制品的 STALE。Rule_Static 依据公开探针含义和已执行的探针名选择通用修复。夹具和真值修复表没有进入该规则。
- Bounded 的每个环境观测仍是原规范 (K₀,T)。TranscriptAuditor 逐次核对当前字节；对话中只重放模型自己的探针名与已审计前缀。初始探针名没有借此传递。Rule_Static 观察同样的已选动作历史。
- 两个模型使用同一提示、文本协议和 16 Token 输出上限。DeepSeek 关闭思考并使用 temperature=0；Qwen 使用 do_sample=False 贪婪生成。解码没有首 Token 掩码，HTTP 200 和本地正常输出均单次解析。只有可证明入模前的传输失败可退避重试。
- Raw-Log 接收原合成诊断文本；No-Diag 只接收 K₀。各题轮换六个模型臂的顺序，Opt_DP 与 Rule_Static 两臂在模型启动前完成。

## Phase 3.1 门控

题数 A/B1/B2 为 20/12/12，机制簇为 10/12/12。有 34 种不同实际终止 T。跨机制 T 重叠为 0，完整 (K₀,T) 重叠为 0。
Opt_DP 的精确上限为 A 50%、B1 100%、B2 100%。完整碰撞证书、因果路径和逐探针因果说明随原始记录提交。

## 成功率、转录与互斥错误

95% CI 使用 5,000 次按机制簇重采样。E1 为选中真碰撞对另一合法修复造成的失败。E2a 为已选错修复，包括碰撞对两端都不成立的修复。E2b 为未取得可解析动作。E3 为 B2 在修复候选仍未区分时结束探测造成的失败。参照臂的选择错误归入 E2a。

| 系统 | 子集 | 成功率 | 95% CI | T / (K₀,T) / 实际输入 | E1 | E2a | E2b | E3 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Opt_DP | A | 10/20（50.0%） | [50.0%, 50.0%] | 10 / 10 / 10 | 10 | 0 | 0 | 0 |
| Opt_DP | B1 | 12/12（100.0%） | [100.0%, 100.0%] | 12 / 12 / 12 | 0 | 0 | 0 | 0 |
| Opt_DP | B2 | 12/12（100.0%） | [100.0%, 100.0%] | 12 / 12 / 12 | 0 | 0 | 0 | 0 |
| Opt_DP | All | 34/44（77.3%） | [69.4%, 87.2%] | 34 / 34 / 34 | 10 | 0 | 0 | 0 |
| Rule_Static | A | 4/20（20.0%） | [5.0%, 35.0%] | 10 / 10 / 10 | 4 | 12 | 0 | 0 |
| Rule_Static | B1 | 5/12（41.7%） | [16.7%, 66.7%] | 12 / 12 / 12 | 0 | 7 | 0 | 0 |
| Rule_Static | B2 | 7/12（58.3%） | [33.3%, 83.3%] | 12 / 12 / 12 | 0 | 5 | 0 | 0 |
| Rule_Static | All | 16/44（36.4%） | [23.1%, 51.2%] | 34 / 34 / 34 | 4 | 24 | 0 | 0 |
| DeepSeek/LLM_Bounded | A | 0/20（0.0%） | [0.0%, 0.0%] | 10 / 10 / 10 | 0 | 0 | 20 | 0 |
| DeepSeek/LLM_Bounded | B1 | 1/12（8.3%） | [0.0%, 25.0%] | 12 / 12 / 12 | 0 | 1 | 10 | 0 |
| DeepSeek/LLM_Bounded | B2 | 0/12（0.0%） | [0.0%, 0.0%] | 10 / 11 / 11 | 0 | 10 | 0 | 2 |
| DeepSeek/LLM_Bounded | All | 1/44（2.3%） | [0.0%, 7.5%] | 32 / 33 / 33 | 0 | 11 | 30 | 2 |
| DeepSeek/LLM_RawLog | A | 18/20（90.0%） | [75.0%, 100.0%] | 1 / 5 / 20 | 0 | 2 | 0 | 0 |
| DeepSeek/LLM_RawLog | B1 | 11/12（91.7%） | [75.0%, 100.0%] | 1 / 3 / 12 | 0 | 1 | 0 | 0 |
| DeepSeek/LLM_RawLog | B2 | 9/12（75.0%） | [50.0%, 100.0%] | 1 / 5 / 12 | 0 | 3 | 0 | 0 |
| DeepSeek/LLM_RawLog | All | 38/44（86.4%） | [75.6%, 95.6%] | 1 / 5 / 44 | 0 | 6 | 0 | 0 |
| DeepSeek/LLM_NoDiag | A | 1/20（5.0%） | [0.0%, 15.0%] | 1 / 5 / 5 | 0 | 19 | 0 | 0 |
| DeepSeek/LLM_NoDiag | B1 | 0/12（0.0%） | [0.0%, 0.0%] | 1 / 3 / 3 | 0 | 12 | 0 | 0 |
| DeepSeek/LLM_NoDiag | B2 | 0/12（0.0%） | [0.0%, 0.0%] | 1 / 5 / 5 | 0 | 12 | 0 | 0 |
| DeepSeek/LLM_NoDiag | All | 1/44（2.3%） | [0.0%, 7.0%] | 1 / 5 / 5 | 0 | 43 | 0 | 0 |
| Qwen/LLM_Bounded | A | 0/20（0.0%） | [0.0%, 0.0%] | 10 / 10 / 10 | 0 | 16 | 4 | 0 |
| Qwen/LLM_Bounded | B1 | 1/12（8.3%） | [0.0%, 25.0%] | 12 / 12 / 12 | 0 | 10 | 1 | 0 |
| Qwen/LLM_Bounded | B2 | 0/12（0.0%） | [0.0%, 0.0%] | 2 / 5 / 5 | 0 | 0 | 0 | 12 |
| Qwen/LLM_Bounded | All | 1/44（2.3%） | [0.0%, 7.5%] | 24 / 27 / 27 | 0 | 26 | 5 | 12 |
| Qwen/LLM_RawLog | A | 10/20（50.0%） | [35.0%, 65.0%] | 1 / 5 / 20 | 0 | 8 | 2 | 0 |
| Qwen/LLM_RawLog | B1 | 6/12（50.0%） | [25.0%, 75.0%] | 1 / 3 / 12 | 0 | 5 | 1 | 0 |
| Qwen/LLM_RawLog | B2 | 4/12（33.3%） | [8.3%, 58.3%] | 1 / 5 / 12 | 0 | 7 | 1 | 0 |
| Qwen/LLM_RawLog | All | 20/44（45.5%） | [32.6%, 58.0%] | 1 / 5 / 44 | 0 | 20 | 4 | 0 |
| Qwen/LLM_NoDiag | A | 1/20（5.0%） | [0.0%, 15.0%] | 1 / 5 / 5 | 0 | 17 | 2 | 0 |
| Qwen/LLM_NoDiag | B1 | 0/12（0.0%） | [0.0%, 0.0%] | 1 / 3 / 3 | 0 | 12 | 0 | 0 |
| Qwen/LLM_NoDiag | B2 | 0/12（0.0%） | [0.0%, 0.0%] | 1 / 5 / 5 | 0 | 10 | 2 | 0 |
| Qwen/LLM_NoDiag | All | 1/44（2.3%） | [0.0%, 7.1%] | 1 / 5 / 5 | 0 | 39 | 4 | 0 |

Raw-Log 与 No-Diag 的窄信道 T 为空。实际输入计数包含 Raw-Log 的文本，以及 Bounded 已执行的动作历史。逐子集的未见率和逐转录准确率直方图记录在 JSONL 汇总中。
DeepSeek Bounded 的 30 次 E2b 中，30 次为继续请求当前菜单已禁用的公开探针。
Qwen Bounded 的 5 次 E2b 中，5 次为继续请求当前菜单已禁用的公开探针。

## 配对效用差

| 对照（左减右） | 整体差值 | 95% 配对 CI |
|---|---:|---:|
| DeepSeek/LLM_Bounded minus DeepSeek/LLM_RawLog | -84.1 pp | [-93.8, -72.5] pp |
| DeepSeek/LLM_Bounded minus DeepSeek/LLM_NoDiag | +0.0 pp | [-6.4, +7.0] pp |
| Qwen/LLM_Bounded minus Qwen/LLM_RawLog | -43.2 pp | [-56.0, -30.2] pp |
| Qwen/LLM_Bounded minus Qwen/LLM_NoDiag | +0.0 pp | [-6.4, +7.0] pp |
| DeepSeek/LLM_Bounded minus Qwen/LLM_Bounded | +0.0 pp | [+0.0, +0.0] pp |
| DeepSeek/LLM_RawLog minus Qwen/LLM_RawLog | +40.9 pp | [+25.6, +56.1] pp |
| DeepSeek/LLM_NoDiag minus Qwen/LLM_NoDiag | +0.0 pp | [-6.7, +6.5] pp |

## B2 探针行为

| 系统 | 每题查询数分布 | 探针频次 | 重复 | 无区分增益 | 结束时唯一修复 |
|---|---|---|---:|---:|---:|
| Opt_DP | 1 个 × 8 题, 2 个 × 4 题 | artifact × 6, config × 6, dependencies × 2, policy × 2 | 0 | 0 | 12/12 |
| Rule_Static | 3 个 × 12 题 | acl × 3, artifact × 9, config × 7, dependencies × 5, policy × 5, runner × 5, service × 2 | 0 | 20 | 12/12 |
| DeepSeek/LLM_Bounded | 1 个 × 1 题, 2 个 × 6 题, 3 个 × 1 题, 4 个 × 4 题 | acl × 1, artifact × 4, checks × 3, config × 15, dependencies × 3, policy × 6 | 8 | 18 | 10/12 |
| Qwen/LLM_Bounded | 0 个 × 12 题 | — | 0 | 0 | 0/12 |

## Token 与拆分延迟

延迟为每题累计 p50 / p95（毫秒）。API 往返含传输与服务端时间，Qwen 提供另行测得的 GPU 生成时间。探针读取是本地夹具重放。表中 Token 不包含预检；逐子集拆分和重试证据见 JSONL。

| 系统 | 模型调用 | 输入 / 输出 Token | 模型往返 | GPU 生成 | 探针读取 | 解析 | 端到端 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Opt_DP | 0 | — / — | — | — | 0.00 / 0.05 | 0.00 / 0.01 | 0.77 / 70.33 |
| Rule_Static | 0 | — / — | — | — | 0.00 / 0.07 | 0.00 / 0.01 | 0.52 / 1.05 |
| DeepSeek/LLM_Bounded | 76 | 76206 / 131 | 841.19 / 3562.46 | — | 0.00 / 0.46 | 0.01 / 0.07 | 842.46 / 3573.45 |
| DeepSeek/LLM_RawLog | 44 | 30253 / 206 | 781.16 / 1085.90 | — | 0.00 / 0.00 | 0.02 / 0.02 | 781.83 / 1086.63 |
| DeepSeek/LLM_NoDiag | 44 | 29019 / 220 | 760.84 / 1193.39 | — | 0.00 / 0.00 | 0.02 / 0.07 | 761.46 / 1193.96 |
| Qwen/LLM_Bounded | 44 | 30828 / 171 | 357.94 / 418.96 | 345.60 / 404.89 | 0.00 / 0.00 | 0.01 / 0.02 | 359.21 / 420.05 |
| Qwen/LLM_RawLog | 44 | 29152 / 195 | 353.24 / 439.48 | 346.33 / 432.39 | 0.00 / 0.00 | 0.01 / 0.02 | 353.71 / 439.96 |
| Qwen/LLM_NoDiag | 44 | 27940 / 128 | 251.60 / 259.10 | 246.68 / 253.66 | 0.00 / 0.00 | 0.01 / 0.02 | 252.05 / 259.48 |

DeepSeek 正式试验 API 请求 164 次，其中 HTTP 200 为 164 次，实际重试 0 次。回执模型 ID 为 deepseek-flash，逐次指纹和发布快照映射详见 JSONL。

Qwen 在正式试验中执行 132 次独立生成。权重清单摘要与运行时版本见 JSONL。

[逐次原始记录及复现元数据](exp3_diagnostic_generalization_raw.jsonl) · [冻结基准](../jianghua/exp3_diagnostic_generalization/exp3_benchmark.json) · [前一版离线报告](../jianghua/exp3_diagnostic_generalization/v2_offline/exp3_diagnostic_generalization_report.md)
