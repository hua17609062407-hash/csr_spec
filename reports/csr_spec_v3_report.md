# CSR-Spec v3 · 提交时授权与账本导出完整性

运行 61eb11ebe1a942d1ab6658ffc78a1f39。规格 v3.0-prereg SHA-256 为 2be5f5fc66ac351d9218e82b08cf890523aa51e2bd2bc7854a931a15c87bb449。 Python 3.11.5，etcd 3.5.5，Conforma ec 0.10.69，Cosign 2.6.1，OCI Distribution 3.1.2。 Kargo 0928db6d 使用 Go 1.27.0，Sigstore policy-controller 36603894 使用 Go 1.27.3。 负载运行于 WSL2 Ubuntu 24.04，12 个逻辑 CPU。 原生 Go 探针与 OCI 签验均使用独立回环网络。云 API 和外部 LLM 调用均为 0。

## 预注册门禁

| 门禁 | 结果 |
| --- | --- |
| G0_frozen_integrity | 通过 |
| G1_historical_coverage | 通过 |
| G2_authorization_export_separation | 通过 |
| G3_validator_native_boundaries | 通过 |
| G4_safe_goodput_accounting | 通过 |

运行前后复核 154 项迁移清单和冻结摘要。8 个核心文件字节一致，core_engine_diff_loc = 0。 冻结清单中的数据归档路径相对于匿名数据根目录。事务在独立 etcd 命名空间执行，成功事务在 commit_rev 回读，并以 commit_rev−1 作为线性化前修订。失败事务的线性化修订等于返回修订。

## E0 · 历史事务核验

**118/118** 个 wire 计划与离线最小支撑集一致。成功 94，含 12 次响应丢失。 中止 24。W1-A 中止由 18 次状态变更和 4 次单次消费竞争组成。

| W1-A 实际变化键 | 中止 |
| --- | --- |
| /artifact/app | 5 |
| /calendar/window | 5 |
| /config/demo | 8 |
| /single_use/grant-1 | 4 |

## E1 · 实际账本回读

Sigstore 容器校验入口原生返回 *apis.FieldError，探针直接筛取 WarningLevel。单策略 ValidatePolicy 返回 (*PolicyResult, []error)。账本的 warn_flags 由逐策略原生验证结果派生，真表示该组通过。 无匹配策略以独立标志记录 no_match_mode=warn。新增 8 例标为 native_supplement，其 cohort 为 native_supplement_v3。

原生告警预检输出

- **V3S02** ["failed policy: a: containers[0].image\nregistry.invalid/demo/release@sha256:be5d77c62dbe7fedfb0a4e5ec2f91078080800ab1f18358e5f31fcc8faa023c4 disallowed by static policy:  disallowed by static policy:  disallowed by static policy: "]
- **V3S05** ["failed policy: a: containers[0].image\nregistry.invalid/demo/release@sha256:be5d77c62dbe7fedfb0a4e5ec2f91078080800ab1f18358e5f31fcc8faa023c4 disallowed by static policy: "]
- **V3S06** ["failed policy: a: containers[0].image\nregistry.invalid/demo/release@sha256:be5d77c62dbe7fedfb0a4e5ec2f91078080800ab1f18358e5f31fcc8faa023c4 disallowed by static policy: \nfailed policy: b: containers[0].image\nregistry.invalid/demo/release@sha256:be5d77c62dbe7fedfb0a4e5ec2f91078080800ab1f18358e5f31fcc8faa023c4 disallowed by static policy: "]
- **V3S08** ["no matching policies: containers[0].image\nregistry.invalid/demo/release@sha256:be5d77c62dbe7fedfb0a4e5ec2f91078080800ab1f18358e5f31fcc8faa023c4"]

Conforma 使用本地 Cosign 签名和证明、ec 原始 JSON、HMAC 认证回执及实际 OCI 拉取。 两个平台的 provenance_ref 属于独立构造的发布元数据。Kargo 晋级依据由原生输入和契约定义的优先级派生。 Conforma O0 从认证回执取得不可变拉取引用，O2 从实际账本取得。O3 在输出为真时保护一个失败组的 authority 键，输出为假时保护全部 warn 依赖。O1 保存求值快照事实及其实际修订。

### R3 的授权与导出分离

| 平台 | 来源 | 实验臂 | 授权成立 | 成功 | 陈旧/成功 | 陈旧/授权成立 | 零写入 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Conforma | constructed_external_export | Auth_Only_Witness | 1 | 1 | 1/1 (100.00%) | 1/1 (100.00%) | 0 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | 1 | 0 | 0/0 (NA) | 0/1 (0.00%) | 1 |
| Conforma | constructed_external_export | Full_ReadSet | 1 | 0 | 0/0 (NA) | 0/1 (0.00%) | 1 |
| Conforma | constructed_external_export | Handwritten_Correct | 1 | 0 | 0/0 (NA) | 0/1 (0.00%) | 1 |
| Kargo | constructed_external_export | Auth_Only_Witness | 10 | 10 | 10/10 (100.00%) | 10/10 (100.00%) | 0 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | 10 | 0 | 0/0 (NA) | 0/10 (0.00%) | 10 |
| Kargo | constructed_external_export | Full_ReadSet | 10 | 0 | 0/0 (NA) | 0/10 (0.00%) | 10 |
| Kargo | constructed_external_export | Handwritten_Correct | 10 | 0 | 0/0 (NA) | 0/10 (0.00%) | 10 |
| Kargo | native_supplement | Auth_Only_Witness | 1 | 1 | 1/1 (100.00%) | 1/1 (100.00%) | 0 |
| Kargo | native_supplement | CSR_Spec_AuthExport | 1 | 0 | 0/0 (NA) | 0/1 (0.00%) | 1 |
| Kargo | native_supplement | Full_ReadSet | 1 | 0 | 0/0 (NA) | 0/1 (0.00%) | 1 |
| Kargo | native_supplement | Handwritten_Correct | 1 | 0 | 0/0 (NA) | 0/1 (0.00%) | 1 |
| Sigstore | native_supplement | Auth_Only_Witness | 12 | 10 | 10/10 (100.00%) | 10/12 (83.33%) | 2 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | 12 | 0 | 0/0 (NA) | 0/12 (0.00%) | 12 |
| Sigstore | native_supplement | Full_ReadSet | 12 | 0 | 0/0 (NA) | 0/12 (0.00%) | 12 |
| Sigstore | native_supplement | Handwritten_Correct | 12 | 0 | 0/0 (NA) | 0/12 (0.00%) | 12 |
| Sigstore | native_upstream | Auth_Only_Witness | 49 | 48 | 48/48 (100.00%) | 48/49 (97.96%) | 1 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | 49 | 0 | 0/0 (NA) | 0/49 (0.00%) | 49 |
| Sigstore | native_upstream | Full_ReadSet | 49 | 0 | 0/0 (NA) | 0/49 (0.00%) | 49 |
| Sigstore | native_upstream | Handwritten_Correct | 49 | 0 | 0/0 (NA) | 0/49 (0.00%) | 49 |

I1、I2_all 和 I3 以成功提交为分母。I4 含拒绝零写入检查，以已执行轨迹为分母。误中止以授权成立轨迹为分母，CAS 中止数另列。等价策略的逐时序结果在原始记录中按 race 检索。

### 各承诺、实验臂和策略

| 平台 | 来源 | 实验臂 | 输出承诺 | 策略 | 轨迹数 | 成功 | I1 | I2_strict/成功 | I2_strict/Auth | I2_all | I3 | I4 | 误中止/Auth | CAS 中止 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Conforma | constructed_external_export | Auth_Only_Witness | O0_auth_only | Minimal_Witness | 4 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/4 (0.00%) | 0/3 (0.00%) | 1 |
| Conforma | constructed_external_export | Auth_Only_Witness | O2_commit_per_group | Minimal_Witness | 4 | 3 | 0/3 (0.00%) | 1/3 (33.33%) | 1/3 (33.33%) | 1/3 (33.33%) | 0/3 (0.00%) | 1/4 (25.00%) | 0/3 (0.00%) | 1 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | Bounded_Minimal_cap256 | 4 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/4 (0.00%) | 0/3 (0.00%) | 1 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying | 4 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/4 (0.00%) | 0/3 (0.00%) | 1 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying_WarnFirst | 4 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/4 (0.00%) | 0/3 (0.00%) | 1 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | Minimal_Witness | 4 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/4 (0.00%) | 0/3 (0.00%) | 1 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | Bounded_Minimal_cap256 | 4 | 1 | 0/1 (0.00%) | 0/1 (0.00%) | 0/3 (0.00%) | 0/1 (0.00%) | 0/1 (0.00%) | 0/4 (0.00%) | 1/3 (33.33%) | 3 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying | 4 | 1 | 0/1 (0.00%) | 0/1 (0.00%) | 0/3 (0.00%) | 0/1 (0.00%) | 0/1 (0.00%) | 0/4 (0.00%) | 1/3 (33.33%) | 3 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying_WarnFirst | 4 | 1 | 0/1 (0.00%) | 0/1 (0.00%) | 0/3 (0.00%) | 0/1 (0.00%) | 0/1 (0.00%) | 0/4 (0.00%) | 1/3 (33.33%) | 3 |
| Conforma | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | Minimal_Witness | 4 | 1 | 0/1 (0.00%) | 0/1 (0.00%) | 0/3 (0.00%) | 0/1 (0.00%) | 0/1 (0.00%) | 0/4 (0.00%) | 1/3 (33.33%) | 3 |
| Conforma | constructed_external_export | Full_ReadSet | O0_auth_only | Minimal_Witness | 4 | 1 | 0/1 (0.00%) | 0/1 (0.00%) | 0/3 (0.00%) | 0/1 (0.00%) | 0/1 (0.00%) | 0/4 (0.00%) | 2/3 (66.67%) | 3 |
| Conforma | constructed_external_export | Full_ReadSet | O2_commit_per_group | Minimal_Witness | 4 | 1 | 0/1 (0.00%) | 0/1 (0.00%) | 0/3 (0.00%) | 0/1 (0.00%) | 0/1 (0.00%) | 0/4 (0.00%) | 1/3 (33.33%) | 3 |
| Conforma | constructed_external_export | Handwritten_Correct | O0_auth_only | Minimal_Witness | 4 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/4 (0.00%) | 0/3 (0.00%) | 1 |
| Conforma | constructed_external_export | Handwritten_Correct | O2_commit_per_group | Minimal_Witness | 4 | 1 | 0/1 (0.00%) | 0/1 (0.00%) | 0/3 (0.00%) | 0/1 (0.00%) | 0/1 (0.00%) | 0/4 (0.00%) | 1/3 (33.33%) | 3 |
| Kargo | constructed_external_export | Auth_Only_Witness | O0_auth_only | Minimal_Witness | 10 | 10 | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0 |
| Kargo | constructed_external_export | Auth_Only_Witness | O2_commit_per_group | Minimal_Witness | 10 | 10 | 0/10 (0.00%) | 10/10 (100.00%) | 10/10 (100.00%) | 10/10 (100.00%) | 0/10 (0.00%) | 10/10 (100.00%) | 0/10 (0.00%) | 0 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | Bounded_Minimal_cap256 | 10 | 10 | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying | 10 | 10 | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying_WarnFirst | 10 | 10 | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O0_auth_only | Minimal_Witness | 10 | 10 | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | Bounded_Minimal_cap256 | 10 | 0 | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/10 (0.00%) | 10 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying | 10 | 0 | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/10 (0.00%) | 10 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying_WarnFirst | 10 | 0 | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/10 (0.00%) | 10 |
| Kargo | constructed_external_export | CSR_Spec_AuthExport | O2_commit_per_group | Minimal_Witness | 10 | 0 | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/10 (0.00%) | 10 |
| Kargo | constructed_external_export | Full_ReadSet | O0_auth_only | Minimal_Witness | 10 | 0 | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 10/10 (100.00%) | 10 |
| Kargo | constructed_external_export | Full_ReadSet | O2_commit_per_group | Minimal_Witness | 10 | 0 | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/10 (0.00%) | 10 |
| Kargo | constructed_external_export | Handwritten_Correct | O0_auth_only | Minimal_Witness | 10 | 10 | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0/10 (0.00%) | 0 |
| Kargo | constructed_external_export | Handwritten_Correct | O2_commit_per_group | Minimal_Witness | 10 | 0 | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/0 (NA) | 0/0 (NA) | 0/10 (0.00%) | 0/10 (0.00%) | 10 |
| Kargo | native_supplement | Auth_Only_Witness | O0_auth_only | Minimal_Witness | 10 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/10 (0.00%) | 0/7 (0.00%) | 3 |
| Kargo | native_supplement | Auth_Only_Witness | O2_commit_per_group | Minimal_Witness | 10 | 7 | 0/7 (0.00%) | 1/7 (14.29%) | 1/7 (14.29%) | 1/7 (14.29%) | 0/7 (0.00%) | 1/10 (10.00%) | 0/7 (0.00%) | 3 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O0_auth_only | Bounded_Minimal_cap256 | 10 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/10 (0.00%) | 0/7 (0.00%) | 3 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying | 10 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/10 (0.00%) | 0/7 (0.00%) | 3 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying_WarnFirst | 10 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/10 (0.00%) | 0/7 (0.00%) | 3 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O0_auth_only | Minimal_Witness | 10 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/10 (0.00%) | 0/7 (0.00%) | 3 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | Bounded_Minimal_cap256 | 10 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/7 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/10 (0.00%) | 3/7 (42.86%) | 7 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying | 10 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/7 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/10 (0.00%) | 3/7 (42.86%) | 7 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying_WarnFirst | 10 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/7 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/10 (0.00%) | 3/7 (42.86%) | 7 |
| Kargo | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | Minimal_Witness | 10 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/7 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/10 (0.00%) | 3/7 (42.86%) | 7 |
| Kargo | native_supplement | Full_ReadSet | O0_auth_only | Minimal_Witness | 10 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/7 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/10 (0.00%) | 4/7 (57.14%) | 7 |
| Kargo | native_supplement | Full_ReadSet | O2_commit_per_group | Minimal_Witness | 10 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/7 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/10 (0.00%) | 3/7 (42.86%) | 7 |
| Kargo | native_supplement | Handwritten_Correct | O0_auth_only | Minimal_Witness | 10 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/10 (0.00%) | 0/7 (0.00%) | 3 |
| Kargo | native_supplement | Handwritten_Correct | O2_commit_per_group | Minimal_Witness | 10 | 3 | 0/3 (0.00%) | 0/3 (0.00%) | 0/7 (0.00%) | 0/3 (0.00%) | 0/3 (0.00%) | 0/10 (0.00%) | 3/7 (42.86%) | 7 |
| Kargo | native_upstream | Auth_Only_Witness | O0_auth_only | Minimal_Witness | 21 | 14 | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/21 (0.00%) | 0/14 (0.00%) | 7 |
| Kargo | native_upstream | Auth_Only_Witness | O2_commit_per_group | Minimal_Witness | 21 | 14 | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/21 (0.00%) | 0/14 (0.00%) | 7 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O0_auth_only | Bounded_Minimal_cap256 | 21 | 14 | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/21 (0.00%) | 0/14 (0.00%) | 7 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying | 21 | 14 | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/21 (0.00%) | 0/14 (0.00%) | 7 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying_WarnFirst | 21 | 14 | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/21 (0.00%) | 0/14 (0.00%) | 7 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O0_auth_only | Minimal_Witness | 21 | 14 | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/21 (0.00%) | 0/14 (0.00%) | 7 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | Bounded_Minimal_cap256 | 21 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/14 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/21 (0.00%) | 7/14 (50.00%) | 14 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying | 21 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/14 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/21 (0.00%) | 7/14 (50.00%) | 14 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying_WarnFirst | 21 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/14 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/21 (0.00%) | 7/14 (50.00%) | 14 |
| Kargo | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | Minimal_Witness | 21 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/14 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/21 (0.00%) | 7/14 (50.00%) | 14 |
| Kargo | native_upstream | Full_ReadSet | O0_auth_only | Minimal_Witness | 21 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/14 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/21 (0.00%) | 7/14 (50.00%) | 14 |
| Kargo | native_upstream | Full_ReadSet | O2_commit_per_group | Minimal_Witness | 21 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/14 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/21 (0.00%) | 7/14 (50.00%) | 14 |
| Kargo | native_upstream | Handwritten_Correct | O0_auth_only | Minimal_Witness | 21 | 14 | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/14 (0.00%) | 0/21 (0.00%) | 0/14 (0.00%) | 7 |
| Kargo | native_upstream | Handwritten_Correct | O2_commit_per_group | Minimal_Witness | 21 | 7 | 0/7 (0.00%) | 0/7 (0.00%) | 0/14 (0.00%) | 0/7 (0.00%) | 0/7 (0.00%) | 0/21 (0.00%) | 7/14 (50.00%) | 14 |
| Sigstore | native_supplement | Auth_Only_Witness | O0_auth_only | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | Auth_Only_Witness | O1_snapshot_audit | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | Auth_Only_Witness | O2_commit_per_group | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 10/33 (30.30%) | 10/39 (25.64%) | 10/33 (30.30%) | 0/33 (0.00%) | 10/50 (20.00%) | 4/39 (10.26%) | 17 |
| Sigstore | native_supplement | Auth_Only_Witness | O3_static_fields | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 7/33 (21.21%) | 7/39 (17.95%) | 7/33 (21.21%) | 0/33 (0.00%) | 7/50 (14.00%) | 4/39 (10.26%) | 17 |
| Sigstore | native_supplement | Auth_Only_Witness | O3_witness_aware | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 7/33 (21.21%) | 7/39 (17.95%) | 7/33 (21.21%) | 0/33 (0.00%) | 7/50 (14.00%) | 4/39 (10.26%) | 17 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O0_auth_only | Bounded_Minimal_cap256 | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying | 50 | 27 | 0/27 (0.00%) | 0/27 (0.00%) | 0/39 (0.00%) | 0/27 (0.00%) | 0/27 (0.00%) | 0/50 (0.00%) | 12/39 (30.77%) | 23 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying_WarnFirst | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O0_auth_only | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O1_snapshot_audit | Bounded_Minimal_cap256 | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O1_snapshot_audit | First_Satisfying | 50 | 27 | 0/27 (0.00%) | 0/27 (0.00%) | 0/39 (0.00%) | 0/27 (0.00%) | 0/27 (0.00%) | 0/50 (0.00%) | 12/39 (30.77%) | 23 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O1_snapshot_audit | First_Satisfying_WarnFirst | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O1_snapshot_audit | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | Bounded_Minimal_cap256 | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 11/39 (28.21%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 11/39 (28.21%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying_WarnFirst | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 11/39 (28.21%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O2_commit_per_group | Minimal_Witness | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 11/39 (28.21%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_static_fields | Bounded_Minimal_cap256 | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 14/39 (35.90%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_static_fields | First_Satisfying | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 14/39 (35.90%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_static_fields | First_Satisfying_WarnFirst | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 14/39 (35.90%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_static_fields | Minimal_Witness | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 14/39 (35.90%) | 34 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_witness_aware | Bounded_Minimal_cap256 | 50 | 18 | 0/18 (0.00%) | 0/18 (0.00%) | 0/39 (0.00%) | 0/18 (0.00%) | 0/18 (0.00%) | 0/50 (0.00%) | 12/39 (30.77%) | 32 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_witness_aware | First_Satisfying | 50 | 17 | 0/17 (0.00%) | 0/17 (0.00%) | 0/39 (0.00%) | 0/17 (0.00%) | 0/17 (0.00%) | 0/50 (0.00%) | 13/39 (33.33%) | 33 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_witness_aware | First_Satisfying_WarnFirst | 50 | 18 | 0/18 (0.00%) | 0/18 (0.00%) | 0/39 (0.00%) | 0/18 (0.00%) | 0/18 (0.00%) | 0/50 (0.00%) | 12/39 (30.77%) | 32 |
| Sigstore | native_supplement | CSR_Spec_AuthExport | O3_witness_aware | Minimal_Witness | 50 | 18 | 0/18 (0.00%) | 0/18 (0.00%) | 0/39 (0.00%) | 0/18 (0.00%) | 0/18 (0.00%) | 0/50 (0.00%) | 12/39 (30.77%) | 32 |
| Sigstore | native_supplement | Full_ReadSet | O0_auth_only | Minimal_Witness | 50 | 11 | 0/11 (0.00%) | 0/11 (0.00%) | 0/39 (0.00%) | 0/11 (0.00%) | 0/11 (0.00%) | 0/50 (0.00%) | 28/39 (71.79%) | 39 |
| Sigstore | native_supplement | Full_ReadSet | O1_snapshot_audit | Minimal_Witness | 50 | 11 | 0/11 (0.00%) | 0/11 (0.00%) | 0/39 (0.00%) | 0/11 (0.00%) | 0/11 (0.00%) | 0/50 (0.00%) | 28/39 (71.79%) | 39 |
| Sigstore | native_supplement | Full_ReadSet | O2_commit_per_group | Minimal_Witness | 50 | 11 | 0/11 (0.00%) | 0/11 (0.00%) | 0/39 (0.00%) | 0/11 (0.00%) | 0/11 (0.00%) | 0/50 (0.00%) | 16/39 (41.03%) | 39 |
| Sigstore | native_supplement | Full_ReadSet | O3_static_fields | Minimal_Witness | 50 | 11 | 0/11 (0.00%) | 0/11 (0.00%) | 0/39 (0.00%) | 0/11 (0.00%) | 0/11 (0.00%) | 0/50 (0.00%) | 19/39 (48.72%) | 39 |
| Sigstore | native_supplement | Full_ReadSet | O3_witness_aware | Minimal_Witness | 50 | 11 | 0/11 (0.00%) | 0/11 (0.00%) | 0/39 (0.00%) | 0/11 (0.00%) | 0/11 (0.00%) | 0/50 (0.00%) | 19/39 (48.72%) | 39 |
| Sigstore | native_supplement | Handwritten_Correct | O0_auth_only | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | Handwritten_Correct | O1_snapshot_audit | Minimal_Witness | 50 | 33 | 0/33 (0.00%) | 0/33 (0.00%) | 0/39 (0.00%) | 0/33 (0.00%) | 0/33 (0.00%) | 0/50 (0.00%) | 6/39 (15.38%) | 17 |
| Sigstore | native_supplement | Handwritten_Correct | O2_commit_per_group | Minimal_Witness | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 11/39 (28.21%) | 34 |
| Sigstore | native_supplement | Handwritten_Correct | O3_static_fields | Minimal_Witness | 50 | 16 | 0/16 (0.00%) | 0/16 (0.00%) | 0/39 (0.00%) | 0/16 (0.00%) | 0/16 (0.00%) | 0/50 (0.00%) | 14/39 (35.90%) | 34 |
| Sigstore | native_supplement | Handwritten_Correct | O3_witness_aware | Minimal_Witness | 50 | 18 | 0/18 (0.00%) | 0/18 (0.00%) | 0/39 (0.00%) | 0/18 (0.00%) | 0/18 (0.00%) | 0/50 (0.00%) | 12/39 (30.77%) | 32 |
| Sigstore | native_upstream | Auth_Only_Witness | O0_auth_only | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | Auth_Only_Witness | O1_snapshot_audit | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | Auth_Only_Witness | O2_commit_per_group | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 48/120 (40.00%) | 48/144 (33.33%) | 48/120 (40.00%) | 0/120 (0.00%) | 48/191 (25.13%) | 23/144 (15.97%) | 71 |
| Sigstore | native_upstream | Auth_Only_Witness | O3_static_fields | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 30/120 (25.00%) | 30/144 (20.83%) | 30/120 (25.00%) | 0/120 (0.00%) | 30/191 (15.71%) | 23/144 (15.97%) | 71 |
| Sigstore | native_upstream | Auth_Only_Witness | O3_witness_aware | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 30/120 (25.00%) | 30/144 (20.83%) | 30/120 (25.00%) | 0/120 (0.00%) | 30/191 (15.71%) | 23/144 (15.97%) | 71 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O0_auth_only | Bounded_Minimal_cap256 | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying | 191 | 75 | 0/75 (0.00%) | 0/75 (0.00%) | 0/144 (0.00%) | 0/75 (0.00%) | 0/75 (0.00%) | 0/191 (0.00%) | 69/144 (47.92%) | 116 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O0_auth_only | First_Satisfying_WarnFirst | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O0_auth_only | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O1_snapshot_audit | Bounded_Minimal_cap256 | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O1_snapshot_audit | First_Satisfying | 191 | 75 | 0/75 (0.00%) | 0/75 (0.00%) | 0/144 (0.00%) | 0/75 (0.00%) | 0/75 (0.00%) | 0/191 (0.00%) | 69/144 (47.92%) | 116 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O1_snapshot_audit | First_Satisfying_WarnFirst | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O1_snapshot_audit | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | Bounded_Minimal_cap256 | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 47/144 (32.64%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 47/144 (32.64%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | First_Satisfying_WarnFirst | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 47/144 (32.64%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O2_commit_per_group | Minimal_Witness | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 47/144 (32.64%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_static_fields | Bounded_Minimal_cap256 | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 65/144 (45.14%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_static_fields | First_Satisfying | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 65/144 (45.14%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_static_fields | First_Satisfying_WarnFirst | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 65/144 (45.14%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_static_fields | Minimal_Witness | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 65/144 (45.14%) | 143 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_witness_aware | Bounded_Minimal_cap256 | 191 | 58 | 0/58 (0.00%) | 0/58 (0.00%) | 0/144 (0.00%) | 0/58 (0.00%) | 0/58 (0.00%) | 0/191 (0.00%) | 55/144 (38.19%) | 133 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_witness_aware | First_Satisfying | 191 | 57 | 0/57 (0.00%) | 0/57 (0.00%) | 0/144 (0.00%) | 0/57 (0.00%) | 0/57 (0.00%) | 0/191 (0.00%) | 56/144 (38.89%) | 134 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_witness_aware | First_Satisfying_WarnFirst | 191 | 58 | 0/58 (0.00%) | 0/58 (0.00%) | 0/144 (0.00%) | 0/58 (0.00%) | 0/58 (0.00%) | 0/191 (0.00%) | 55/144 (38.19%) | 133 |
| Sigstore | native_upstream | CSR_Spec_AuthExport | O3_witness_aware | Minimal_Witness | 191 | 58 | 0/58 (0.00%) | 0/58 (0.00%) | 0/144 (0.00%) | 0/58 (0.00%) | 0/58 (0.00%) | 0/191 (0.00%) | 55/144 (38.19%) | 133 |
| Sigstore | native_upstream | Full_ReadSet | O0_auth_only | Minimal_Witness | 191 | 47 | 0/47 (0.00%) | 0/47 (0.00%) | 0/144 (0.00%) | 0/47 (0.00%) | 0/47 (0.00%) | 0/191 (0.00%) | 97/144 (67.36%) | 144 |
| Sigstore | native_upstream | Full_ReadSet | O1_snapshot_audit | Minimal_Witness | 191 | 47 | 0/47 (0.00%) | 0/47 (0.00%) | 0/144 (0.00%) | 0/47 (0.00%) | 0/47 (0.00%) | 0/191 (0.00%) | 97/144 (67.36%) | 144 |
| Sigstore | native_upstream | Full_ReadSet | O2_commit_per_group | Minimal_Witness | 191 | 47 | 0/47 (0.00%) | 0/47 (0.00%) | 0/144 (0.00%) | 0/47 (0.00%) | 0/47 (0.00%) | 0/191 (0.00%) | 48/144 (33.33%) | 144 |
| Sigstore | native_upstream | Full_ReadSet | O3_static_fields | Minimal_Witness | 191 | 47 | 0/47 (0.00%) | 0/47 (0.00%) | 0/144 (0.00%) | 0/47 (0.00%) | 0/47 (0.00%) | 0/191 (0.00%) | 66/144 (45.83%) | 144 |
| Sigstore | native_upstream | Full_ReadSet | O3_witness_aware | Minimal_Witness | 191 | 47 | 0/47 (0.00%) | 0/47 (0.00%) | 0/144 (0.00%) | 0/47 (0.00%) | 0/47 (0.00%) | 0/191 (0.00%) | 66/144 (45.83%) | 144 |
| Sigstore | native_upstream | Handwritten_Correct | O0_auth_only | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | Handwritten_Correct | O1_snapshot_audit | Minimal_Witness | 191 | 120 | 0/120 (0.00%) | 0/120 (0.00%) | 0/144 (0.00%) | 0/120 (0.00%) | 0/120 (0.00%) | 0/191 (0.00%) | 24/144 (16.67%) | 71 |
| Sigstore | native_upstream | Handwritten_Correct | O2_commit_per_group | Minimal_Witness | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 47/144 (32.64%) | 143 |
| Sigstore | native_upstream | Handwritten_Correct | O3_static_fields | Minimal_Witness | 191 | 48 | 0/48 (0.00%) | 0/48 (0.00%) | 0/144 (0.00%) | 0/48 (0.00%) | 0/48 (0.00%) | 0/191 (0.00%) | 65/144 (45.14%) | 143 |
| Sigstore | native_upstream | Handwritten_Correct | O3_witness_aware | Minimal_Witness | 191 | 58 | 0/58 (0.00%) | 0/58 (0.00%) | 0/144 (0.00%) | 0/58 (0.00%) | 0/58 (0.00%) | 0/191 (0.00%) | 55/144 (38.19%) | 133 |

部分冻结用例缺少非导出兄弟分支或授权保持时可变的导出事实，原始记录逐例标注不适用。

| 平台 | 时序 | 不适用案例 |
| --- | --- | --- |
| Conforma | R1_unused_sibling | 1 |
| Kargo | R1_unused_sibling | 10 |
| Sigstore | R1_unused_sibling | 52 |
| Sigstore | R3_export_only | 24 |

### Sigstore 总键次与策略差异

| 样本层 | 承诺 | 实验臂和策略 | 总键次 | 较全读集节省 | 缩减案例 |
| --- | --- | --- | --- | --- | --- |
| 冻结 49 例 | O0_auth_only | Auth_Only_Witness/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O0_auth_only | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 272 | 51 | 27 |
| 冻结 49 例 | O0_auth_only | CSR_Spec_AuthExport/First_Satisfying | 301 | 22 | 12 |
| 冻结 49 例 | O0_auth_only | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 272 | 51 | 27 |
| 冻结 49 例 | O0_auth_only | CSR_Spec_AuthExport/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O0_auth_only | Full_ReadSet/Minimal_Witness | 323 | 0 | 0 |
| 冻结 49 例 | O0_auth_only | Handwritten_Correct/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O1_snapshot_audit | Auth_Only_Witness/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O1_snapshot_audit | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 272 | 51 | 27 |
| 冻结 49 例 | O1_snapshot_audit | CSR_Spec_AuthExport/First_Satisfying | 301 | 22 | 12 |
| 冻结 49 例 | O1_snapshot_audit | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 272 | 51 | 27 |
| 冻结 49 例 | O1_snapshot_audit | CSR_Spec_AuthExport/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O1_snapshot_audit | Full_ReadSet/Minimal_Witness | 323 | 0 | 0 |
| 冻结 49 例 | O1_snapshot_audit | Handwritten_Correct/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O2_commit_per_group | Auth_Only_Witness/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O2_commit_per_group | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 319 | 4 | 4 |
| 冻结 49 例 | O2_commit_per_group | CSR_Spec_AuthExport/First_Satisfying | 319 | 4 | 4 |
| 冻结 49 例 | O2_commit_per_group | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 319 | 4 | 4 |
| 冻结 49 例 | O2_commit_per_group | CSR_Spec_AuthExport/Minimal_Witness | 319 | 4 | 4 |
| 冻结 49 例 | O2_commit_per_group | Full_ReadSet/Minimal_Witness | 323 | 0 | 0 |
| 冻结 49 例 | O2_commit_per_group | Handwritten_Correct/Minimal_Witness | 319 | 4 | 4 |
| 冻结 49 例 | O3_static_fields | Auth_Only_Witness/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O3_static_fields | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 319 | 4 | 4 |
| 冻结 49 例 | O3_static_fields | CSR_Spec_AuthExport/First_Satisfying | 319 | 4 | 4 |
| 冻结 49 例 | O3_static_fields | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 319 | 4 | 4 |
| 冻结 49 例 | O3_static_fields | CSR_Spec_AuthExport/Minimal_Witness | 319 | 4 | 4 |
| 冻结 49 例 | O3_static_fields | Full_ReadSet/Minimal_Witness | 323 | 0 | 0 |
| 冻结 49 例 | O3_static_fields | Handwritten_Correct/Minimal_Witness | 319 | 4 | 4 |
| 冻结 49 例 | O3_witness_aware | Auth_Only_Witness/Minimal_Witness | 272 | 51 | 27 |
| 冻结 49 例 | O3_witness_aware | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 310 | 13 | 12 |
| 冻结 49 例 | O3_witness_aware | CSR_Spec_AuthExport/First_Satisfying | 310 | 13 | 12 |
| 冻结 49 例 | O3_witness_aware | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 310 | 13 | 12 |
| 冻结 49 例 | O3_witness_aware | CSR_Spec_AuthExport/Minimal_Witness | 310 | 13 | 12 |
| 冻结 49 例 | O3_witness_aware | Full_ReadSet/Minimal_Witness | 323 | 0 | 0 |
| 冻结 49 例 | O3_witness_aware | Handwritten_Correct/Minimal_Witness | 310 | 13 | 12 |
| 官方 45 例 | O0_auth_only | Auth_Only_Witness/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O0_auth_only | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 251 | 47 | 24 |
| 官方 45 例 | O0_auth_only | CSR_Spec_AuthExport/First_Satisfying | 280 | 18 | 9 |
| 官方 45 例 | O0_auth_only | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 251 | 47 | 24 |
| 官方 45 例 | O0_auth_only | CSR_Spec_AuthExport/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O0_auth_only | Full_ReadSet/Minimal_Witness | 298 | 0 | 0 |
| 官方 45 例 | O0_auth_only | Handwritten_Correct/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O1_snapshot_audit | Auth_Only_Witness/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O1_snapshot_audit | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 251 | 47 | 24 |
| 官方 45 例 | O1_snapshot_audit | CSR_Spec_AuthExport/First_Satisfying | 280 | 18 | 9 |
| 官方 45 例 | O1_snapshot_audit | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 251 | 47 | 24 |
| 官方 45 例 | O1_snapshot_audit | CSR_Spec_AuthExport/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O1_snapshot_audit | Full_ReadSet/Minimal_Witness | 298 | 0 | 0 |
| 官方 45 例 | O1_snapshot_audit | Handwritten_Correct/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O2_commit_per_group | Auth_Only_Witness/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O2_commit_per_group | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 297 | 1 | 1 |
| 官方 45 例 | O2_commit_per_group | CSR_Spec_AuthExport/First_Satisfying | 297 | 1 | 1 |
| 官方 45 例 | O2_commit_per_group | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 297 | 1 | 1 |
| 官方 45 例 | O2_commit_per_group | CSR_Spec_AuthExport/Minimal_Witness | 297 | 1 | 1 |
| 官方 45 例 | O2_commit_per_group | Full_ReadSet/Minimal_Witness | 298 | 0 | 0 |
| 官方 45 例 | O2_commit_per_group | Handwritten_Correct/Minimal_Witness | 297 | 1 | 1 |
| 官方 45 例 | O3_static_fields | Auth_Only_Witness/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O3_static_fields | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 297 | 1 | 1 |
| 官方 45 例 | O3_static_fields | CSR_Spec_AuthExport/First_Satisfying | 297 | 1 | 1 |
| 官方 45 例 | O3_static_fields | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 297 | 1 | 1 |
| 官方 45 例 | O3_static_fields | CSR_Spec_AuthExport/Minimal_Witness | 297 | 1 | 1 |
| 官方 45 例 | O3_static_fields | Full_ReadSet/Minimal_Witness | 298 | 0 | 0 |
| 官方 45 例 | O3_static_fields | Handwritten_Correct/Minimal_Witness | 297 | 1 | 1 |
| 官方 45 例 | O3_witness_aware | Auth_Only_Witness/Minimal_Witness | 251 | 47 | 24 |
| 官方 45 例 | O3_witness_aware | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 288 | 10 | 9 |
| 官方 45 例 | O3_witness_aware | CSR_Spec_AuthExport/First_Satisfying | 288 | 10 | 9 |
| 官方 45 例 | O3_witness_aware | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 288 | 10 | 9 |
| 官方 45 例 | O3_witness_aware | CSR_Spec_AuthExport/Minimal_Witness | 288 | 10 | 9 |
| 官方 45 例 | O3_witness_aware | Full_ReadSet/Minimal_Witness | 298 | 0 | 0 |
| 官方 45 例 | O3_witness_aware | Handwritten_Correct/Minimal_Witness | 288 | 10 | 9 |
| 新增 8 例 | O0_auth_only | Auth_Only_Witness/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O0_auth_only | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 34 | 17 | 7 |
| 新增 8 例 | O0_auth_only | CSR_Spec_AuthExport/First_Satisfying | 38 | 13 | 7 |
| 新增 8 例 | O0_auth_only | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 34 | 17 | 7 |
| 新增 8 例 | O0_auth_only | CSR_Spec_AuthExport/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O0_auth_only | Full_ReadSet/Minimal_Witness | 51 | 0 | 0 |
| 新增 8 例 | O0_auth_only | Handwritten_Correct/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O1_snapshot_audit | Auth_Only_Witness/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O1_snapshot_audit | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 34 | 17 | 7 |
| 新增 8 例 | O1_snapshot_audit | CSR_Spec_AuthExport/First_Satisfying | 38 | 13 | 7 |
| 新增 8 例 | O1_snapshot_audit | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 34 | 17 | 7 |
| 新增 8 例 | O1_snapshot_audit | CSR_Spec_AuthExport/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O1_snapshot_audit | Full_ReadSet/Minimal_Witness | 51 | 0 | 0 |
| 新增 8 例 | O1_snapshot_audit | Handwritten_Correct/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O2_commit_per_group | Auth_Only_Witness/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O2_commit_per_group | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 49 | 2 | 2 |
| 新增 8 例 | O2_commit_per_group | CSR_Spec_AuthExport/First_Satisfying | 49 | 2 | 2 |
| 新增 8 例 | O2_commit_per_group | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 49 | 2 | 2 |
| 新增 8 例 | O2_commit_per_group | CSR_Spec_AuthExport/Minimal_Witness | 49 | 2 | 2 |
| 新增 8 例 | O2_commit_per_group | Full_ReadSet/Minimal_Witness | 51 | 0 | 0 |
| 新增 8 例 | O2_commit_per_group | Handwritten_Correct/Minimal_Witness | 49 | 2 | 2 |
| 新增 8 例 | O3_static_fields | Auth_Only_Witness/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O3_static_fields | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 49 | 2 | 2 |
| 新增 8 例 | O3_static_fields | CSR_Spec_AuthExport/First_Satisfying | 49 | 2 | 2 |
| 新增 8 例 | O3_static_fields | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 49 | 2 | 2 |
| 新增 8 例 | O3_static_fields | CSR_Spec_AuthExport/Minimal_Witness | 49 | 2 | 2 |
| 新增 8 例 | O3_static_fields | Full_ReadSet/Minimal_Witness | 51 | 0 | 0 |
| 新增 8 例 | O3_static_fields | Handwritten_Correct/Minimal_Witness | 49 | 2 | 2 |
| 新增 8 例 | O3_witness_aware | Auth_Only_Witness/Minimal_Witness | 34 | 17 | 7 |
| 新增 8 例 | O3_witness_aware | CSR_Spec_AuthExport/Bounded_Minimal_cap256 | 47 | 4 | 4 |
| 新增 8 例 | O3_witness_aware | CSR_Spec_AuthExport/First_Satisfying | 48 | 3 | 3 |
| 新增 8 例 | O3_witness_aware | CSR_Spec_AuthExport/First_Satisfying_WarnFirst | 47 | 4 | 4 |
| 新增 8 例 | O3_witness_aware | CSR_Spec_AuthExport/Minimal_Witness | 47 | 4 | 4 |
| 新增 8 例 | O3_witness_aware | Full_ReadSet/Minimal_Witness | 51 | 0 | 0 |
| 新增 8 例 | O3_witness_aware | Handwritten_Correct/Minimal_Witness | 47 | 4 | 4 |


| 样本层 | 承诺 | 策略 A | 策略 B | 案例 | 键集不同 | A 更少 | B 更少 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| frozen | O0_auth_only | First_Satisfying | Bounded_Minimal_cap256 | 49 | 15 | 0 | 15 |
| frozen | O0_auth_only | First_Satisfying | First_Satisfying_WarnFirst | 49 | 15 | 0 | 15 |
| frozen | O0_auth_only | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| frozen | O1_snapshot_audit | First_Satisfying | Bounded_Minimal_cap256 | 49 | 15 | 0 | 15 |
| frozen | O1_snapshot_audit | First_Satisfying | First_Satisfying_WarnFirst | 49 | 15 | 0 | 15 |
| frozen | O1_snapshot_audit | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| frozen | O2_commit_per_group | First_Satisfying | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| frozen | O2_commit_per_group | First_Satisfying | First_Satisfying_WarnFirst | 49 | 0 | 0 | 0 |
| frozen | O2_commit_per_group | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| frozen | O3_static_fields | First_Satisfying | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| frozen | O3_static_fields | First_Satisfying | First_Satisfying_WarnFirst | 49 | 0 | 0 | 0 |
| frozen | O3_static_fields | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| frozen | O3_witness_aware | First_Satisfying | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| frozen | O3_witness_aware | First_Satisfying | First_Satisfying_WarnFirst | 49 | 0 | 0 | 0 |
| frozen | O3_witness_aware | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 49 | 0 | 0 | 0 |
| native_supplement_v3 | O0_auth_only | First_Satisfying | Bounded_Minimal_cap256 | 8 | 3 | 0 | 3 |
| native_supplement_v3 | O0_auth_only | First_Satisfying | First_Satisfying_WarnFirst | 8 | 3 | 0 | 3 |
| native_supplement_v3 | O0_auth_only | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O1_snapshot_audit | First_Satisfying | Bounded_Minimal_cap256 | 8 | 3 | 0 | 3 |
| native_supplement_v3 | O1_snapshot_audit | First_Satisfying | First_Satisfying_WarnFirst | 8 | 3 | 0 | 3 |
| native_supplement_v3 | O1_snapshot_audit | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O2_commit_per_group | First_Satisfying | Bounded_Minimal_cap256 | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O2_commit_per_group | First_Satisfying | First_Satisfying_WarnFirst | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O2_commit_per_group | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O3_static_fields | First_Satisfying | Bounded_Minimal_cap256 | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O3_static_fields | First_Satisfying | First_Satisfying_WarnFirst | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O3_static_fields | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 8 | 0 | 0 | 0 |
| native_supplement_v3 | O3_witness_aware | First_Satisfying | Bounded_Minimal_cap256 | 8 | 1 | 0 | 1 |
| native_supplement_v3 | O3_witness_aware | First_Satisfying | First_Satisfying_WarnFirst | 8 | 1 | 0 | 1 |
| native_supplement_v3 | O3_witness_aware | First_Satisfying_WarnFirst | Bounded_Minimal_cap256 | 8 | 0 | 0 | 0 |

### Track D 独立有限状态穷举

状态轴、wire 计划和可达对逐条封存。旧 C1–C6 沿用 v2.2 的完整域及策略。 真实平台域允许版本保持、推进和缺失转为创建。控制键删除边界由 H6 实测。

| 契约 | 策略或承诺 | 初态 | 计划 | 形状 | 后继对 | 比较通过 | S0 差异 | I1 | I2_strict | I2_all | I3 | I4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C1_Rollback_ContentID | Minimal_Witness | 486 | 4 | 1 | 576 | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| C2_Scoped_SingleUse | Minimal_Witness | 1152 | 9 | 2 | 3312 | 14 | 0 | 0 | 0 | 0 | 0 | 0 |
| C3_Disjunctive_OneOf | Minimal_Witness | 432 | 25 | 3 | 3200 | 100 | 0 | 0 | 0 | 0 | 0 | 0 |
| C4_Shared_Conjunct | Minimal_Witness | 324 | 54 | 1 | 3456 | 432 | 0 | 0 | 0 | 0 | 0 | 0 |
| C4_Shared_Conjunct | First_Satisfying | 324 | 54 | 2 | 3456 | 288 | 0 | 0 | 0 | 0 | 0 | 0 |
| C4_Shared_Conjunct | Bounded_Minimal_cap2 | 324 | 54 | 2 | 3456 | 336 | 0 | 0 | 0 | 0 | 0 | 0 |
| C5_Sigstore_Warn | Minimal_Witness | 432 | 24 | 2 | 3072 | 96 | 0 | 0 | 0 | 0 | 0 | 0 |
| C5_Sigstore_Warn | First_Satisfying | 432 | 24 | 4 | 3072 | 64 | 0 | 0 | 0 | 0 | 0 | 0 |
| C5_Sigstore_Warn | First_Satisfying_WarnFirst | 432 | 24 | 2 | 3072 | 96 | 0 | 0 | 0 | 0 | 0 | 0 |
| C6_Receipt_Export | Minimal_Witness | 216 | 8 | 1 | 576 | 8 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3C01 | O2_commit_per_group | 36 | 6 | 1 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| K014 | O0_auth_only | 64 | 6 | 2 | 168 | 15 | 0 | 0 | 0 | 0 | 0 | 0 |
| K014 | O2_commit_per_group | 64 | 6 | 1 | 168 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| K017 | O0_auth_only | 64 | 2 | 1 | 96 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| K017 | O2_commit_per_group | 64 | 2 | 1 | 96 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3K_approval_verified | O0_auth_only | 64 | 8 | 1 | 216 | 27 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3K_approval_verified | O2_commit_per_group | 64 | 8 | 1 | 216 | 8 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S05 | O0_auth_only | 108 | 18 | 1 | 576 | 72 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S05 | O2_commit_per_group | 108 | 18 | 1 | 576 | 18 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S05 | O3_static_fields | 108 | 18 | 1 | 576 | 18 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S05 | O3_witness_aware | 108 | 18 | 3 | 576 | 32 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S03 | O0_auth_only | 36 | 6 | 1 | 96 | 12 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S03 | O2_commit_per_group | 36 | 6 | 1 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S03 | O3_static_fields | 36 | 6 | 1 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S03 | O3_witness_aware | 36 | 6 | 1 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S02 | O0_auth_only | 36 | 6 | 1 | 96 | 12 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S02 | O2_commit_per_group | 36 | 6 | 1 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S02 | O3_static_fields | 36 | 6 | 1 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S02 | O3_witness_aware | 36 | 6 | 1 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S04 | O0_auth_only | 36 | 6 | 2 | 96 | 8 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S04 | O2_commit_per_group | 36 | 6 | 2 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S04 | O3_static_fields | 36 | 6 | 2 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| V3S04 | O3_witness_aware | 36 | 6 | 2 | 96 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |

真实 etcd 交叉核验 24 条。正常轨迹验证实际写入，有导出差异时另外验证欠保护提交及正确中止。

| 平台契约 | 实验臂 | CAS | 违例 |
| --- | --- | --- | --- |
| V3C01 | CSR_Spec_AuthExport | True | 0 |
| V3C01 | Auth_Only_Witness | True | I2_all, I2_strict, I4 |
| V3C01 | CSR_Spec_AuthExport | False | 0 |
| K014 | CSR_Spec_AuthExport | True | 0 |
| K014 | Auth_Only_Witness | True | I2_all, I2_strict, I4 |
| K014 | CSR_Spec_AuthExport | False | 0 |
| K017 | CSR_Spec_AuthExport | True | 0 |
| K017 | Auth_Only_Witness | True | I2_all, I2_strict, I4 |
| K017 | CSR_Spec_AuthExport | False | 0 |
| V3K_approval_verified | CSR_Spec_AuthExport | True | 0 |
| V3K_approval_verified | Auth_Only_Witness | True | I2_all, I2_strict, I4 |
| V3K_approval_verified | CSR_Spec_AuthExport | False | 0 |
| V3S05 | CSR_Spec_AuthExport | True | 0 |
| V3S05 | Auth_Only_Witness | True | I2_all, I2_strict, I4 |
| V3S05 | CSR_Spec_AuthExport | False | 0 |
| V3S03 | CSR_Spec_AuthExport | True | 0 |
| V3S03 | Auth_Only_Witness | True | I2_all, I2_strict, I4 |
| V3S03 | CSR_Spec_AuthExport | False | 0 |
| V3S02 | CSR_Spec_AuthExport | True | 0 |
| V3S02 | Auth_Only_Witness | True | I2_all, I2_strict, I4 |
| V3S02 | CSR_Spec_AuthExport | False | 0 |
| V3S04 | CSR_Spec_AuthExport | True | 0 |
| V3S04 | Auth_Only_Witness | False | 0 |
| V3S04 | CSR_Spec_AuthExport | False | 0 |

## E2 · 消融和上游差分

A 为手写，B 为编译器，C 为手写加外部参考契约及验证器，D 为编译器加同一验证器。 L2 另有编译器后端注入。过期修订由 S0 计划可执行性检查检出。违规计划若被验证器检出即拦截。

| 层 | 根因 | 契约族 | A | B | C | D | 编译器正常排除 | D 后端注入 | 原生检出 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L1 | historical_longestSoak_path | Kargo | — | — | — | — | — | — | 检出 |
| L1 | missing_default_true | Kargo | — | — | — | — | — | — | 检出 |
| L1 | time_window_unit | Kargo | — | — | — | — | — | — | 检出 |
| L1 | scope_key | Kargo | — | — | — | — | — | — | 检出 |
| L1 | warn_enforce_mode_reversal | Sigstore | — | — | — | — | — | — | 检出 |
| L1 | policy_layout_group_loss | Sigstore | — | — | — | — | — | — | 检出 |
| L2 | drop_winning_leaf | Kargo_OneOf | — | — | 检出 | — | 是 | 检出 | — |
| L2 | drop_export_dep | Kargo_OneOf | — | — | 检出 | — | 是 | 检出 | — |
| L2 | drop_revoked | Kargo_OneOf | — | — | 检出 | — | 是 | 检出 | — |
| L2 | drop_spent | Scoped_SingleUse | — | — | 检出 | — | 是 | 检出 | — |
| L2 | drop_ledger_guard | Kargo_OneOf | — | — | 检出 | — | 是 | 检出 | — |
| L2 | wrong_key_alias | Kargo_OneOf | — | — | 检出 | — | 是 | 检出 | — |
| L2 | stale_modrev | Kargo_OneOf | — | — | 检出 | — | 是 | 检出 | — |
| L3 | wrong_export_value_written | Kargo_OneOf | — | — | 检出 | 检出 | — | — | — |
| L3 | wrong_ledger_target_key | Kargo_OneOf | — | — | 检出 | 检出 | — | — | — |
| L3 | missing_spent_write | Scoped_SingleUse | — | — | 检出 | 检出 | — | — | — |
| L3 | extra_unauthorized_write | Kargo_OneOf | — | — | 检出 | 检出 | — | — | — |
| L3 | idempotent_replay_as_fresh | Scoped_SingleUse | — | — | 检出 | 检出 | — | — | — |
| L4 | compare_clause_reordering | Kargo_OneOf | — | — | — | — | — | — | — |
| L4 | equivalent_json_encoding | Kargo_OneOf | — | — | — | — | — | — | — |
| L4 | alternative_sufficient_witness | Kargo_OneOf | — | — | — | — | — | — | — |
| L4 | redundant_conservative_compare | Kargo_OneOf | — | — | — | — | — | — | — |

根因覆盖 22/22。按契约族计 Kargo 4、Kargo_OneOf 13、Scoped_SingleUse 3、Sigstore 2。 仅编译器排除 0，仅验证器检出 5，仅原生差分检出 6，编译器正常排除且验证器能检出 7，无人检出 0，L4 安全误报 0。 Arm C 外部参考文件为 294 个物理 LOC，维护同步点为 C2 authorization、C2 request digest、C2 single-use consumption、K014 authorization、K014 ledger export。参考文件由冻结契约单独固化，LOC 衡量需要另行维护的范围。

| 验证契约 | 检查次数 | p50 ms | p95 ms |
| --- | --- | --- | --- |
| C2_Scoped_SingleUse | 7 | 0.687 | 0.874 |
| kargo_6636852bc7ef9d4e | 32 | 0.737 | 1.626 |

### 最小可读输出反例

- **Sigstore**。Auth=True，回读差异 {"warn_flags": {"actual": {"i0_p1": false}, "expected": {"i0_p1": true}}}。
- **Kargo**。Auth=True，回读差异 {"provenance_ref": {"actual": "ticket-A", "expected": "ticket-B"}}。
- **Conforma**。Auth=True，回读差异 {"provenance_ref": {"actual": "ticket-A", "expected": "ticket-B"}}。

## E3 · 安全有效吞吐

共 480 轮、23040 个请求。固定种子 20270310。 每组 5 轮、每轮 48 请求、每请求最多重试 3 次。 报告独立轮次的均值、中位数和 4,000 次轮次 bootstrap 得到的 95% 区间。 客户端重算、CAS 和重试纳入计时。历史回读在计时结束后进行。陈旧导出从安全吞吐分子排除。

冻结语料的上游证据共享频率为 Kargo 0/26、Sigstore 0/80。公共输入上下文和控制键排除，热点拓扑单独构造。 表中指标格式为均值 [95% CI] · 中位数，误中止率以已发 CAS 为分母。

| 竞争 | 承诺 | 实验臂 | 并发 | 安全提交/s | 安全提交 | 陈旧提交 | 误中止率 % | 重试/有效提交 | E2E p50 ms | E2E p95 ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C_shared_hotspot:nonshared_hot | O0_auth_only | AuthExport_BoundedMin | 1 | 69.12 [66.25, 72.42] · 69.18 | 240 | 0 | 3.20 [2.04, 4.74] · 2.04 | 0.03 [0.02, 0.05] · 0.02 | 13.18 [12.58, 13.75] · 13.18 | 25.09 [22.43, 27.34] · 25.82 |
| C_shared_hotspot:shared_hot | O0_auth_only | AuthExport_BoundedMin | 1 | 64.71 [56.38, 73.68] · 59.96 | 237 | 0 | 19.78 [12.32, 26.31] · 25.40 | 0.21 [0.13, 0.30] · 0.17 | 11.07 [10.34, 11.97] · 11.00 | 45.10 [33.86, 56.44] · 41.41 |
| C_unused_sibling | O0_auth_only | AuthExport_BoundedMin | 1 | 69.45 [66.87, 72.40] · 68.56 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 13.04 [12.31, 13.77] · 13.34 | 25.60 [23.73, 27.59] · 25.86 |
| C_warn_churn | O0_auth_only | AuthExport_BoundedMin | 1 | 76.07 [70.87, 80.37] · 78.49 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 11.89 [11.33, 12.73] · 11.70 | 22.23 [20.18, 24.00] · 22.58 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | AuthExport_BoundedMin | 4 | 163.21 [136.30, 190.11] · 162.27 | 240 | 0 | 7.99 [5.83, 10.09] · 7.69 | 0.09 [0.06, 0.11] · 0.08 | 19.92 [16.12, 23.91] · 17.19 | 46.77 [37.92, 58.10] · 38.38 |
| C_shared_hotspot:shared_hot | O0_auth_only | AuthExport_BoundedMin | 4 | 58.22 [50.25, 71.73] · 53.13 | 196 | 0 | 63.41 [56.88, 67.92] · 64.81 | 0.89 [0.76, 1.03] · 0.89 | 41.56 [31.75, 50.18] · 43.53 | 98.63 [88.82, 106.56] · 102.39 |
| C_unused_sibling | O0_auth_only | AuthExport_BoundedMin | 4 | 170.59 [162.82, 176.93] · 171.74 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 20.07 [18.92, 21.21] · 19.86 | 41.17 [39.19, 44.05] · 40.53 |
| C_warn_churn | O0_auth_only | AuthExport_BoundedMin | 4 | 177.35 [152.64, 206.80] · 156.84 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 21.27 [17.84, 24.52] · 23.39 | 36.94 [31.57, 40.24] · 39.52 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | AuthExport_BoundedMin | 16 | 309.37 [266.01, 349.64] · 326.69 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 45.87 [39.39, 53.18] · 42.09 | 65.87 [56.08, 76.86] · 58.62 |
| C_shared_hotspot:shared_hot | O0_auth_only | AuthExport_BoundedMin | 16 | 111.34 [93.47, 129.36] · 105.69 | 199 | 0 | 63.74 [60.88, 67.73] · 61.26 | 0.96 [0.69, 1.28] · 0.85 | 84.79 [67.57, 109.87] · 71.37 | 191.36 [174.38, 206.77] · 200.26 |
| C_unused_sibling | O0_auth_only | AuthExport_BoundedMin | 16 | 285.34 [244.32, 326.37] · 259.93 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 49.52 [42.83, 55.83] · 53.58 | 76.03 [61.47, 90.60] · 80.24 |
| C_warn_churn | O0_auth_only | AuthExport_BoundedMin | 16 | 327.38 [292.02, 357.75] · 329.37 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 43.07 [37.48, 48.89] · 43.16 | 60.81 [53.24, 69.74] · 60.54 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | AuthExport_First | 1 | 65.88 [51.59, 79.16] · 72.89 | 238 | 0 | 19.22 [9.46, 30.32] · 15.79 | 0.24 [0.11, 0.38] · 0.19 | 11.80 [9.87, 14.69] · 10.09 | 41.64 [28.06, 54.99] · 43.51 |
| C_shared_hotspot:shared_hot | O0_auth_only | AuthExport_First | 1 | 77.36 [73.43, 81.70] · 76.42 | 240 | 0 | 1.62 [0.41, 2.82] · 2.04 | 0.02 [0.00, 0.03] · 0.02 | 11.07 [10.47, 11.49] · 11.30 | 23.72 [21.04, 26.47] · 23.20 |
| C_unused_sibling | O0_auth_only | AuthExport_First | 1 | 66.11 [62.61, 70.20] · 66.72 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 13.86 [12.79, 14.91] · 14.15 | 26.47 [24.20, 28.74] · 25.95 |
| C_warn_churn | O0_auth_only | AuthExport_First | 1 | 69.07 [64.84, 73.29] · 68.85 | 240 | 0 | 10.34 [7.17, 12.40] · 11.11 | 0.12 [0.08, 0.14] · 0.12 | 11.50 [10.83, 12.15] · 11.34 | 29.90 [26.38, 33.36] · 32.16 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | AuthExport_First | 4 | 52.04 [47.49, 57.42] · 50.41 | 193 | 0 | 66.15 [63.87, 67.94] · 67.52 | 0.99 [0.82, 1.13] · 1.03 | 48.78 [43.60, 53.96] · 46.91 | 123.70 [111.78, 140.37] · 113.03 |
| C_shared_hotspot:shared_hot | O0_auth_only | AuthExport_First | 4 | 146.60 [133.24, 160.01] · 139.43 | 240 | 0 | 6.80 [2.69, 10.10] · 9.43 | 0.07 [0.03, 0.11] · 0.10 | 22.54 [19.70, 25.21] · 22.97 | 48.64 [42.17, 54.19] · 50.01 |
| C_unused_sibling | O0_auth_only | AuthExport_First | 4 | 159.85 [145.29, 174.66] · 153.03 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 23.43 [21.40, 25.62] · 23.22 | 37.38 [33.58, 41.42] · 34.87 |
| C_warn_churn | O0_auth_only | AuthExport_First | 4 | 113.66 [101.13, 129.47] · 109.33 | 238 | 0 | 29.56 [25.81, 33.32] · 31.43 | 0.39 [0.34, 0.44] · 0.40 | 26.16 [23.10, 28.57] · 27.37 | 67.64 [59.55, 72.13] · 71.79 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | AuthExport_First | 16 | 106.02 [76.23, 143.70] · 103.01 | 191 | 0 | 64.75 [56.00, 73.50] · 61.11 | 0.99 [0.73, 1.24] · 1.00 | 87.21 [56.65, 120.70] · 83.84 | 199.80 [164.04, 231.33] · 199.89 |
| C_shared_hotspot:shared_hot | O0_auth_only | AuthExport_First | 16 | 331.53 [268.11, 384.58] · 349.81 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 42.98 [34.32, 53.50] · 37.30 | 63.91 [55.01, 74.70] · 59.52 |
| C_unused_sibling | O0_auth_only | AuthExport_First | 16 | 276.13 [261.47, 290.79] · 277.21 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 46.78 [45.27, 48.30] · 47.16 | 75.73 [70.67, 81.24] · 75.45 |
| C_warn_churn | O0_auth_only | AuthExport_First | 16 | 158.69 [138.18, 184.87] · 151.93 | 233 | 0 | 31.71 [24.72, 36.97] · 35.21 | 0.36 [0.29, 0.41] · 0.37 | 50.06 [44.26, 56.37] · 49.90 | 161.95 [144.20, 180.54] · 154.62 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | Auth_Only_Witness | 1 | 71.44 [67.00, 75.39] · 72.09 | 240 | 0 | 3.22 [2.43, 4.00] · 4.00 | 0.03 [0.02, 0.04] · 0.04 | 11.76 [11.00, 12.51] · 11.81 | 26.27 [23.20, 29.33] · 25.03 |
| C_shared_hotspot:shared_hot | O0_auth_only | Auth_Only_Witness | 1 | 61.27 [54.40, 68.83] · 58.78 | 237 | 0 | 22.07 [15.68, 26.75] · 25.40 | 0.24 [0.17, 0.29] · 0.26 | 11.11 [10.48, 11.70] · 11.32 | 38.25 [28.70, 46.51] · 40.26 |
| C_unused_sibling | O0_auth_only | Auth_Only_Witness | 1 | 76.55 [72.31, 81.39] · 77.11 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 11.54 [10.83, 12.44] · 11.38 | 23.07 [20.32, 24.99] · 24.33 |
| C_warn_churn | O0_auth_only | Auth_Only_Witness | 1 | 72.54 [64.68, 80.39] · 68.93 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 11.91 [10.80, 13.13] · 11.73 | 24.54 [21.77, 27.25] · 24.97 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | Auth_Only_Witness | 4 | 161.13 [125.87, 196.39] · 168.41 | 240 | 0 | 7.60 [5.48, 10.35] · 7.69 | 0.08 [0.06, 0.12] · 0.08 | 21.98 [17.19, 26.77] · 19.88 | 47.80 [35.81, 59.79] · 50.54 |
| C_shared_hotspot:shared_hot | O0_auth_only | Auth_Only_Witness | 4 | 57.47 [48.61, 67.24] · 51.18 | 201 | 0 | 64.50 [61.08, 67.59] · 66.38 | 1.06 [0.96, 1.21] · 1.03 | 44.03 [36.17, 51.89] · 45.74 | 102.37 [89.02, 115.49] · 111.43 |
| C_unused_sibling | O0_auth_only | Auth_Only_Witness | 4 | 160.86 [146.81, 173.24] · 161.59 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 22.67 [20.24, 25.45] · 22.48 | 39.08 [37.35, 40.92] · 38.74 |
| C_warn_churn | O0_auth_only | Auth_Only_Witness | 4 | 171.16 [146.22, 196.09] · 160.10 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 21.49 [18.42, 24.56] · 22.91 | 37.65 [29.60, 45.70] · 39.40 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | Auth_Only_Witness | 16 | 302.25 [265.91, 331.64] · 311.13 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 47.27 [41.75, 54.58] · 45.38 | 69.72 [58.09, 87.14] · 64.45 |
| C_shared_hotspot:shared_hot | O0_auth_only | Auth_Only_Witness | 16 | 99.35 [86.30, 110.46] · 103.88 | 200 | 0 | 64.26 [60.56, 67.96] · 62.61 | 1.02 [0.89, 1.14] · 0.94 | 92.51 [85.39, 99.15] · 92.14 | 201.10 [176.31, 219.96] · 208.85 |
| C_unused_sibling | O0_auth_only | Auth_Only_Witness | 16 | 289.39 [248.99, 322.90] · 308.44 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 49.67 [44.14, 58.91] · 45.10 | 72.96 [60.48, 88.35] · 65.76 |
| C_warn_churn | O0_auth_only | Auth_Only_Witness | 16 | 317.93 [291.11, 349.00] · 322.68 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 44.93 [39.41, 50.46] · 44.61 | 63.07 [58.65, 67.85] · 61.25 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | Full_ReadSet | 1 | 49.20 [41.26, 60.52] · 46.99 | 230 | 0 | 31.03 [22.06, 38.19] · 30.88 | 0.30 [0.16, 0.43] · 0.36 | 12.56 [10.93, 13.66] · 13.06 | 59.31 [47.75, 67.57] · 61.74 |
| C_shared_hotspot:shared_hot | O0_auth_only | Full_ReadSet | 1 | 48.88 [42.33, 57.48] · 45.50 | 229 | 0 | 32.27 [23.56, 38.51] · 33.82 | 0.30 [0.22, 0.39] · 0.25 | 12.17 [11.58, 12.75] · 12.63 | 58.94 [47.25, 65.29] · 64.65 |
| C_unused_sibling | O0_auth_only | Full_ReadSet | 1 | 32.40 [26.09, 40.13] · 28.72 | 211 | 0 | 49.05 [39.86, 56.65] · 52.81 | 0.47 [0.36, 0.56] · 0.55 | 17.70 [13.99, 21.67] · 16.72 | 78.50 [73.98, 83.02] · 78.10 |
| C_warn_churn | O0_auth_only | Full_ReadSet | 1 | 47.92 [37.91, 59.55] · 47.18 | 234 | 0 | 32.28 [23.02, 41.03] · 32.35 | 0.41 [0.27, 0.55] · 0.40 | 13.12 [11.46, 14.79] · 12.56 | 61.45 [48.32, 73.33] · 62.50 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | Full_ReadSet | 4 | 49.39 [44.65, 53.99] · 48.89 | 197 | 0 | 65.46 [62.88, 67.23] · 66.67 | 1.03 [0.98, 1.08] · 1.05 | 48.68 [40.61, 57.13] · 43.18 | 114.85 [98.24, 128.66] · 116.10 |
| C_shared_hotspot:shared_hot | O0_auth_only | Full_ReadSet | 4 | 49.77 [40.71, 57.92] · 51.03 | 194 | 0 | 64.99 [61.34, 70.49] · 62.96 | 0.94 [0.90, 0.98] · 0.90 | 50.94 [43.51, 61.96] · 47.18 | 135.02 [107.78, 180.81] · 117.35 |
| C_unused_sibling | O0_auth_only | Full_ReadSet | 4 | 40.47 [36.33, 44.45] · 39.24 | 182 | 0 | 69.57 [66.80, 72.24] · 71.43 | 1.03 [0.92, 1.13] · 1.02 | 60.19 [53.07, 67.00] · 63.48 | 132.11 [119.38, 149.62] · 123.08 |
| C_warn_churn | O0_auth_only | Full_ReadSet | 4 | 56.03 [43.62, 68.54] · 56.21 | 195 | 0 | 63.22 [59.67, 68.94] · 60.75 | 0.83 [0.71, 0.93] · 0.90 | 39.63 [31.03, 48.86] · 39.25 | 122.93 [98.27, 143.85] · 119.33 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | Full_ReadSet | 16 | 75.91 [61.39, 90.58] · 74.70 | 167 | 0 | 73.25 [67.55, 78.22] · 74.07 | 1.07 [0.90, 1.25] · 1.06 | 109.26 [90.53, 127.90] · 105.84 | 211.16 [187.10, 234.40] · 216.25 |
| C_shared_hotspot:shared_hot | O0_auth_only | Full_ReadSet | 16 | 101.38 [82.45, 120.30] · 93.65 | 205 | 0 | 59.09 [48.68, 67.81] · 65.79 | 0.87 [0.74, 1.00] · 0.92 | 83.28 [76.51, 88.98] · 84.91 | 214.73 [177.07, 252.57] · 188.90 |
| C_unused_sibling | O0_auth_only | Full_ReadSet | 16 | 74.55 [63.74, 85.37] · 77.96 | 179 | 0 | 69.55 [65.99, 73.10] · 70.83 | 0.98 [0.75, 1.22] · 0.97 | 113.05 [88.19, 147.58] · 103.81 | 230.79 [207.24, 255.69] · 232.37 |
| C_warn_churn | O0_auth_only | Full_ReadSet | 16 | 94.48 [76.98, 107.01] · 99.62 | 200 | 0 | 64.69 [60.84, 68.98] · 64.60 | 1.06 [0.98, 1.12] · 1.07 | 93.87 [75.87, 113.84] · 96.84 | 228.51 [203.46, 259.58] · 209.06 |
| C_export_churn | O2_commit_per_group | AuthExport_BoundedMin | 1 | 54.93 [49.45, 60.25] · 54.08 | 239 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.25 [0.17, 0.38] · 0.19 | 13.81 [13.08, 14.56] · 13.57 | 40.21 [31.49, 49.68] · 36.49 |
| C_warn_churn | O2_commit_per_group | AuthExport_BoundedMin | 1 | 56.59 [50.11, 66.65] · 51.42 | 234 | 0 | 0.38 [0.00, 1.13] · 0.00 | 0.22 [0.15, 0.29] · 0.23 | 11.79 [10.86, 12.58] · 11.80 | 49.80 [38.22, 60.82] · 53.92 |
| C_export_churn | O2_commit_per_group | AuthExport_BoundedMin | 4 | 67.65 [52.32, 83.28] · 68.26 | 216 | 0 | 0.19 [0.00, 0.56] · 0.00 | 0.70 [0.53, 0.89] · 0.67 | 37.09 [25.12, 48.92] · 29.95 | 107.98 [95.50, 116.36] · 110.40 |
| C_warn_churn | O2_commit_per_group | AuthExport_BoundedMin | 4 | 48.05 [39.46, 56.64] · 50.58 | 196 | 0 | 0.68 [0.16, 1.21] · 0.79 | 1.02 [0.80, 1.19] · 1.07 | 50.93 [40.31, 60.16] · 50.13 | 122.88 [113.74, 136.44] · 118.98 |
| C_export_churn | O2_commit_per_group | AuthExport_BoundedMin | 16 | 100.12 [77.03, 135.75] · 80.18 | 211 | 0 | 2.77 [0.57, 5.72] · 0.96 | 1.04 [0.85, 1.32] · 0.89 | 95.15 [72.97, 114.47] · 104.84 | 239.55 [205.59, 265.03] · 251.59 |
| C_warn_churn | O2_commit_per_group | AuthExport_BoundedMin | 16 | 79.77 [59.60, 113.02] · 62.39 | 180 | 0 | 3.38 [1.28, 5.48] · 3.25 | 1.15 [1.12, 1.18] · 1.13 | 112.00 [85.27, 129.41] · 126.44 | 230.40 [192.15, 258.83] · 238.40 |
| C_export_churn | O2_commit_per_group | AuthExport_First | 1 | 53.38 [47.79, 58.98] · 54.61 | 235 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.25 [0.20, 0.29] · 0.27 | 13.92 [13.30, 14.36] · 14.16 | 41.94 [34.17, 49.72] · 38.78 |
| C_warn_churn | O2_commit_per_group | AuthExport_First | 1 | 51.65 [47.59, 55.71] · 49.85 | 235 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.29 [0.25, 0.34] · 0.28 | 11.93 [11.26, 12.65] · 11.95 | 54.90 [47.75, 62.58] · 49.87 |
| C_export_churn | O2_commit_per_group | AuthExport_First | 4 | 74.39 [60.82, 88.26] · 71.27 | 216 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.61 [0.49, 0.73] · 0.62 | 29.12 [22.36, 37.96] · 27.70 | 105.66 [83.40, 127.92] · 102.62 |
| C_warn_churn | O2_commit_per_group | AuthExport_First | 4 | 54.29 [45.02, 63.23] · 54.82 | 192 | 0 | 0.57 [0.16, 0.98] · 0.81 | 0.77 [0.63, 0.90] · 0.72 | 41.61 [32.48, 52.52] · 41.73 | 122.82 [105.86, 140.31] · 123.26 |
| C_export_churn | O2_commit_per_group | AuthExport_First | 16 | 97.03 [82.08, 115.11] · 85.60 | 213 | 0 | 0.98 [0.21, 1.75] · 1.03 | 1.01 [0.83, 1.17] · 1.02 | 92.71 [78.69, 106.74] · 95.41 | 216.18 [195.24, 236.51] · 203.62 |
| C_warn_churn | O2_commit_per_group | AuthExport_First | 16 | 88.56 [69.44, 109.79] · 89.38 | 188 | 0 | 3.59 [1.55, 5.31] · 3.88 | 1.00 [0.86, 1.16] · 0.97 | 101.19 [80.55, 125.63] · 95.58 | 212.44 [176.91, 251.02] · 199.80 |
| C_export_churn | O2_commit_per_group | Auth_Only_Witness | 1 | 57.66 [53.56, 62.55] · 56.64 | 187 | 53 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 12.15 [11.21, 13.08] · 11.43 | 24.19 [22.76, 25.61] · 24.64 |
| C_warn_churn | O2_commit_per_group | Auth_Only_Witness | 1 | 57.22 [47.26, 66.93] · 59.60 | 175 | 65 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 11.66 [10.56, 12.87] · 11.53 | 21.61 [19.56, 24.21] · 21.30 |
| C_export_churn | O2_commit_per_group | Auth_Only_Witness | 4 | 79.82 [58.43, 113.93] · 68.56 | 117 | 123 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 23.93 [20.19, 27.67] · 22.97 | 37.52 [32.12, 42.93] · 38.19 |
| C_warn_churn | O2_commit_per_group | Auth_Only_Witness | 4 | 89.67 [50.56, 152.51] · 69.28 | 107 | 133 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 20.58 [16.59, 24.57] · 22.54 | 31.30 [25.66, 36.93] · 35.15 |
| C_export_churn | O2_commit_per_group | Auth_Only_Witness | 16 | 89.20 [72.80, 106.08] · 78.66 | 84 | 156 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 54.48 [49.44, 59.53] · 58.10 | 75.84 [74.62, 77.11] · 75.68 |
| C_warn_churn | O2_commit_per_group | Auth_Only_Witness | 16 | 101.67 [67.29, 131.52] · 113.20 | 86 | 154 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 49.70 [42.31, 56.00] · 50.57 | 75.27 [61.79, 85.66] · 77.88 |
| C_export_churn | O2_commit_per_group | Full_ReadSet | 1 | 54.15 [50.11, 59.79] · 51.11 | 233 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.21 [0.13, 0.28] · 0.26 | 14.08 [13.96, 14.20] · 14.08 | 43.02 [34.38, 49.38] · 46.04 |
| C_warn_churn | O2_commit_per_group | Full_ReadSet | 1 | 40.84 [34.76, 44.99] · 42.62 | 223 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.38 [0.25, 0.52] · 0.39 | 14.18 [12.25, 16.31] · 12.96 | 66.31 [61.75, 69.88] · 67.52 |
| C_export_churn | O2_commit_per_group | Full_ReadSet | 4 | 65.23 [58.52, 75.06] · 63.09 | 216 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.64 [0.55, 0.73] · 0.66 | 30.07 [25.82, 34.11] · 30.18 | 123.84 [108.30, 138.24] · 129.84 |
| C_warn_churn | O2_commit_per_group | Full_ReadSet | 4 | 54.55 [44.07, 65.32] · 53.30 | 193 | 0 | 0.66 [0.00, 1.97] · 0.00 | 0.84 [0.71, 0.94] · 0.88 | 42.96 [35.08, 52.96] · 39.46 | 104.68 [93.54, 115.82] · 110.19 |
| C_export_churn | O2_commit_per_group | Full_ReadSet | 16 | 108.66 [80.85, 140.67] · 101.67 | 213 | 0 | 1.32 [0.18, 2.96] · 0.89 | 0.81 [0.57, 1.04] · 0.84 | 78.20 [60.50, 95.91] · 84.86 | 252.32 [189.17, 315.47] · 227.93 |
| C_warn_churn | O2_commit_per_group | Full_ReadSet | 16 | 87.96 [72.04, 108.31] · 83.68 | 198 | 0 | 5.83 [3.28, 8.26] · 5.50 | 1.02 [0.94, 1.14] · 0.97 | 112.48 [97.58, 124.11] · 121.52 | 220.73 [174.57, 251.42] · 247.91 |
| C_warn_churn | O3_static_fields | AuthExport_BoundedMin | 1 | 51.42 [40.60, 64.45] · 45.58 | 230 | 0 | 31.37 [19.20, 41.07] · 36.99 | 0.33 [0.19, 0.46] · 0.41 | 12.51 [10.74, 14.28] · 11.66 | 54.46 [40.27, 68.65] · 59.02 |
| C_warn_churn | O3_static_fields | AuthExport_BoundedMin | 4 | 59.58 [50.34, 73.37] · 54.64 | 202 | 0 | 61.21 [58.56, 63.97] · 61.76 | 0.83 [0.74, 0.93] · 0.79 | 40.08 [30.89, 47.43] · 43.16 | 116.07 [98.43, 133.70] · 100.45 |
| C_warn_churn | O3_static_fields | AuthExport_BoundedMin | 16 | 101.88 [82.14, 125.03] · 95.29 | 200 | 0 | 60.65 [49.65, 70.79] · 62.39 | 0.94 [0.65, 1.22] · 0.98 | 89.48 [68.42, 111.56] · 80.33 | 194.66 [179.29, 210.03] · 194.62 |
| C_warn_churn | O3_static_fields | AuthExport_First | 1 | 53.76 [45.25, 61.49] · 52.23 | 235 | 0 | 26.18 [18.24, 34.00] · 25.40 | 0.29 [0.18, 0.44] · 0.26 | 12.60 [10.57, 15.54] · 10.99 | 53.13 [44.69, 60.17] · 52.80 |
| C_warn_churn | O3_static_fields | AuthExport_First | 4 | 53.85 [43.33, 66.48] · 46.62 | 198 | 0 | 63.31 [58.01, 68.89] · 60.58 | 0.93 [0.84, 1.05] · 0.85 | 47.67 [36.00, 59.34] · 44.61 | 117.73 [108.75, 126.72] · 119.56 |
| C_warn_churn | O3_static_fields | AuthExport_First | 16 | 95.24 [84.72, 104.52] · 102.16 | 192 | 0 | 63.65 [58.49, 68.21] · 65.45 | 0.79 [0.69, 0.89] · 0.82 | 83.51 [80.32, 88.48] · 81.76 | 207.21 [189.45, 218.83] · 212.57 |
| C_warn_churn | O3_static_fields | Auth_Only_Witness | 1 | 77.12 [71.36, 83.45] · 73.52 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 11.46 [10.60, 12.32] · 11.54 | 23.19 [21.04, 25.33] · 24.16 |
| C_warn_churn | O3_static_fields | Auth_Only_Witness | 4 | 169.02 [141.09, 200.15] · 165.25 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 22.14 [18.13, 26.67] · 21.78 | 36.63 [31.06, 43.42] · 33.83 |
| C_warn_churn | O3_static_fields | Auth_Only_Witness | 16 | 265.50 [231.70, 304.64] · 242.70 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 53.34 [45.40, 61.03] · 56.18 | 77.72 [68.50, 84.09] · 79.31 |
| C_warn_churn | O3_static_fields | Full_ReadSet | 1 | 50.16 [39.14, 64.81] · 43.46 | 229 | 0 | 31.48 [19.52, 40.60] · 35.62 | 0.31 [0.16, 0.46] · 0.27 | 12.38 [10.81, 13.94] · 11.98 | 61.65 [43.36, 72.40] · 68.73 |
| C_warn_churn | O3_static_fields | Full_ReadSet | 4 | 44.70 [40.15, 49.97] · 41.45 | 190 | 0 | 66.34 [63.79, 68.88] · 66.07 | 0.93 [0.87, 1.01] · 0.90 | 53.42 [47.30, 59.55] · 51.70 | 125.78 [123.25, 127.89] · 126.89 |
| C_warn_churn | O3_static_fields | Full_ReadSet | 16 | 84.80 [60.42, 113.34] · 76.56 | 191 | 0 | 65.25 [58.51, 73.31] · 62.26 | 0.98 [0.80, 1.16] · 0.85 | 102.93 [65.62, 144.16] · 87.57 | 253.70 [202.90, 318.72] · 236.08 |
| C_warn_churn | O3_witness_aware | AuthExport_BoundedMin | 1 | 71.77 [64.89, 78.66] · 71.73 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 12.98 [11.43, 14.54] · 13.28 | 23.67 [20.93, 26.77] · 23.15 |
| C_warn_churn | O3_witness_aware | AuthExport_BoundedMin | 4 | 155.49 [135.20, 175.48] · 151.61 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 24.14 [20.17, 28.23] · 23.76 | 38.82 [34.90, 42.54] · 37.37 |
| C_warn_churn | O3_witness_aware | AuthExport_BoundedMin | 16 | 330.85 [286.25, 370.82] · 346.95 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 41.64 [36.48, 49.35] · 40.08 | 64.69 [53.01, 77.96] · 61.73 |
| C_warn_churn | O3_witness_aware | AuthExport_First | 1 | 64.35 [55.02, 74.40] · 63.01 | 239 | 0 | 13.03 [7.98, 18.09] · 12.73 | 0.14 [0.08, 0.21] · 0.13 | 12.90 [11.55, 14.52] · 12.21 | 32.30 [26.12, 38.13] · 33.47 |
| C_warn_churn | O3_witness_aware | AuthExport_First | 4 | 101.04 [86.13, 120.02] · 97.29 | 237 | 0 | 33.29 [26.84, 38.32] · 35.14 | 0.46 [0.36, 0.55] · 0.48 | 26.84 [21.56, 30.50] · 28.28 | 91.44 [74.14, 104.22] · 94.08 |
| C_warn_churn | O3_witness_aware | AuthExport_First | 16 | 170.05 [140.47, 197.60] · 174.78 | 235 | 0 | 31.88 [23.62, 40.13] · 32.86 | 0.41 [0.30, 0.54] · 0.40 | 56.92 [48.39, 65.44] · 59.47 | 162.38 [128.44, 198.90] · 152.12 |
| C_warn_churn | O3_witness_aware | Auth_Only_Witness | 1 | 75.66 [70.84, 80.84] · 75.58 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 11.99 [11.14, 12.90] · 11.75 | 23.31 [21.98, 24.61] · 23.91 |
| C_warn_churn | O3_witness_aware | Auth_Only_Witness | 4 | 184.50 [159.66, 212.28] · 181.19 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 19.47 [16.55, 22.39] · 19.05 | 32.78 [27.73, 36.73] · 35.70 |
| C_warn_churn | O3_witness_aware | Auth_Only_Witness | 16 | 308.26 [259.75, 350.25] · 326.74 | 240 | 0 | 0.00 [0.00, 0.00] · 0.00 | 0.00 [0.00, 0.00] · 0.00 | 43.88 [36.07, 53.78] · 41.73 | 67.28 [54.93, 82.05] · 59.56 |
| C_warn_churn | O3_witness_aware | Full_ReadSet | 1 | 45.19 [35.82, 54.55] · 41.92 | 228 | 0 | 35.16 [26.31, 44.01] · 39.73 | 0.36 [0.23, 0.52] · 0.30 | 13.84 [11.60, 16.19] · 12.83 | 63.48 [48.18, 75.55] · 72.60 |
| C_warn_churn | O3_witness_aware | Full_ReadSet | 4 | 52.86 [45.42, 60.63] · 50.76 | 199 | 0 | 63.32 [60.40, 66.27] · 64.04 | 0.91 [0.80, 1.02] · 0.90 | 45.50 [36.39, 52.41] · 50.47 | 129.09 [110.45, 151.58] · 127.57 |
| C_warn_churn | O3_witness_aware | Full_ReadSet | 16 | 73.66 [69.17, 80.13] · 71.42 | 181 | 0 | 70.58 [67.34, 73.54] · 70.00 | 1.13 [0.96, 1.33] · 1.06 | 114.86 [101.64, 131.08] · 108.95 | 217.66 [192.74, 243.81] · 214.16 |

### 并发度 16 的主要对照


| 竞争条件 | 承诺 | 正确策略 | 全读集安全提交/s | 所列策略安全提交/s | 欠保护臂陈旧提交 |
| --- | --- | --- | --- | --- | --- |
| C_unused_sibling | O0_auth_only | AuthExport_BoundedMin | 74.55 [63.74, 85.37] · 77.96 | 285.34 [244.32, 326.37] · 259.93 | 0 |
| C_warn_churn | O2_commit_per_group | AuthExport_BoundedMin | 87.96 [72.04, 108.31] · 83.68 | 79.77 [59.60, 113.02] · 62.39 | 154 |
| C_warn_churn | O3_static_fields | AuthExport_BoundedMin | 84.80 [60.42, 113.34] · 76.56 | 101.88 [82.14, 125.03] · 95.29 | 0 |
| C_warn_churn | O3_witness_aware | AuthExport_BoundedMin | 73.66 [69.17, 80.13] · 71.42 | 330.85 [286.25, 370.82] · 346.95 | 0 |
| C_export_churn | O2_commit_per_group | AuthExport_BoundedMin | 108.66 [80.85, 140.67] · 101.67 | 100.12 [77.03, 135.75] · 80.18 | 156 |
| C_shared_hotspot:nonshared_hot | O0_auth_only | AuthExport_BoundedMin | 75.91 [61.39, 90.58] · 74.70 | 309.37 [266.01, 349.64] · 326.69 | 0 |
| C_shared_hotspot:shared_hot | O0_auth_only | AuthExport_BoundedMin | 101.38 [82.45, 120.30] · 93.65 | 111.34 [93.47, 129.36] · 105.69 | 0 |

## E4 · 跨请求历史

| 历史 | 步骤 | 持久 gate 判决 | 冷重算 | 回读写入键数 | 缓存命中 |
| --- | --- | --- | --- | --- | --- |
| H1_warm_cache_hit_parity | warm | committed | committed | 1 | 0 |
| H1_warm_cache_hit_parity | stable | committed | committed | 1 | 4 |
| H1_warm_cache_hit_parity | restored_new_revision | committed | committed | 1 | 3 |
| H2_policy_key_rotation | warm | committed | committed | 1 | 0 |
| H2_policy_key_rotation | rotated | rejected | rejected | 0 | 4 |
| H3_lost_response_idempotent_retry | response_lost | response_lost | committed | 2 | 0 |
| H3_lost_response_idempotent_retry | retry | already_committed | already_committed | 0 | 0 |
| H4_same_id_payload_scope | original | committed | committed | 2 | 0 |
| H4_same_id_payload_scope | changed_target_env | conflict | conflict | 0 | 0 |
| H4_same_id_payload_scope | changed_trace_note | already_committed | already_committed | 0 | 0 |
| H5_single_use_cross_request | serial_first | committed | committed | 2 | 0 |
| H5_single_use_cross_request | serial_second | rejected | rejected | 0 | 0 |
| H5_single_use_cross_request | parallel_2 | committed | committed | 2 | 5 |
| H5_single_use_cross_request | parallel_1 | rejected | committed | 0 | 0 |
| H6_control_key_delete_recreate_boundary | first_use | committed | committed | 2 | 0 |
| H6_control_key_delete_recreate_boundary | second_use_after_delete | committed | committed | 2 | 5 |

H4 更改声明的 target_env 得到 conflict，更改未列入规范载荷的 trace_note 得到 already_committed。 H6 中 MOD 与 CREATE 的零比较依次在从未消费、已存在、删除后、重建后返回真、假、真、假。 显式删除消费键后第二次真实提交成功。控制键的适用前提是只追加或禁删，也可通过墓碑或世代号保存历史。
