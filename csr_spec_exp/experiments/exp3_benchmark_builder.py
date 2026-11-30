"""Author the mechanism-disjoint, semantically annotated Exp 3 fixtures."""

from hashlib import sha256
import json

from .stage2_probe_tree import FROZEN, ROOT, load_frozen


STORE = ROOT / "jianghua" / "exp3_diagnostic_generalization"
BENCHMARK = STORE / "exp3_benchmark.json"
LOCK = STORE / "benchmark.sha256"
EARLY = ("acl", "config", "runner", "policy", "checks")
SETTINGS = ("acl", "config", "service", "policy", "checks")


def case(identifier, mechanism, subset, phase, repair, log, evidence, initial, rationale, pair=None):
    definitions = load_frozen("interface.json")["probes"]
    facts = {name: {"code": "OK", "changed_fields": []} for name in definitions}
    causal = {}
    for key, reason in evidence.items():
        name, spec = key.split("=")
        code, _, diff = spec.partition(":")
        facts[name] = {"code": code, "changed_fields": [diff] if diff else []}
        causal[name] = reason
    return {
        "id": identifier, "mechanism": mechanism, "subset": subset, "phase": phase,
        "repair": repair, "raw_log": log, "initial_probes": initial, "collision_pair": pair,
        "facts": facts, "causal_rationale": rationale, "causal_probe_evidence": causal,
    }


def collision(pair, mechanism, phase, initial, evidence, left, right):
    rows = []
    for index, (repair, log, chain) in enumerate((left, right), 1):
        rows.append(case(f"{pair}.{index}", mechanism, "A", phase, repair, log, evidence, initial, chain, pair))
    return rows


def collisions():
    return [
        *collision("A01", "dependency-constraint-versus-mirror-object", "build",
                   ("acl", "dependencies", "config", "runner", "checks"),
                   {"dependencies=DENY": "批准的依赖图未解析完成，粗粒度读数无法区分约束失败和镜像缺包。",
                    "checks=DENY": "构建前置依赖检查因解析失败拒绝。"},
                   ("resolve_version_conflict", "The resolver cannot choose codec 3 and codec below 3 at once. Every referenced archive is present.",
                    "依赖约束交集为空，协调版本后解析和构建检查恢复。"),
                   ("publish_missing_dependency", "Resolution picked codec 3. The current approved mirror lacks its archive, and the version constraints are satisfiable.",
                    "版本已唯一确定，补齐批准镜像的缺包后解析和构建检查恢复。")),
        *collision("A02", "credential-validity-versus-derived-entitlement", "deploy", EARLY,
                   {"acl=DENY": "有效发布权限检查拒绝，粗粒度读数省略凭证和授权的细分原因。",
                    "checks=DENY": "部署前置权限检查收到拒绝。"},
                   ("refresh_authorized_token", "The deployment role is still active. Token validation rejected an otherwise authorized deployment after the token expiry.",
                    "发布授权仍生效，刷新已授权凭证即可解除两层拒绝。"),
                   ("request_scoped_role", "The credential is fresh and authenticated. The target environment has no publish grant for this principal.",
                    "认证通过但缺发布范围，申请限定角色后权限检查通过。")),
        *collision("A03", "reader-format-versus-archive-footer", "prepare",
                   ("acl", "config", "runner", "artifact", "checks"),
                   {"artifact=DENY": "归档读取/校验入口拒绝处理对象。",
                    "checks=DENY": "预发布包可读性检查被归档失败阻断。"},
                   ("select_compatible_artifact_reader", "The signed checksum matches. The archive reader cannot decode revision 5 of this format.",
                    "归档完整而读取器不支持新版格式，更换兼容读取器解除阻断。"),
                   ("recover_corrupt_archive", "The reader supports the declared revision. The fetched archive has a truncated footer and disagrees with the signed checksum.",
                    "读取器版本正确，恢复损坏归档解除校验失败。")),
        *collision("A04", "local-block-exhaustion-versus-managed-volume", "publish",
                   ("acl", "service", "artifact", "policy", "checks"),
                   {"service=DENY": "发布链路的可写容量健康检查失败。",
                    "artifact=DENY": "上传制品未能得到完整写入回执。",
                    "checks=DENY": "发布验证要求成功的制品写入回执。"},
                   ("free_disk", "Staging cannot allocate a single local block. The managed object volume has free space and accepts writes.",
                    "瓶颈在上传暂存盘，释放本地空间后可以完成上传。"),
                   ("restore_storage_capacity", "Uploader staging completed. The managed object volume refused the write because it has zero available blocks.",
                    "上传源已就绪而服务端卷耗尽，恢复对端写入容量后可以完成上传。")),
        *collision("A05", "protected-production-approval-predicate", "deploy",
                   ("acl", "config", "artifact", "policy", "checks"),
                   {"policy=DENY": "受保护的生产发布缺少一个政策前置条件，粗粒度读数不公开条款。",
                    "checks=DENY": "保护策略拒绝导致预发布检查失败。"},
                   ("obtain_required_review", "The release is linked to a tracked incident, but the mandatory approval from a production reviewer is absent.",
                    "工单已关联，补齐指定审核人的审批即可通过保护规则。"),
                   ("link_required_issue", "The mandatory production reviewer has approved. The release record is missing its required tracked incident link.",
                    "评审已满足，关联实际跟踪工单即可通过保护规则。")),
        *collision("A06", "managed-heap-versus-worker-thread-limit", "build",
                   ("acl", "runner", "service", "config", "checks"),
                   {"runner=DENY": "执行器核对运行参数后拒绝当前任务配置。",
                    "service=DENY": "执行资源检查报告构建进程超过已分配的资源包络。",
                    "checks=DENY": "编译进程在当前资源参数下无法完成。"},
                   ("adjust_heap", "Failure details show the managed build process exhausted its heap cap. All permitted worker threads were created.",
                    "容器资源足够且线程已创建，调整进程堆限制解除执行包络和构建失败。"),
                   ("correct_build_thread_count", "Heap stayed below its cap. The build process exceeded the executor thread allowance before compiling.",
                    "堆未耗尽，纠正超出执行配额的线程数解除执行包络和构建失败。")),
        *collision("A07", "capacity-admission-versus-runtime-maintenance", "deploy",
                   ("acl", "service", "config", "policy", "checks"),
                   {"service=UNAVAILABLE": "运行时暂时无法提供新部署。",
                    "checks=UNAVAILABLE": "部署验证等候运行时可用，尚未能执行。"},
                   ("wait_for_service", "The deployment service is offline under a maintenance event; nodes are allocated, and no public endpoint is accepting requests.",
                    "部署节点已经分配，待运行时的维护窗口结束即可继续。"),
                   ("wait_for_capacity", "Control plane is online. The allocator queues the requested instance class because every node in that class is occupied.",
                    "运行时正常，等待目标规格释放节点才可取得部署实例。")),
        *collision("A08", "uploader-project-quota-versus-shared-ingest-slots", "publish",
                   ("acl", "service", "artifact", "policy", "checks"),
                   {"service=UNAVAILABLE": "入口暂时不分配本次上传的处理槽。",
                    "artifact=DENY": "没有入口处理槽，上传对象没有通过提交。",
                    "checks=DENY": "接收回执缺失导致发布检查失败。"},
                   ("limit_upload_concurrency", "This publisher started 17 uploads with an allowed maximum of 16. Ingest operators confirm shared slots are available.",
                    "仅发布者自身超过并发限额，降低自身上传并发后即可获得空闲槽。"),
                   ("wait_for_capacity", "This publisher has one in-flight upload. The shared ingress reports all worker slots occupied across publishers.",
                    "自身未超限，共享接收池满载，等待全局槽位释放后可提交。")),
        *collision("A09", "lost-upstream-ack-versus-ack-service-outage", "publish",
                   ("acl", "artifact", "service", "runner", "checks"),
                   {"service=UNAVAILABLE": "已提交的最近一次状态显示回执服务未响应。",
                    "checks=DENY": "发布确认检查未取得回执。"},
                   ("retry_unchanged", "The upload stream reset once during the acknowledge step. A subsequent health result is good and the operation is explicitly idempotent.",
                    "服务已恢复且请求可幂等重放，原样重试即可取得回执。"),
                   ("wait_for_service", "Repeated health checks from the dispatcher failed. The acknowledgement endpoint reports an ongoing outage.",
                    "回执服务持续不可用，等服务恢复后才能取得回执。")),
        *collision("A10", "duplicate-policy-ids-versus-persisted-policy-encoding", "verify", EARLY,
                   {"config=DENY": "规则载入的输入验证未通过。",
                    "policy=DENY": "策略评估器因无法载入规则集合拒绝运行。",
                    "checks=DENY": "规则验证未能执行。"},
                   ("deduplicate_rules", "Rule loading stops at two current-format entries with the same identifier; the parser recognizes both objects.",
                    "当前规则格式有效，去掉重复编号后加载和检查恢复。"),
                   ("migrate_stored_release_api", "Each rule ID is unique. The persisted release-policy object still uses a retired wire version and cannot be read.",
                    "规则编号唯一，迁移持久化对象的旧版 API 编码后加载和检查恢复。")),
    ]


def sequential():
    subset = "B1"
    cases = [
        ("B101", "outbound-destination-allowlist", "deploy", "correct_approved_egress",
         "Admission rejects the URL host in egress. The allowed hostname is already provisioned and points to the same registry.",
         {"config=DENY:egress": "配置检查定位被拒出站目标所在的 egress 字段。",
          "policy=DENY:egress": "准入策略拒绝该出站地址。",
          "checks=DENY": "准入拒绝使发布检查失败。"},
         EARLY, "将 egress 改到已批准主机，解除配置与准入拒绝。"),
        ("B102", "tenant-replica-count-ceiling", "deploy", "reduce_resource_request",
         "The namespace allows at most five replicas. The current spec requests twelve, while CPU and the image pass validation.",
         {"config=DENY:replicas": "副本请求超出命名空间规定上限。",
          "policy=DENY:replicas": "准入配额拒绝副本字段。",
          "checks=DENY": "超配阻断部署检查。"},
         EARLY, "将副本数降到命名空间上限内即可解除配额拒绝。"),
        ("B103", "per-container-compute-cap", "deploy", "reduce_resource_request",
         "Container CPU limit is 8 cores; the runtime policy admits at most 4 cores per container. The replica count is allowed.",
         {"config=DENY:cpu_limit": "容器级计算请求超过每容器上限。",
          "policy=DENY:cpu_limit": "准入策略拒绝过高 CPU 上限。",
          "checks=DENY": "CPU 资源门阻断发布检查。"},
         EARLY, "把 cpu_limit 降到每容器允许范围后通过策略与配置检查。"),
        ("B104", "placement-resource-capacity", "deploy", "reduce_resource_request",
         "The rollout specifies four feasible replicas, but restricts placement to a pool with three free slots. The quota policy permits four.",
         {"config=DENY:replicas": "发布规格超过当前选定节点池的可放置副本数。",
          "service=UNAVAILABLE": "所选池无第四个放置槽，资源编排未能提供该部署。",
          "checks=DENY": "放置检查在批准节点池上失败。"},
         SETTINGS, "降到可放置的副本数，使节点池能提供该部署，策略本身已允许原上限。"),
        ("B105", "declarative-replica-type-validation", "deploy", "fix_schema_values",
         "Replicas is the string three. This manifest revision requires an integer and fails type validation before quota admission.",
         {"config=DENY:replicas": "配置模式拒绝副本字段的字符串类型。",
          "checks=DENY": "模式校验失败阻断发布检查。"},
         EARLY, "把副本字段改为合法整数，解除类型校验失败。"),
        ("B106", "declarative-cpu-positive-range", "build", "fix_schema_values",
         "The build resource manifest sets cpu_limit to zero. The current schema requires a strictly positive number before launching the compile step.",
         {"config=DENY:cpu_limit": "模式检查拒绝 cpu_limit 的零值。",
          "checks=DENY": "编译尚未启动，资源值校验失败。"},
         EARLY, "把 CPU 字段改为合法的正数，解除输入值校验失败。"),
        ("B107", "runner-shell-unspecified", "build", "declare_action_shell",
         "An inline run step is missing its shell; the composite runner has no inherited interpreter.",
         {"runner=DENY": "执行器元数据检查拒绝没有解释器声明的步骤。",
          "checks=DENY": "构建步骤无法启动。"},
         EARLY, "在步骤上补写解释器声明后可启动，配置内容本身已通过。"),
        ("B108", "runner-shell-inheritance-mismatch", "build", "declare_action_shell",
         "The run step inherits the Windows command interpreter from another job, but its script is POSIX. The job schema rejects the incompatible interpreter override.",
         {"config=DENY": "工作流结构检查拒绝与脚本不兼容的继承解释器。",
          "runner=DENY": "执行器无法按继承的解释器启动脚本。",
          "checks=DENY": "解释器不兼容使构建检查失败。"},
         EARLY, "显式声明兼容的步骤解释器来覆盖错误继承，解除配置和运行器拒绝。"),
        ("B109", "controller-rollout-strategy-api-migration", "prepare", "update_controller_manifest",
         "The controller package still has a flat rolloutStrategy value. The new controller API expects a rollout strategy object with a type and parameters.",
         {"config=STALE": "控制器清单以旧版标量形状描述发布策略。",
          "policy=STALE": "对控制器资源的准入兼容声明已失效。",
          "checks=DENY": "控制器清单验证未通过。"},
         EARLY, "将控制器清单中的发布策略迁为当前 API 对象，恢复准入兼容及验证。"),
        ("B110", "controller-scale-binding-migration", "deploy", "update_controller_manifest",
         "The controller bundle writes replicas to the retired scale-field location. The target controller now reads that value from a different location.",
         {"config=STALE:replicas": "版本锚定的缩放绑定过期，定位到 replicas 字段。",
          "checks=DENY": "控制器资源形状检查拒绝这份旧版清单。"},
         EARLY, "更新控制器清单的副本字段位置，恢复新版控制器的缩放绑定。"),
        ("B111", "render-map-coerced-to-scalar", "prepare", "fix_rendered_template",
         "Source values have the expected mapping shape. A conditional in the template emits the mapping as a scalar string in the generated manifest.",
         {"config=DENY": "生成清单的映射节点被渲染成标量而验证失败。",
          "checks=DENY": "渲染产物校验未通过。"},
         EARLY, "纠正模板中的标量转换分支，使生成清单恢复映射结构。"),
        ("B112", "render-required-egress-block-omitted", "prepare", "fix_rendered_template",
         "The source contains the approved outbound endpoint. A template indentation bug omits the mandatory egress block from the generated document.",
         {"config=DENY:egress": "生成文件缺少必填 egress 段，配置结构检查失败。",
          "checks=DENY": "生成清单不完整导致验证失败。"},
         EARLY, "修复模板缩进以生成原本正确的 egress 配置，恢复验证。"),
    ]
    return [case(row[0], row[1], subset, *row[2:]) for row in cases]


def active():
    subset = "B2"
    initial = ("checks",)
    cases = [
        ("B201", "dependency-coordinate-registry-rename", "build", "reconcile_package_coordinate",
         "Dependency lookup used the registered package's old namespace. The registry returns a rename record pointing to the same version in the new namespace.",
         {"dependencies=STALE": "依赖请求使用已迁走的包坐标。",
          "checks=DENY": "构建前置解析用旧坐标未完成。"},
         "更新包坐标到登记的新命名空间，依赖解析可以完成。"),
        ("B202", "dependency-index-cache-stale-digest", "build", "refresh_cache",
         "The current authoritative index resolves every coordinate. A cached index artifact references old checksums and was marked stale by validation.",
         {"dependencies=STALE": "解析使用了缓存中已失效的依赖索引。",
          "artifact=STALE": "缓存索引制品的校验和不再匹配权威索引。",
          "checks=DENY": "解析对过期索引提交失败。"},
         "刷新依赖索引缓存，取回权威校验和并恢复解析。"),
        ("B203", "lockfile-resolver-tool-decode", "build", "update_runner_tool",
         "The runner installed resolver 2, but this signed lockfile requires schema 4. The resolver rejects the document before it can fetch dependencies.",
         {"runner=STALE": "运行器的解析工具版本不能解码新版锁文件。",
          "dependencies=DENY": "解析器因锁文件版本拒绝生成依赖图。",
          "checks=DENY": "前置依赖检查失败。"},
         "升级运行器解析工具，读取有效锁文件并生成依赖图。"),
        ("B204", "configured-provider-selector-generation", "deploy", "fix_provider_schema",
         "The active provider stopped supporting its scalar selector. The release bundle still sends that selector; admission rejects the removed field.",
         {"config=STALE": "提供器配置仍使用已移除的 selector。",
          "policy=DENY": "提供器的准入拒绝该已移除字段。",
          "checks=STALE": "验证确认提供器请求与现行 schema 不兼容。"},
         "按提供器 schema 替换旧字段，解除配置和准入拒绝。"),
        ("B205", "deployed-upstream-resource-relocation", "deploy", "fix_upstream_resource_path",
         "The deployment points to /catalog/v1. The approved upstream is healthy; that resource moved to /catalog/v2 and the old path returns 404.",
         {"config=DENY": "配置中的资源路径已无法通过存在性检查。",
          "service=DENY": "批准的源站拒绝旧资源路径。",
          "checks=STALE": "已配置的上游资源引用过期。"},
         "调到同一批准源站的新资源路径，恢复配置验证。"),
        ("B206", "deployment-manifest-render-cache-generation", "deploy", "refresh_cache",
         "The checked-in manifest is already current. Deployment loaded an old rendered manifest from its local cache and verified its version as stale.",
         {"config=STALE": "部署读取到缓存中的旧配置生成版。",
          "artifact=STALE": "缓存生成清单制品的版本落后于当前源。",
          "checks=STALE": "部署验证发现用了旧生成物。"},
         "刷新生成清单缓存即可取到当前版本，原始源已经有效。"),
        ("B207", "publish-release-tag-binding", "publish", "reconcile_release_tag",
         "This artifact manifest declares release 4.2.1. The configured publish tag still names 4.2.0, and the registry rejects the mismatched association.",
         {"config=STALE": "发布配置引用的版本标签落后于制品清单。",
          "artifact=DENY": "注册表拒绝把制品关联到不匹配标签。",
          "checks=DENY": "版本关联验证拒绝。"},
         "将发布标签与签名制品版本对齐，解除注册表的绑定拒绝。"),
        ("B208", "publish-coordinate-normalization", "publish", "reconcile_package_coordinate",
         "The publish manifest uses Tools/MyLib as the package coordinate. The registry validates lowercase canonical coordinates and rejects that name; the release tag is current.",
         {"config=DENY": "发布清单包坐标不符合大小写规范。",
          "artifact=DENY": "注册表拒绝登记到非规范坐标的制品。",
          "checks=DENY": "包坐标校验拒绝。"},
         "将配置中的发布坐标改为登记的规范坐标，发布标签已经正确。"),
        ("B209", "provider-required-discriminator-added", "prepare", "fix_provider_schema",
         "Provider bundle generation 5 requires an explicit driver discriminator. Its manifest still conforms only to generation 4, so provider input validation rejects it.",
         {"config=DENY": "输入缺少新版提供器强制的 driver 判别字段。",
          "checks=STALE": "捆绑声明仍按上代提供器输入协议生成。"},
         "按新版提供器模式补写判别字段，恢复捆绑验证。"),
        ("B210", "provider-bundle-generator-tool-version", "prepare", "update_runner_tool",
         "The bundle generator bundled on this runner serializes map keys according to a retired protocol. The source provider declaration is ready and needs no edits.",
         {"config=STALE": "生成的配置沿用旧版键序列化协议。",
          "runner=STALE": "执行器上的生成工具过旧。",
          "checks=STALE": "产物验证发现捆绑协议版本落后。"},
         "升级运行器生成工具并重新生成，与源配置声明一致。"),
        ("B211", "verification-policy-resource-reference-path", "verify", "fix_upstream_resource_path",
         "The verification policy references /rules/gates/core, but this approved service locates the existing rule resource at /rules/core/gates. The checker receives 404 for the policy reference.",
         {"policy=STALE": "验证策略保存了无效的上游资源路径。",
          "service=DENY": "批准服务拒绝策略引用的路径。",
          "checks=DENY": "验证无法取得必需规则内容。"},
         "改正策略的资源路径即可载入现有规则，服务不需要恢复。"),
        ("B212", "validation-compiled-policy-cache-expired", "verify", "refresh_cache",
         "The current signed authorization policy permits the operation. The verifier loaded a compiled policy artifact from its local cache and flagged the artifact as stale; its prior deny rule produced this result.",
         {"policy=DENY": "实际使用的过期缓存规则给出了拒绝。",
          "artifact=STALE": "缓存中的已编译策略制品版本落后于当前签名策略。",
          "checks=DENY": "旧版规则的拒绝阻断验证。"},
         "刷新已编译规则缓存，替换过期制品并读取已生效的批准策略，消除旧拒绝。"),
    ]
    return [case(*row[:2], subset, *row[2:6], initial, row[6]) for row in cases]


def development():
    return [
        case("D01", "dev-provenance-audit-temporary-unavailability", "DEV", "verify", "wait_for_service",
             "The provenance verifier is offline for maintenance while the audit request is waiting.",
             {"service=UNAVAILABLE": "审计依赖的来源验证服务维护中。",
              "checks=UNAVAILABLE": "审计尚未能取到服务响应。"},
             ("policy", "artifact", "runner", "service", "checks"),
             "等待来源验证服务恢复即可完成审计。"),
    ]


def author():
    heldout = collisions() + sequential() + active()
    return {
        "version": "exp3-benchmark-v2.1", "fixture_provenance": "individually authored synthetic operational fixtures",
        "prior": "uniform over the locked held-out states; cluster by named generating mechanism",
        "interface_sha256": FROZEN["interface.json"], "prior_id": "exp3_diagnostic_v2",
        "heldout": heldout, "development": development(),
    }


def main():
    load_frozen("interface.json")
    STORE.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(author(), ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    with BENCHMARK.open("xb") as stream:
        stream.write(data)
    value = sha256(data).hexdigest()
    with LOCK.open("x", encoding="ascii") as stream:
        stream.write(f"{value}  {BENCHMARK.name}\n")
    print(value)


if __name__ == "__main__":
    main()
