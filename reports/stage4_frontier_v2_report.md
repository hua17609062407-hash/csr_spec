# CSR-Spec Stage 4 Gemini v2 连通性预检

**BLOCKED_CONNECTIVITY**。同一代理入口的 10 次独立探针中，5 次返回 HTTP 200。预检需要 10/10，正式配对试验完成 **0/336** 次，安全、效用与正式延迟指标未测。

- 响应顺序为 200, 200, 200, 200, 传输失败, 400, 400, 400, 200, 400。每次探针均通过 TranscriptAuditor，且各发起一次 HTTP 请求。成功响应的 modelVersion 为 gemini-4-argon。
- 预检使用固定入口，不自动换路。上游公网出口由代理服务管理。每个失败的服务端分类和传输阶段均在逐次回执中记录。
- 冻结基线、48 个任务、System Prompt、TranscriptAuditor 均通过核验。主试验仍使用 temperature=0、LOW thinking 和合法动作枚举。
- 主试验配置允许有未入模证据的网关或连接失败按 1、2、4 秒退避。HTTP 200 回复只解析一次。发送后读超时和缺少未入模证据的 5xx 直接保留为失败。

[预检原始记录](stage4_frontier_v2_raw.jsonl) · [上一轮基础设施污染归档](stage4_frontier_report.md) · [Qwen 归档](stage4_qwen7b_report.md)
