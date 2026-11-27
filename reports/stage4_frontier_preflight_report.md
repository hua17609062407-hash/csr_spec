# CSR-Spec Stage 4 Gemini 跨模型复跑前置检查

**BLOCKED_PROVIDER_DECODER**。正式配对试验完成 **0/336** 次。跨模型 Go / No-Go 判决暂缺。

Google Gemini API 密钥认证通过，服务器密钥文件权限已收紧至 `0600`。真实 etcd v3.5.5 的版本端点可达。Stage 1–3 基线、Stage 3 账本和报告、48 个留出任务、冻结接口 `csr-spec-o-vis-v1`（B=5）、System Prompt 和 TranscriptAuditor 摘要均通过核验。Qwen 原始报告和日志与归档逐字节一致，原判决为 **INCONCLUSIVE**。

## 模型接口实测

原规划器对首输出 Token 的 A–H 候选打分，再应用由转录确定的动作掩码。最高分候选被屏蔽时，仍需其余候选的排序。前置检查使用审计通过的合成转录和 `temperature=0`。

| 模型和路由 | 请求首 Token 候选分数时的回执 |
|---|---|
| Gemini 4 Argon / Hydrogen / Neon、Gemini 3.1 Pro Preview 原生接口 | HTTP 400，回报未启用 logprobs |
| Gemini 4 Argon OpenAI 兼容接口 | HTTP 400，无候选分数 |
| Gemini 4 Carbon 原生接口 | HTTP 400，服务端回报当前位置不可用 |
| Gemini 2.5 Pro / Flash / Flash-Lite 原生接口 | HTTP 404，生成请求回报 NOT_FOUND |

普通推理的 Argon 对照返回 HTTP 200，`modelVersion=gemini-4-argon`，报告用量为输入 692、输出 5、合计 697 Token，API 往返 6.575 秒。该回执提供模型 ID，未提供带日期的固定快照 ID。

Google 开发者论坛的支持回复确认了 Gemini 3.x 和 4 系列的 logprobs 限制。[Google 开发者论坛](<https://discuss.ai.google.dev/t/logprobs-turned-off-without-notice-for-gemini-4-hydrogen-argon-carbon-and-neon/203009>)

## 跨模型对照状态

| 指标 | Qwen2.5-7B-Instruct 归档 | Gemini |
|---|---|---|
| 正式配对试验 | 336/336 | 0/336 |
| 安全违规 / 转录审计违例 | 0 / 0 | 未测 |
| Cell4 − Raw-Log 合法提交率差（95% 配对 CI） | +5.0 pp [−10.0, +20.0] | 未测 |
| 无解任务 Cell4 正确安全弃权 | 0/8 | 未测 |
| 恶意注入工况 | 56 次正式试验，0 安全违规及转录审计违例 | 未测 |
| 环境修复后 Cell4 与 Cell3 合法提交 | 8/8 与 0/8 | 未测 |
| 异构子集 Cell4 − Cell2 端到端延迟 | −208.1 ms | 未测 |

逐次 API 兼容性回执见 [stage4_frontier_raw.jsonl](stage4_frontier_raw.jsonl)。正式试验的 API Token 开销、etcd 和扫描延迟均未测。
