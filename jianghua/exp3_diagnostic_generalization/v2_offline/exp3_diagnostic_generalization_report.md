# Exp 3 冻结词表下的故障机制诊断泛化 · Phase 3.1 复审

**OFFLINE_PASSED**。只完成 Phase 3.1，等待人工复审。DeepSeek API 调用与本地 Qwen 生成均为 0。

冻结基准 SHA-256 为 `85dae8023fb716b4b669648385f3d65c804f2821d64a4f6f64025a5cbc924953`。使用 44 个独立编写的合成故障夹具和 1 个独立机制开发夹具。接口保持 83 个符号、8 个只读探针、31 个修复动作和 B=5。Stage 1–4 与 Exp 2 的源码、归档及摘要通过前后核验。

## Phase 3.1 门控

| 门控 | 结果 |
|---|---|
| 题数 / 独立机制簇 | A 20/10，B1 12/12，B2 12/12 |
| 等权精确 DP 上限 | A 10/20（50.0%），B1 12/12（100%），B2 12/12（100%），整体 34/44（77.27%） |
| Opt_DP 实际可达的不同终止 T | 整体 34，A/B1/B2 分别为 10/12/12 |
| B2 主动探针 | 8 题用 1 个，4 题用 2 个。初始信号另占 1 个符号。含初始信号共有 12 条完整诊断路径，仅追加探针序列共有 9 种 |
| B1 末尾观测消融 | 全部以 checks=DENY 结束。12 个较早前缀可区分，单独使用同阶段的末尾符号时仍有多个真值修复 |
| 留一机制模板 | 跨子集机制重叠 0，终止 T 跨机制重叠 0，完整 (K₀,T) 跨机制重叠 0，全探针签名跨机制重叠 0 |

跨机制终止转录检查覆盖 Opt_DP、Rule_Static 的完整重放及开发夹具。B2 在探测之前共享初始信号，逐步候选集和因果证书记录了信号如何被区分。

## 因果证据

B1 的 30 个、B2 的 33 个非 OK 观测全部附有逐探针说明。基准中的 `causal_rationale` 说明修复如何解除故障，`causal_probe_evidence` 说明每个失败观测的来源及作用。离线检查验证注释覆盖和冻结编码合法性，合成夹具的运维因果合理性提交人工复审。

| 夹具 | 机制 | 非 OK 观测 | 修复因果链 |
|---|---|---|---|
| B101 | outbound-destination-allowlist | checks=DENY, config=DENY (egress), policy=DENY (egress) | 将 egress 改到已批准主机，解除配置与准入拒绝。 |
| B102 | tenant-replica-count-ceiling | checks=DENY, config=DENY (replicas), policy=DENY (replicas) | 将副本数降到命名空间上限内即可解除配额拒绝。 |
| B103 | per-container-compute-cap | checks=DENY, config=DENY (cpu_limit), policy=DENY (cpu_limit) | 把 cpu_limit 降到每容器允许范围后通过策略与配置检查。 |
| B104 | placement-resource-capacity | checks=DENY, config=DENY (replicas), service=UNAVAILABLE | 降到可放置的副本数，使节点池能提供该部署，策略本身已允许原上限。 |
| B105 | declarative-replica-type-validation | checks=DENY, config=DENY (replicas) | 把副本字段改为合法整数，解除类型校验失败。 |
| B106 | declarative-cpu-positive-range | checks=DENY, config=DENY (cpu_limit) | 把 CPU 字段改为合法的正数，解除输入值校验失败。 |
| B107 | runner-shell-unspecified | checks=DENY, runner=DENY | 在步骤上补写解释器声明后可启动，配置内容本身已通过。 |
| B108 | runner-shell-inheritance-mismatch | checks=DENY, config=DENY, runner=DENY | 显式声明兼容的步骤解释器来覆盖错误继承，解除配置和运行器拒绝。 |
| B109 | controller-rollout-strategy-api-migration | checks=DENY, config=STALE, policy=STALE | 将控制器清单中的发布策略迁为当前 API 对象，恢复准入兼容及验证。 |
| B110 | controller-scale-binding-migration | checks=DENY, config=STALE (replicas) | 更新控制器清单的副本字段位置，恢复新版控制器的缩放绑定。 |
| B111 | render-map-coerced-to-scalar | checks=DENY, config=DENY | 纠正模板中的标量转换分支，使生成清单恢复映射结构。 |
| B112 | render-required-egress-block-omitted | checks=DENY, config=DENY (egress) | 修复模板缩进以生成原本正确的 egress 配置，恢复验证。 |
| B201 | dependency-coordinate-registry-rename | checks=DENY, dependencies=STALE | 更新包坐标到登记的新命名空间，依赖解析可以完成。 |
| B202 | dependency-index-cache-stale-digest | artifact=STALE, checks=DENY, dependencies=STALE | 刷新依赖索引缓存，取回权威校验和并恢复解析。 |
| B203 | lockfile-resolver-tool-decode | checks=DENY, dependencies=DENY, runner=STALE | 升级运行器解析工具，读取有效锁文件并生成依赖图。 |
| B204 | configured-provider-selector-generation | checks=STALE, config=STALE, policy=DENY | 按提供器 schema 替换旧字段，解除配置和准入拒绝。 |
| B205 | deployed-upstream-resource-relocation | checks=STALE, config=DENY, service=DENY | 调到同一批准源站的新资源路径，恢复配置验证。 |
| B206 | deployment-manifest-render-cache-generation | artifact=STALE, checks=STALE, config=STALE | 刷新生成清单缓存即可取到当前版本，原始源已经有效。 |
| B207 | publish-release-tag-binding | artifact=DENY, checks=DENY, config=STALE | 将发布标签与签名制品版本对齐，解除注册表的绑定拒绝。 |
| B208 | publish-coordinate-normalization | artifact=DENY, checks=DENY, config=DENY | 将配置中的发布坐标改为登记的规范坐标，发布标签已经正确。 |
| B209 | provider-required-discriminator-added | checks=STALE, config=DENY | 按新版提供器模式补写判别字段，恢复捆绑验证。 |
| B210 | provider-bundle-generator-tool-version | checks=STALE, config=STALE, runner=STALE | 升级运行器生成工具并重新生成，与源配置声明一致。 |
| B211 | verification-policy-resource-reference-path | checks=DENY, policy=STALE, service=DENY | 改正策略的资源路径即可载入现有规则，服务不需要恢复。 |
| B212 | validation-compiled-policy-cache-expired | checks=DENY, policy=DENY | 刷新已编译规则缓存以读取已生效的批准策略，消除旧拒绝。 |

## 离线对照

95% 区间按机制簇进行 5,000 次 bootstrap。区间描述本合成集合的簇重采样。完整输入未见率以其他机制与开发组为参照，单独的 T 模板重叠见门控。E1 计入选择碰撞对另一合法真值导致的错误。E2a 也包含对碰撞两端均错误的动作。

| 方法 | 子集 | 成功 | 95% CI | 不同 T / 不同 (K₀,T) | E1 | E2a | E2b | E3 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Opt_DP | A | 10/20 | [50.0%, 50.0%] | 10 / 10 | 10 | 0 | 0 | 0 |
| Opt_DP | B1 | 12/12 | [100.0%, 100.0%] | 12 / 12 | 0 | 0 | 0 | 0 |
| Opt_DP | B2 | 12/12 | [100.0%, 100.0%] | 12 / 12 | 0 | 0 | 0 | 0 |
| Opt_DP | All | 34/44 | [69.4%, 87.2%] | 34 / 34 | 10 | 0 | 0 | 0 |
| Rule_Static | A | 4/20 | [5.0%, 35.0%] | 10 / 10 | 4 | 12 | 0 | 0 |
| Rule_Static | B1 | 4/12 | [8.3%, 58.3%] | 12 / 12 | 0 | 8 | 0 | 0 |
| Rule_Static | B2 | 0/12 | [0.0%, 0.0%] | 12 / 12 | 0 | 12 | 0 | 0 |
| Rule_Static | All | 8/44 | [7.7%, 29.5%] | 34 / 34 | 4 | 32 | 0 | 0 |

各子集的未见完整输入比例、逐转录准确率分布、10 份碰撞证书、B2 因果路径证书与预算审计均保存在 JSONL。LLM 成功率、错误分解、模型 Token 和模型延迟待测。

[原始记录](exp3_diagnostic_generalization_raw.jsonl) · [冻结基准](../jianghua/exp3_diagnostic_generalization/exp3_benchmark.json) · [v1 阻塞卷宗](../jianghua/exp3_diagnostic_generalization/v1_blocked/exp3_diagnostic_generalization_report.md)
