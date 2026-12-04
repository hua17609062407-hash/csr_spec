# Route X — 第 1 周工程与实验规格书：声明式 CSR-Spec v2 编译器 + 端到端 Conforma→etcd 链路

**日期**：2026-12-02（已吸收 Exp 6 Kyverno 审计反馈更新至 v1.1）  
**目标会议**：ASE 2027（IEEE/ACM, CCF-A，`\documentclass[10pt,conference]{IEEEtran}`，摘要 `2027-03-04` / 全文 `2027-03-10 AoE`）  
**两周决策门策略**：第 1 周仅使用既有案例（Exp 2 / GitHub / AWS / GCP / Conforma / **已冻结审计通过的 Exp 6 Kyverno**）构建并**冻结**声明式编译器 `CSR-Spec v2`，同时打通 Conforma→`etcd` 端到端链路；第 2 周用冻结后的同一核心对从未见过的 **Kargo 官方原生 Go 晋级逻辑** 做严格首次盲测判决（所有用例与真值直接取自 Kargo 上游官方仓库，彻底规避“同一实现者准备用例”的效度局限）。

---

## 一、CSR-Spec v2 声明式发布契约语言规范（核心资产）

**核心原则**：将原 `exp5_decoupled.py` 中硬编码的 `if provider == ...` 逻辑彻底剥离。核心引擎只认识下述 **provider-agnostic 契约语法**，任何平台适配层只允许做**纯字段读取（0 行放行/拒绝控制流）**。

### 1.1 契约 Schema（YAML / JSON）

```yaml
contract_id: "example_release_contract"
schema_version: "csr-spec-v2"

# 1. 状态键声明与可观测性边界（供静态不可保证分析器使用）
state_keys:
  artifact:
    etcd_key: "/artifact/app"
    observability: "external_mirrored"   # etcd_native_linearizable | external_mirrored | unobservable
    max_sync_lag_note: "OCI tag mirrored before snapshot read"
  policy:
    etcd_key: "/policy/ver"
    observability: "etcd_native_linearizable"
  calendar:
    etcd_key: "/calendar/window"
    observability: "etcd_native_linearizable"

# 2. 类型化证据原语（四种有效性绑定类）
predicates:
  artifact_attested:
    kind: "content_identity"             # digest(S[key]) == expected_digest
    state_ref: "artifact"
    expected_from: "evidence.artifact_digest"
  policy_unchanged:
    kind: "issuance_revision"            # modrev_S(key) == pinned_rev
    state_ref: "policy"
    pinned_from: "grant.versions.policy"
  calendar_open:
    kind: "runtime_predicate"            # live pure predicate over S[key]
    state_ref: "calendar"
    expr: "value == 'OPEN' or request.freeze_approved == true"
  config_in_envelope:
    kind: "scoped_envelope"              # 通用复合范围谓词（吸收 Exp 6 K03/K04 教训：不限于旧版 replicas/cpu/egress 固定字典）
    state_ref: "config"
    constraints:                         # 支持数值上下界 + 集合/枚举成员复合约束（如 namespace in ["staging"] 且 replicas <= 5）
      - { field: "replicas", op: "<=", limit_from: "grant.limits.max_replicas" }
      - { field: "namespace", op: "in", limit_from: "grant.limits.allowed_namespaces" }

# 3. 布尔证明组合树（核心升级：原生支持多依据析取 OR 与合取 AND）
justification:
  all_of:
    - ref: "policy_unchanged"
    - any_of:                            # 支持 Kargo OneOf/approval 旁路、Sigstore authorities OR、Kyverno base OR PolicyException
        - ref: "artifact_attested"
        - ref: "explicit_stage_approval"

# 4. 消费次数与请求体幂等规范（吸收 Exp 6 K06 教训：显式区分未指定时的弃权行为）
consumption:
  mode: "single_use"                     # single_use | multi_use | unspecified
  key_template: "/single_use/{grant.id}"
idempotency:
  mode: "body_digest"                    # body_digest | unspecified
  ledger_key_template: "/release_ledger/{request.request_id}"
  body_digest_fields: ["object_id", "environment", "actor", "binding"]
```

### 1.2 从同一份声明自动生成的 4 项编译器产物

| # | 自动生成产物 | 核心算法与设计亮点 |
|---|---|---|
| **1** | **声明驱动快照读集 + 预提交求值器 + 最小见证提取器** | **动态读集自动拉取（吸收 Exp 6 教训）**：核心直接依据契约 `state_keys` 自动拉取一致 `etcd` 快照 $S$，彻底消除 Exp 6 中必须额外手写 `ConfiguredReadSet.acquire` 子类的桥接代码！<br>**最小见证锁（Minimal-Witness Locking）**：当 `any_of([B1, B2])` 中分支 `B1` 失败而 `B2` 成立时（例如 Kargo 的 `OneOf`/显式 `approval`、Sigstore 多 `authority`、Kyverno `PolicyException` 绕过基规则），仅收集支撑胜出分支 `B2` 的状态键集合 $W \subseteq \mathrm{ReadSet}(S)$，绝不锁定无关失败分支 `B1` 的键。 |
| **2** | **`etcd Txn.If` 原子锁计划** | 自动为每个 $k \in W$ 生成 `ModRev(k) == modrev_S(k)`；叠加 `ModRev(/release_ledger/<q>) == 0`、`ModRev(/revoked/<id>) == 0`；若 `consumption.mode == single_use`，自动附加 `ModRev(/single_use/<id>) == 0` 与 `Put(/single_use/<id>, q)`。 |
| **3** | **结构化可审计解释记录** | 每次调用产出机器可读的 JSON 解释树：记录哪条分支胜出、哪些谓词命中缓存/重算、锁定了哪些 `ModRevision`、以及拒绝/冲突的具体子句 ID。 |
| **4** | **静态 `UNSUPPORTED_GUARANTEE` / `ABSTAIN` 检查器** | 编译期与运行前自动检查并显式报告不受支持的保证（对齐 Exp 6 `K06` R6 语义）：<br>• 任何被引用键标为 `unobservable` → 编译期报错 `UNSUPPORTED_UNOBSERVABLE`；<br>• 声明为 `external_mirrored` → 强制在审计回执中附带异步复制边界警告；<br>• `consumption.mode == unspecified` 或 `idempotency.mode == unspecified` 且调用方请求有状态消费/幂等保证 → **强制弃权 `ABSTAIN_UNSPECIFIED`（`etcd_operations == 0`，不发放也不消费授权）**。 |

---

## 二、反作弊工程边界纪律（Adapter LOC 强制审计）

为满足 ASE 审稿人对“真声明式而非把 `if` 搬进代码”的审查标准，每个平台适配模块（`adapters/{github,aws,gcp,conforma,kargo,sigstore}.py`）必须满足：
1. **唯一允许接口**：`extract_facts(raw_state, raw_request) -> TypedFactBundle`（纯函数，将上游 JSON/YAML/CLI 输出转为类型化字典）。
2. **禁止控制流**：适配器内**严禁**出现 `allow` / `reject` / `conflict` / `committed` / `already_committed` 判决分支或 `Txn.If` 构造逻辑。
3. **自动审计脚本（`audit_adapter_loc.py`）**：用 Python `ast` 静态统计并随实验报告公开每个平台的四项指标：
   - `contract_decl_lines`（声明式契约行数）
   - `adapter_field_loc`（纯字段映射代码行数）
   - `adapter_decision_branches`（适配器内决策分支数，目标 **`0`**）
   - `core_engine_diff_loc`（冻结后核心引擎改动行数，第 2 周首次盲测目标 **`0`**）

---

## 三、第 1 周两项必跑验证（W1-A 零回归 + W1-B Conforma→etcd 端到端闭环）

### W1-A：既有平台零回归与零特例验证（含 Exp 6 Kyverno 标定回归）
* 为 **Exp 2（四契约）**、**GitHub**、**AWS Change Manager**、**Google Cloud Binary Authorization** 及 **Exp 6 Kyverno（`K01–K06` + `K01_race`/`K05_race`）** 编写纯声明式 `CSR-Spec v2` 契约文件，接入同一冻结核心（**0 行 `if provider == ...`，且移除 Exp 6 原本手写的 `ConfiguredReadSet` 桥接子类**），通过冻结判定器重跑全部 **154 个 Exp 5b `etcd` 单元 + 12 个 Exp 6 Kyverno `etcd` 单元**：
* **通过门禁**：Exp 2 `80/80` 全零异常；Exp 4 `30/30` 全一致；`C06` 提交锁 `m3`；`S04`/`C06_race`/`B04_race` 均 `Txn.If` 原子中止；Exp 6 Kyverno 普通判决 `11/11` 一致、`K01_race`/`K05_race` `2/2` 原子中止、`K06` 触发 `ABSTAIN_UNSPECIFIED`（`etcd_operations == 0`）；平坦缓存与依赖图全零分歧；所有适配器 `adapter_decision_branches == 0`。

### W1-B（GPT 实验二）：真实 Conforma `ec` 回执 → `etcd` 端到端消费链
彻底打通原 Figure 1(d) 中 Exp 5a 与 Exp 5b 之间的最后一跳，交付一条从头读到尾的完整真实记录：

1. **真实证据链数据结构（`VerificationReceipt`）**：
   - 实际调用本地 **Conforma `ec v0.10.69`**（`ec validate image --image 127.0.0.1:5000/... --public-key ... --ignore-rekor --output json`），直接解析真实 JSON 输出构造不可伪造的规范化验证回执：
     ```json
     {
       "verifier": "conforma-ec-v0.10.69",
       "resolved_digest": "sha256:...",
       "policy_sha256": "...",
       "public_key_sha256": "...",
       "ec_exit_code": 0,
       "ec_success": true,
       "raw_ec_json_sha256": "...",
       "request_id": "r1"
     }
     ```
   - 由 Conforma 适配器将该真实回执写入 `etcd`（不再绕过使用人工 `/approval/grant-1`），并由 `CSR-Spec v2` 编译生成的提交门**直接消费该回执**：同时校验 `receipt.ec_success == true`、`receipt.resolved_digest == digest(S[/artifact/app])`、`receipt.policy_sha256 == S[/policy/ver].policy_sha256`、`receipt.public_key_sha256 == S[/policy/ver].public_key_sha256`，并在 `Txn.If` 中原子锁定 `ModRev(/artifact/app) == modrev_S` 与 `ModRev(/policy/ver) == modrev_S`！
2. **四条端到端实测轨迹（全部在本地 OCI Distribution + Cosign + Conforma + `etcd v3.5.5` 闭环执行）**：

| 轨迹 ID | 完整端到端执行流程 | 预声明预期结果 |
|---|---|---|
| **`E2E_1_initial_D0`** | Registry `:release → D0`（已签）→ `ec` 返回 PASS 写入回执 → `etcd` 同步 `:release` 当前 digest 为 `D0(m1)` → `CSR-Spec v2` 消费回执并执行 `Txn.If` | **COMMIT**（账本写入 `r1` + `raw_ec_json_sha256`，`wire_compares` 锁 `/artifact/app=m1` 与 `/policy/ver`） |
| **`E2E_2_rollback_D0`** | `:release → D1(m2)`（`ec` FAIL，不放行）→ `:release → D0(m3)`（不重签，`ec` PASS 新回执或复用同公钥有效回执）→ `CSR-Spec v2` 消费回执并锁定 `m3` | **COMMIT**（账本写入 `r2`，`wire_compares` 锁 `/artifact/app=m3`） |
| **`E2E_3_trust_drift`** | 保持 `:release → D0(m3)`，但 `etcd` `/policy/ver` 切换为新公钥哈希（模拟信任配置变更）：<br>(a) 尝试复用旧 `ec` 回执；(b) 用新公钥重跑真实 `ec` | (a) **`CSR-Spec v2` 拒绝**（`receipt.public_key_sha256 != S[/policy/ver].public_key_sha256`）；<br>(b) 真实 `ec` 返回 **FAIL**，提交门拒绝（0 事务、0 账本写入） |
| **`E2E_4_post_eval_race`** | `E2E_2` 真实 `ec` PASS 且快照求值通过（`m3`）后、`Txn.If` 发送前，向 `etcd` 注入并发写入 `/artifact/app: D0(m3)→D1(m4)`（及对照组 `/policy/ver` 变更） | **ATOMIC ABORT**（真实 `Txn.If` 返回 `succeeded=False`，账本无 `r2` 条目） |

3. **明确信任与异步边界声明**：回执与静态分析器同步记录 `observability: external_mirrored`——明确交代 **`etcd` 仅对已同步至 `/artifact/app` 的镜像摘要提供线性化原子锁定**，若外部 OCI Registry 标签在同步之后异步变更（复制延迟窗口），则超出单集群 `etcd` 事务边界，必须由部署执行器按账本记录的不可变 `@sha256:<digest>`（而非可变 `:release` 标签）拉取镜像来闭合最后一跳。

---

## 四、第 1 周收官冻结清单（通往第 2 周 Kargo 盲测的硬闸门）

第 1 周结束时生成 **`csr_spec_v2_freeze.json`**（锁定 DSL schema、编译器源码、最小见证求值器、静态检查器、提交门核心、`audit_adapter_loc.py` 与 `W1-A`/`W1-B` 原始日志 SHA-256），确认以下 **4 项硬门禁全部通过** 后，再克隆 `akuity/kargo` 启动第 2 周盲测：
1. `adapter_decision_branches == 0`（所有既有平台适配器零控制流）；
2. `W1-A` 全量零回归（Exp 2 80/80、Exp 4 30/30、`C06`/`C06_race`/`B04_race` 全过）；
3. `W1-B` 四条 Conforma→`etcd` 真实端到端轨迹 4/4 通过，原始 `ec` JSON 回执哈希可逐条溯源至 `etcd` 账本条目；
4. 所有既有冻结基线（Stage 1–4、Exp 2–6，含 Exp 6 `033a6807...`）哈希保持零变更。
