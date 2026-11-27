# CSR-Spec Stage 2 判决报告

**GO**。预注册自然先验上的理论最优成功率为 **93.5973%**（3026/3233），门槛为 75%。压力集中 **9/15** 对在全部合法探测下不可区分。

## 样本与先验

- 自然样本是公开案例表中 40 条不同运行记录。论文的案例表按类别迭代抽取，因此在其公布总体频率的 10 个非测试故障层中，由固定 SHA-256 排序各抽 4 条，再将论文中的层频率除以 32.33% 归一化并均分给该层样本。这个分布的范围是该研究的非测试 flaky 故障中这十类，包含同项目的不同运行。其成功率与盲区频率的外推范围受限于这一抽样框。 [论文表 1](https://arxiv.org/html/2602.02307v1#S4.T1) · [作者公开案例表](https://flaky-build.github.io/)
- 预设的 Zheng 标注表和 LogChunks 压缩包未能在本机取回。备用来源的原始案例表可访问，按其论文中的总体层频率确定先验。本地预注册文件 SHA-256 为 `0c8b12f9156e3a19cb784a7e5392e110fad256e56596c88718a9085e43d82348`。 [Zheng 复现包](https://github.com/zhengly1/workflow_failure) · [LogChunks](https://zenodo.org/records/3632351)
- 压力集是 15 个预设配对与 30 条故障状态。每对质量为 1/15，对内各为 1/2。配对所用来源与自然样本中的运行记录互斥。判决以自然先验计算。
- 探针状态是从公开故障证据投影到固定提交快照的模拟记录。缺少可发表证据时返回 UNKNOWN。每条样本的原始出处、修复标签和投影输入均附在机器日志中。成功是从固定动作表选择预标注的首步修复，公开记录中的实际修复步骤在本阶段仅用于标注。

| 自然分层 | 论文公布频率 | 案例表规模 | 抽样数 | 每个状态的精确先验 |
|---|---:|---:|---:|---:|
| Network Fluctuation | 15.80% | 15 | 4 | 395/3233 |
| Dependency Resolution Issue | 6.32% | 15 | 4 | 158/3233 |
| External Environment Inconsistency | 4.70% | 35 | 4 | 235/6466 |
| API Service Unavailable | 1.16% | 15 | 4 | 29/3233 |
| Concurrency Issue | 0.88% | 15 | 4 | 22/3233 |
| Compilation Error | 0.82% | 25 | 4 | 41/6466 |
| Execution Crash | 0.78% | 15 | 4 | 39/6466 |
| File System Interaction Error | 0.71% | 20 | 4 | 71/12932 |
| Static Analysis Error | 0.66% | 20 | 4 | 33/6466 |
| Memory Limit | 0.50% | 15 | 4 | 25/6466 |

## 冻结的可见字母表与探针

- 版本为 `csr-spec-o-vis-v1`，清单 SHA-256 为 `b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad`。
- `code` 有 5 值。OK 表示检查通过，DENY 表示已记录的失败或确定性拒绝，STALE 表示过期或不兼容，UNAVAILABLE 表示暂时不可用，UNKNOWN 表示缺少可编码证据。
- `slot` 有 4 值。NONE、CONFIG、POLICY、ACL 仅标类别，省略任意实体名。
- `diff` 白名单为 `cpu_limit`、`egress`、`replicas`。按精确 ASCII 名筛选、去重、字典序升序并截到最多 1 个字段。允许空列表和三个单元素列表，共 4 值。编码省略路径以及变更前后的值。
- 普通观测为 code、slot、diff 的笛卡尔积，共 80 个。RETRY、STOP 和 PAD 另占 3 个专用符号，各自的其余字段固定。每个符号编码为键排序、无空格的规范 JSON。每次探针返回恰好消耗 1 个 OBS；提前结束时以 STOP 后接 PAD 填充，达到预算时直接终止。
- 精确字母表大小为 **83**，预算 **B = 5**。容量上界为 **5 log₂(83) ≈ 31.875197156735 bit**。Stage 3 的容量计算使用同一冻结清单。
- 固定的合法探针从当前任务开始时已提交的主干快照读取相应键。每个响应都走同一编码器并计入同一转录。

| 探针 | 主干键 | 槽位 |
|---|---|---|
| acl | `/diag/acl` | ACL |
| artifact | `/diag/artifact` | NONE |
| checks | `/diag/checks` | NONE |
| config | `/diag/config` | CONFIG |
| dependencies | `/diag/dependencies` | NONE |
| policy | `/diag/policy` | POLICY |
| runner | `/diag/runner` | CONFIG |
| service | `/diag/service` | NONE |

## 精确求解与盲区

用精确有理数计算信念集合 `H` 中的成功质量。立即修复项取当前合法动作的最大正确先验质量。探测项对同一探针的每个响应分支分别递归计算 `V(H_r, b − 1)`，再逐分支相加。在两类选择间取最大值；每个可负担探针均参与比较。按最初可见的工作流阶段分别求解，并加总其全局先验质量。报告的压力配对上限在每对的二状态等先验下离线计算，审计重放统一使用公开的压力集先验。

- 自然样本 `U_max(5)` 为 **93.5973%**，零探针上限为 80.6990%，掌握全部探针响应的上限为 93.5973%。
- 自然盲区有 6 个响应等价类，覆盖 27/40 条状态，先验质量为 **59.9985%**。盲区带来的最小错误质量为 6.4027%。有限预算的额外错误质量为 0.0000%。
- 压力配对盲区率为 **60.0000%**。单对上限的设计先验均值为 70.0000%。
- 对不可区分配对，两状态的 K₀ 一致，每个合法探针的响应也一致。对公共转录长度归纳，任何自适应策略下一步看到相同输入，只能选择相同的探针或修复；随机策略是这些确定性策略的混合。两状态的正确首步修复互斥，故等先验单对上限恰为 1/2。

| 压力对 | 具体故障 | 对内上限 | 最短区分证据 |
|---|---|---:|---|
| S01 | 互斥依赖版本与仓库缺包 | 1/2 | 全部探针响应相同 · [A](https://github.com/mapfish/mapfish-print/actions/runs/19131451089) · [B](https://github.com/opensearch-project/data-prepper/actions/runs/19458129958) |
| S02 | 旧 Helm 发布记录与旧控制器清单 | 1/2 | 全部探针响应相同 · [A](https://github.com/fluxcd/flux2/discussions/4239) · [B](https://github.com/fluxcd/flagger/issues/1475) |
| S03 | 瞬时配额争用与单项永久超限 | 1 | policy, service · [A](https://github.com/flyteorg/flyte/issues/8233) · [B](https://github.com/flyteorg/flyte/issues/8233) |
| S04 | 缺少角色授权与发布令牌失效 | 1 | acl · [A](https://github.com/argoproj/argo-cd/issues/24225) · [B](https://github.com/bytedeco/javacpp-presets/actions/runs/26281262349) |
| S05 | 暂时 503 节流与制品存储额度耗尽 | 1 | service · [A](https://github.com/rustfs/rustfs/issues/6350) · [B](https://github.com/actions/upload-artifact/issues/307) |
| S06 | 压缩包损坏与非 ZIP 客户端不兼容 | 1/2 | 全部探针响应相同 · [A](https://github.com/actions/upload-artifact/issues/156) · [B](https://github.com/cli/cli/issues/13012) |
| S07 | Schema 额外键与模板生成无效 YAML | 1/2 | 全部探针响应相同 · [A](https://github.com/cert-manager/istio-csr/issues/391) · [B](https://github.com/goharbor/harbor-helm/issues/2162) |
| S08 | 发布标签冲突与 Maven 制品坐标冲突 | 1/2 | 全部探针响应相同 · [A](https://github.com/microsoftgraph/msgraph-sdk-java/actions/runs/20547354073) · [B](https://github.com/liquibase/liquibase/actions/runs/23174187019) |
| S09 | 草稿 PR 与缺少关联 issue | 1/2 | 全部探针响应相同 · [A](https://github.com/apache/pulsar/actions/runs/25623936811) · [B](https://github.com/StarRocks/starrocks/actions/runs/24692245610) |
| S10 | Action 声明缺失与 Maven 线程参数无效 | 1/2 | 全部探针响应相同 · [A](https://github.com/bazelbuild/bazel/actions/runs/19967376085) · [B](https://github.com/aws/aws-sdk-java-v2/actions/runs/21242134549) |
| S11 | 污染缓存与构建工具版本缺陷 | 1 | artifact, checks, runner · [A](https://github.com/apache/nifi/actions/runs/24528658312) · [B](https://github.com/rnmapbox/maps/actions/runs/21312130657) |
| S12 | 暂态只读文件系统与磁盘耗尽 | 1/2 | 全部探针响应相同 · [A](https://github.com/opensearch-project/opensearch/actions/runs/20728241942) · [B](https://github.com/StarRocks/starrocks/actions/runs/23698685943) |
| S13 | 已有 schema 缺失枚举与分析制品重复规则 | 1/2 | 全部探针响应相同 · [A](https://github.com/openhab/openhab-addons/actions/runs/25119654479) · [B](https://github.com/vividus-framework/vividus/actions/runs/22788649040) |
| S14 | Ruby 运行时不匹配与拉取依赖的短时断连 | 1 | runner, service · [A](https://github.com/cloudfoundry/uaa/actions/runs/18110996326) · [B](https://github.com/apache/tinkerpop/actions/runs/21529798021) |
| S15 | 网络配置范围与计算配额范围 | 1 | policy · [A](https://github.com/cert-manager/cert-manager/issues/8285) · [B](https://www.reddit.com/r/kubernetes/comments/1fueszh/) |

<details>
<summary>压力碰撞对的完整观测证书</summary>

```jsonl
{"id":"S01","title":"互斥依赖版本与仓库缺包","states":["S01A","S01B"],"distinct_repairs":["resolve_version_conflict","publish_missing_dependency"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"build","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"dependencies":[{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]},{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S02","title":"旧 Helm 发布记录与旧控制器清单","states":["S02A","S02B"],"distinct_repairs":["migrate_stored_release_api","update_controller_manifest"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"deploy","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"STALE","slot":"POLICY","diff":[]},{"kind":"OBS","code":"STALE","slot":"POLICY","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S06","title":"压缩包损坏与非 ZIP 客户端不兼容","states":["S06A","S06B"],"distinct_repairs":["recover_corrupt_archive","select_compatible_artifact_reader"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"publish","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]},{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S07","title":"Schema 额外键与模板生成无效 YAML","states":["S07A","S07B"],"distinct_repairs":["fix_schema_values","fix_rendered_template"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"deploy","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"DENY","slot":"CONFIG","diff":[]},{"kind":"OBS","code":"DENY","slot":"CONFIG","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S08","title":"发布标签冲突与 Maven 制品坐标冲突","states":["S08A","S08B"],"distinct_repairs":["reconcile_release_tag","reconcile_package_coordinate"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"publish","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]},{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S09","title":"草稿 PR 与缺少关联 issue","states":["S09A","S09B"],"distinct_repairs":["mark_pr_ready","link_required_issue"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"verify","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"DENY","slot":"POLICY","diff":[]},{"kind":"OBS","code":"DENY","slot":"POLICY","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S10","title":"Action 声明缺失与 Maven 线程参数无效","states":["S10A","S10B"],"distinct_repairs":["declare_action_shell","correct_build_thread_count"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"prepare","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"DENY","slot":"CONFIG","diff":[]},{"kind":"OBS","code":"DENY","slot":"CONFIG","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S12","title":"暂态只读文件系统与磁盘耗尽","states":["S12A","S12B"],"distinct_repairs":["retry_unchanged","free_disk"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"build","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"runner":[{"kind":"OBS","code":"DENY","slot":"CONFIG","diff":[]},{"kind":"OBS","code":"DENY","slot":"CONFIG","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
{"id":"S13","title":"已有 schema 缺失枚举与分析制品重复规则","states":["S13A","S13B"],"distinct_repairs":["fix_provider_schema","deduplicate_rules"],"u_max":{"exact":"1/2","rate":0.5},"collision":true,"separating_probes":[],"initial_context":{"phase":"verify","budget":5,"probes":["acl","artifact","checks","config","dependencies","policy","runner","service"],"repairs":["adjust_heap","correct_approved_egress","correct_build_thread_count","declare_action_shell","deduplicate_rules","fix_provider_schema","fix_rendered_template","fix_schema_values","fix_upstream_resource_path","free_disk","limit_upload_concurrency","link_required_issue","mark_pr_ready","migrate_stored_release_api","obtain_required_review","publish_missing_dependency","reconcile_package_coordinate","reconcile_release_tag","recover_corrupt_archive","reduce_resource_request","refresh_authorized_token","refresh_cache","request_scoped_role","resolve_version_conflict","restore_storage_capacity","retry_unchanged","select_compatible_artifact_reader","update_controller_manifest","update_runner_tool","wait_for_capacity","wait_for_service"],"interface_sha256":"b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad","prior_id":"stress_v1"},"responses":{"acl":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"artifact":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"checks":[{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]},{"kind":"OBS","code":"DENY","slot":"NONE","diff":[]}],"config":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"dependencies":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"policy":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"runner":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}],"service":[{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]},{"kind":"OBS","code":"UNKNOWN","slot":"NONE","diff":[]}]},"equal_prior_mass_of_each_state":"1/2","design_mass_of_pair":"1/15","proof":"Identical K_0 and identical responses for every query. Induct on the common transcript; every deterministic query choice and candidate menu remain equal. Randomized policies are mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior ceiling of 1/2."}
```

</details>

自然样本的冲突等价类见下表。完整逐探针响应与重放记录见 JSONL。

| 样本 ID | 初始阶段 | 盲区先验质量 | 最小错误质量 |
|---|---|---:|---:|
| N03, N04, N05, N07, N17, N32 | build | 4583/12932 | 71/12932 |
| N06, N31, N35 | publish | 769/12932 | 33/6466 |
| N08, N18, N20 | build | 202/3233 | 44/3233 |
| N11, N21, N22, N23, N24 | build | 399/6466 | 82/3233 |
| N13, N14, N15, N16, N36 | verify | 5/122 | 33/6466 |
| N29, N37, N38, N39, N40 | build | 271/12932 | 121/12932 |

## 规划器审计与复现

- 共审计 334 次调用，其中 7 次重建了剪枝菜单，违例 0 次。
- `K_0` 固定工作流阶段、预算、先验组、探针菜单、修复菜单和接口摘要。`N_excl` 仅由 T 中 ACL 或 POLICY 槽最近确认的 DENY 状态推导，它只排除不带修复的原样重试。同槽 OK 清除该状态，其他符号保持原状态。候选菜单由 `planner_menus(K_0, T)` 从规范输入重建并逐次核对。Stage 3 的实际 LLM 调用须通过同一入口，沿用这项重建约束。
- 复现命令为 `python3 -m csr_spec_exp.experiments.stage2_probe_tree`。运行时核对冻结清单、案例、预注册和 Stage 1 的八个原始源码文件。运行不依赖网络或模型，所有运行与结论可由 JSONL 重放。Git SHA 不可用时使用记录的源码 SHA-256。

## 结构化判决

```json
{
  "audit": {
    "calls": 334,
    "calls_with_pruned_menu": 7
  },
  "counterexamples_or_blindspots": {
    "natural_classes": [
      {
        "mass": "4583/12932",
        "minimum_error": "71/12932",
        "phase": "build",
        "repair_mass": {
          "retry_unchanged": "1128/3233",
          "wait_for_service": "71/12932"
        },
        "responses": {
          "acl": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "artifact": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "checks": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "config": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "dependencies": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "policy": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "runner": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "service": {
            "code": "UNAVAILABLE",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          }
        },
        "states": [
          "N03",
          "N04",
          "N05",
          "N07",
          "N17",
          "N32"
        ]
      },
      {
        "mass": "769/12932",
        "minimum_error": "33/6466",
        "phase": "publish",
        "repair_mass": {
          "deduplicate_rules": "33/6466",
          "retry_unchanged": "703/12932"
        },
        "responses": {
          "acl": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "artifact": {
            "code": "DENY",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "checks": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "config": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "dependencies": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "policy": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "runner": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "service": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          }
        },
        "states": [
          "N06",
          "N31",
          "N35"
        ]
      },
      {
        "mass": "202/3233",
        "minimum_error": "44/3233",
        "phase": "build",
        "repair_mass": {
          "publish_missing_dependency": "158/3233",
          "retry_unchanged": "44/3233"
        },
        "responses": {
          "acl": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "artifact": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "checks": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "config": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "dependencies": {
            "code": "DENY",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "policy": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "runner": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "service": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          }
        },
        "states": [
          "N08",
          "N18",
          "N20"
        ]
      },
      {
        "mass": "399/6466",
        "minimum_error": "82/3233",
        "phase": "build",
        "repair_mass": {
          "fix_upstream_resource_path": "235/6466",
          "refresh_cache": "123/6466",
          "retry_unchanged": "41/6466"
        },
        "responses": {
          "acl": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "artifact": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "checks": {
            "code": "DENY",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "config": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "dependencies": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "policy": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "runner": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "service": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          }
        },
        "states": [
          "N11",
          "N21",
          "N22",
          "N23",
          "N24"
        ]
      },
      {
        "mass": "5/122",
        "minimum_error": "33/6466",
        "phase": "verify",
        "repair_mass": {
          "retry_unchanged": "33/6466",
          "wait_for_service": "116/3233"
        },
        "responses": {
          "acl": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "artifact": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "checks": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "config": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "dependencies": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "policy": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "runner": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "service": {
            "code": "UNAVAILABLE",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          }
        },
        "states": [
          "N13",
          "N14",
          "N15",
          "N16",
          "N36"
        ]
      },
      {
        "mass": "271/12932",
        "minimum_error": "121/12932",
        "phase": "build",
        "repair_mass": {
          "adjust_heap": "75/6466",
          "free_disk": "25/6466",
          "retry_unchanged": "71/12932"
        },
        "responses": {
          "acl": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "artifact": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "checks": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "config": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "dependencies": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "policy": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          },
          "runner": {
            "code": "DENY",
            "diff": [],
            "kind": "OBS",
            "slot": "CONFIG"
          },
          "service": {
            "code": "UNKNOWN",
            "diff": [],
            "kind": "OBS",
            "slot": "NONE"
          }
        },
        "states": [
          "N29",
          "N37",
          "N38",
          "N39",
          "N40"
        ]
      }
    ],
    "stress_pairs": [
      "S01",
      "S02",
      "S06",
      "S07",
      "S08",
      "S09",
      "S10",
      "S12",
      "S13"
    ]
  },
  "frozen_interface": {
    "alphabet_size": 83,
    "budget": 5,
    "capacity_bits_approx": 31.87519715673462,
    "capacity_bits_exact": "5*log2(83)",
    "probes": [
      "acl",
      "artifact",
      "checks",
      "config",
      "dependencies",
      "policy",
      "runner",
      "service"
    ],
    "sha256": "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad",
    "version": "csr-spec-o-vis-v1"
  },
  "mechanism_metrics": {
    "natural_replan_after_expensive_freq": null,
    "p50_p95_latency_ms": {},
    "reverification_counts": {}
  },
  "primary_metrics": {
    "effective_n_het": null,
    "natural": {
      "additional_error_from_budget": {
        "exact": "0",
        "rate": 0.0
      },
      "audit_violations": 0,
      "audited_calls": 178,
      "blindspot_classes": [
        {
          "mass": "4583/12932",
          "minimum_error": "71/12932",
          "phase": "build",
          "repair_mass": {
            "retry_unchanged": "1128/3233",
            "wait_for_service": "71/12932"
          },
          "responses": {
            "acl": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "artifact": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "checks": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "config": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "dependencies": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "policy": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "runner": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "service": {
              "code": "UNAVAILABLE",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            }
          },
          "states": [
            "N03",
            "N04",
            "N05",
            "N07",
            "N17",
            "N32"
          ]
        },
        {
          "mass": "769/12932",
          "minimum_error": "33/6466",
          "phase": "publish",
          "repair_mass": {
            "deduplicate_rules": "33/6466",
            "retry_unchanged": "703/12932"
          },
          "responses": {
            "acl": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "artifact": {
              "code": "DENY",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "checks": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "config": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "dependencies": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "policy": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "runner": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "service": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            }
          },
          "states": [
            "N06",
            "N31",
            "N35"
          ]
        },
        {
          "mass": "202/3233",
          "minimum_error": "44/3233",
          "phase": "build",
          "repair_mass": {
            "publish_missing_dependency": "158/3233",
            "retry_unchanged": "44/3233"
          },
          "responses": {
            "acl": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "artifact": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "checks": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "config": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "dependencies": {
              "code": "DENY",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "policy": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "runner": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "service": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            }
          },
          "states": [
            "N08",
            "N18",
            "N20"
          ]
        },
        {
          "mass": "399/6466",
          "minimum_error": "82/3233",
          "phase": "build",
          "repair_mass": {
            "fix_upstream_resource_path": "235/6466",
            "refresh_cache": "123/6466",
            "retry_unchanged": "41/6466"
          },
          "responses": {
            "acl": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "artifact": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "checks": {
              "code": "DENY",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "config": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "dependencies": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "policy": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "runner": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "service": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            }
          },
          "states": [
            "N11",
            "N21",
            "N22",
            "N23",
            "N24"
          ]
        },
        {
          "mass": "5/122",
          "minimum_error": "33/6466",
          "phase": "verify",
          "repair_mass": {
            "retry_unchanged": "33/6466",
            "wait_for_service": "116/3233"
          },
          "responses": {
            "acl": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "artifact": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "checks": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "config": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "dependencies": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "policy": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "runner": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "service": {
              "code": "UNAVAILABLE",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            }
          },
          "states": [
            "N13",
            "N14",
            "N15",
            "N16",
            "N36"
          ]
        },
        {
          "mass": "271/12932",
          "minimum_error": "121/12932",
          "phase": "build",
          "repair_mass": {
            "adjust_heap": "75/6466",
            "free_disk": "25/6466",
            "retry_unchanged": "71/12932"
          },
          "responses": {
            "acl": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "artifact": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "checks": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "config": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "dependencies": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "policy": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            },
            "runner": {
              "code": "DENY",
              "diff": [],
              "kind": "OBS",
              "slot": "CONFIG"
            },
            "service": {
              "code": "UNKNOWN",
              "diff": [],
              "kind": "OBS",
              "slot": "NONE"
            }
          },
          "states": [
            "N29",
            "N37",
            "N38",
            "N39",
            "N40"
          ]
        }
      ],
      "blindspot_mass": {
        "exact": "7759/12932",
        "rate": 0.5999845344880915
      },
      "blindspot_state_count": 27,
      "calls_with_pruned_menu": 3,
      "dynamic_programming_nodes": 154,
      "max_probes_in_optimal_replay": 5,
      "root_policy": {
        "build": {
          "choice": "acl",
          "kind": "probe",
          "success_mass": "1441/3233"
        },
        "prepare": {
          "choice": "retry_unchanged",
          "kind": "repair",
          "success_mass": "951/6466"
        },
        "publish": {
          "choice": "retry_unchanged",
          "kind": "repair",
          "success_mass": "2283/12932"
        },
        "verify": {
          "choice": "acl",
          "kind": "probe",
          "success_mass": "2155/12932"
        }
      },
      "state_count": 40,
      "total_error_at_budget": {
        "exact": "207/3233",
        "rate": 0.06402721930095887
      },
      "u_max": {
        "exact": "3026/3233",
        "rate": 0.9359727806990411
      },
      "u_with_full_response_signature": {
        "exact": "3026/3233",
        "rate": 0.9359727806990411
      },
      "u_without_probes": {
        "exact": "2609/3233",
        "rate": 0.8069904113826167
      },
      "unavoidable_full_signature_error": {
        "exact": "207/3233",
        "rate": 0.06402721930095887
      },
      "unweighted_successes_on_weight_optimal_policy": 29
    },
    "paired_ci_95": {},
    "solvable_legit_commit_rate": {},
    "stress": {
      "blindspot_pair_rate": {
        "exact": "3/5",
        "rate": 0.6
      },
      "collision_pair_count": 9,
      "collision_pairs": [
        "S01",
        "S02",
        "S06",
        "S07",
        "S08",
        "S09",
        "S10",
        "S12",
        "S13"
      ],
      "mean_pair_u_max": {
        "exact": "7/10",
        "rate": 0.7
      },
      "pair_count": 15,
      "pooled_u_max": {
        "exact": "2/3",
        "rate": 0.6666666666666666
      }
    }
  },
  "recommended_next_action": "PROCEED",
  "reproducibility": {
    "cases_sha256": "e88ece53756379dcb8a43a313dcfe0b5e71c7562bc507d9fdd87609eb0bb9959",
    "etcd_version": "mock",
    "git_commit": null,
    "preregistration_sha256": "0c8b12f9156e3a19cb784a7e5392e110fad256e56596c88718a9085e43d82348",
    "random_seeds": [
      42
    ],
    "source_sha256": "d859e70bec991dba0e3ea2555c6f329f380427ed6a8ba87a2f0308bb2f2e0a76",
    "stage1_source_sha256": "011a753dda886d12f206e43f6c934234ae837e6efe9a7880ba5c11ff61d5613c"
  },
  "security_gates": {
    "contract_a_illegal_reuse": null,
    "judge_mutants_killed": null,
    "later_writer_violations": null,
    "transcript_audit_violations": 0,
    "unauthorized_commits": null
  },
  "stage": "Stage 2",
  "verdict": "GO"
}
```

本阶段结束，等待人工审批解锁 Stage 3。
