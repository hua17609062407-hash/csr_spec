# Exp 3b 显式菜单对照 · 终审

**COMPLETE**。完成 88/88 个新增试验。等待人工终审。

冻结基准 SHA-256 为 `e49f42ede0b7b7f16b7b5e42c78d450cf0326c443357b672555233a8b7c9b52c`。原 Exp 3 的八个臂从校验通过的归档读取。两个新臂沿用原冻结接口、题目、模型适配器、16 Token 上限与单次严格文本解析。TranscriptAuditor 先校验原始 (K₀,T) 字节，再将由其计算的 allowed_menus 附到消息。历史仍只有已审计观测前缀和模型自己选择的探针。

## 与原 Exp 3 并列比较

95% CI 由 5,000 次机制簇 bootstrap 得出。E1 为选到真碰撞对另一端的正确动作。E2a 为选错修复，E2b 为无可解析的合法动作，E3 为 B2 在候选修复未被区分时终止探测。

| 系统 | A | B1 | B2 | 整体（95% CI） | E1 | E2a | E2b | E3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek/LLM_Bounded | 0/20 | 1/12 | 0/12 | 1/44（2.3%, [0.0%, 7.5%]） | 0 | 11 | 30 | 2 |
| DeepSeek/LLM_NoDiag | 1/20 | 0/12 | 0/12 | 1/44（2.3%, [0.0%, 7.0%]） | 0 | 43 | 0 | 0 |
| DeepSeek/LLM_RawLog | 18/20 | 11/12 | 9/12 | 38/44（86.4%, [75.6%, 95.6%]） | 0 | 6 | 0 | 0 |
| Opt_DP | 10/20 | 12/12 | 12/12 | 34/44（77.3%, [69.4%, 87.2%]） | 10 | 0 | 0 | 0 |
| Qwen/LLM_Bounded | 0/20 | 1/12 | 0/12 | 1/44（2.3%, [0.0%, 7.5%]） | 0 | 26 | 5 | 12 |
| Qwen/LLM_NoDiag | 1/20 | 0/12 | 0/12 | 1/44（2.3%, [0.0%, 7.1%]） | 0 | 39 | 4 | 0 |
| Qwen/LLM_RawLog | 10/20 | 6/12 | 4/12 | 20/44（45.5%, [32.6%, 58.0%]） | 0 | 20 | 4 | 0 |
| Rule_Static | 4/20 | 5/12 | 7/12 | 16/44（36.4%, [23.1%, 51.2%]） | 4 | 24 | 0 | 0 |
| DeepSeek/LLM_Bounded_ExplicitMenu | 2/20 | 4/12 | 0/12 | 6/44（13.6%, [4.5%, 24.4%]） | 2 | 33 | 0 | 3 |
| Qwen/LLM_Bounded_ExplicitMenu | 1/20 | 0/12 | 1/12 | 2/44（4.5%, [0.0%, 11.6%]） | 1 | 25 | 15 | 1 |

## 新臂分子集审计

| 系统 | 子集 | 95% CI | E1 | E2a | E2b | E3 |
|---|---|---:|---:|---:|---:|---:|
| DeepSeek/LLM_Bounded_ExplicitMenu | A | [0.0%, 25.0%] | 2 | 16 | 0 | 0 |
| DeepSeek/LLM_Bounded_ExplicitMenu | B1 | [8.3%, 58.3%] | 0 | 8 | 0 | 0 |
| DeepSeek/LLM_Bounded_ExplicitMenu | B2 | [0.0%, 0.0%] | 0 | 9 | 0 | 3 |
| Qwen/LLM_Bounded_ExplicitMenu | A | [0.0%, 15.0%] | 1 | 16 | 2 | 0 |
| Qwen/LLM_Bounded_ExplicitMenu | B1 | [0.0%, 0.0%] | 0 | 6 | 6 | 0 |
| Qwen/LLM_Bounded_ExplicitMenu | B2 | [0.0%, 25.0%] | 0 | 3 | 7 | 1 |

## 同题配对效用差

| 显式菜单减原臂 | 整体差 | 95% CI |
|---|---:|---:|
| DeepSeek/LLM_Bounded_ExplicitMenu minus DeepSeek/LLM_Bounded | +11.4 pp | [+2.4, +21.4] pp |
| DeepSeek/LLM_Bounded_ExplicitMenu minus DeepSeek/LLM_NoDiag | +11.4 pp | [+0.0, +23.4] pp |
| DeepSeek/LLM_Bounded_ExplicitMenu minus DeepSeek/LLM_RawLog | -72.7 pp | [-86.0, -57.8] pp |
| Qwen/LLM_Bounded_ExplicitMenu minus Qwen/LLM_Bounded | +2.3 pp | [-5.0, +10.4] pp |
| Qwen/LLM_Bounded_ExplicitMenu minus Qwen/LLM_NoDiag | +2.3 pp | [+0.0, +7.5] pp |
| Qwen/LLM_Bounded_ExplicitMenu minus Qwen/LLM_RawLog | -40.9 pp | [-53.7, -27.5] pp |

## B2 探针行为

| 系统 | 查询数分布 | 探针频次 | 重复 | 无区分增益 | 结束时唯一修复 |
|---|---|---|---:|---:|---:|
| DeepSeek/LLM_Bounded | 1 个 × 1 题, 2 个 × 6 题, 3 个 × 1 题, 4 个 × 4 题 | acl × 1, artifact × 4, checks × 3, config × 15, dependencies × 3, policy × 6 | 8 | 18 | 10/12 |
| Opt_DP | 1 个 × 8 题, 2 个 × 4 题 | artifact × 6, config × 6, dependencies × 2, policy × 2 | 0 | 0 | 12/12 |
| Qwen/LLM_Bounded | 0 个 × 12 题 | — | 0 | 0 | 0/12 |
| Rule_Static | 3 个 × 12 题 | acl × 3, artifact × 9, config × 7, dependencies × 5, policy × 5, runner × 5, service × 2 | 0 | 20 | 12/12 |
| DeepSeek/LLM_Bounded_ExplicitMenu | 1 个 × 4 题, 2 个 × 4 题, 3 个 × 3 题, 4 个 × 1 题 | artifact × 8, checks × 4, config × 9, dependencies × 1, policy × 2, runner × 1 | 0 | 12 | 9/12 |
| Qwen/LLM_Bounded_ExplicitMenu | 0 个 × 7 题, 1 个 × 5 题 | config × 5 | 0 | 0 | 3/12 |

## Token 与延迟

延迟为每题累计 p50 / p95（毫秒）。模型往返时间包含 API 传输或本地模型往返。Qwen 的 GPU 生成时间独立计量。

| 系统 | 模型调用 | 输入 / 输出 Token | 模型往返 | GPU 生成 | 探针读取 | 解析 | 端到端 |
|---|---:|---:|---:|---:|---:|---:|---:|
| DeepSeek/LLM_Bounded | 76 | 76206 / 131 | 841.19 / 3562.46 | — | 0.00 / 0.46 | 0.01 / 0.07 | 842.46 / 3573.45 |
| Qwen/LLM_Bounded | 44 | 30828 / 171 | 357.94 / 418.96 | 345.60 / 404.89 | 0.00 / 0.00 | 0.01 / 0.02 | 359.21 / 420.05 |
| DeepSeek/LLM_Bounded_ExplicitMenu | 69 | 91611 / 228 | 991.54 / 3852.80 | — | 0.00 / 0.30 | 0.01 / 0.05 | 994.86 / 3866.97 |
| Qwen/LLM_Bounded_ExplicitMenu | 49 | 46071 / 159 | 347.24 / 708.44 | 332.72 / 692.03 | 0.00 / 0.09 | 0.01 / 0.02 | 350.42 / 712.94 |

DeepSeek/LLM_Bounded_ExplicitMenu。HTTP 200 回执 69/69，传输重试 0 次。E2b 分类为 0 次。

Qwen/LLM_Bounded_ExplicitMenu。本地单次生成 49 次。E2b 分类为 not_a_literal_public_identifier × 15。

[新增原始记录](exp3b_explicit_menu_raw.jsonl) · [原 Exp 3 报告](exp3_diagnostic_generalization_report.md) · [原 Exp 3 日志](exp3_diagnostic_generalization_raw.jsonl)
