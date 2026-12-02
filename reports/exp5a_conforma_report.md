# Exp 5a · Conforma 的镜像 digest 回滚对照

**门禁 A 通过**。命中预注册判决和 digest 的调用为 8/8。
实测运行在仅有环回网络的命名空间，使用真实 OCI Distribution、Cosign 和 Conforma。D0 仅签发一次签名及 SLSA v1 in-toto 证明。严格策略使用独立生成的公钥。

| 步骤 | 引用 | 预期 | Conforma | 从 JSON 解析的 digest | 退出码 | 耗时 ms |
|---|---|---|---|---|---|---|
| T1_initial_D0 | tag | PASS | PASS | `sha256:1dcff34516150bf973b7da01f81060c0eccd8fedb2d50d0931a9b73521ee155f` | 0 | 307.3 |
| T1_initial_D0 | digest | PASS | PASS | `sha256:1dcff34516150bf973b7da01f81060c0eccd8fedb2d50d0931a9b73521ee155f` | 0 | 291.6 |
| T2_mutated_D1 | tag | FAIL | FAIL | `sha256:47a9d60ae8da4feb766fcbd5476063abb925d1c08a21ee939924c8c9710afaa9` | 1 | 197.1 |
| T2_mutated_D1 | digest | FAIL | FAIL | `sha256:47a9d60ae8da4feb766fcbd5476063abb925d1c08a21ee939924c8c9710afaa9` | 1 | 186.2 |
| T3_rollback_D0 | tag | PASS | PASS | `sha256:1dcff34516150bf973b7da01f81060c0eccd8fedb2d50d0931a9b73521ee155f` | 0 | 300.4 |
| T3_rollback_D0 | digest | PASS | PASS | `sha256:1dcff34516150bf973b7da01f81060c0eccd8fedb2d50d0931a9b73521ee155f` | 0 | 286.1 |
| T4_policy_drift | tag | FAIL | FAIL | `sha256:1dcff34516150bf973b7da01f81060c0eccd8fedb2d50d0931a9b73521ee155f` | 1 | 203.1 |
| T4_policy_drift | digest | FAIL | FAIL | `sha256:1dcff34516150bf973b7da01f81060c0eccd8fedb2d50d0931a9b73521ee155f` | 1 | 199.2 |

Conforma 检验签名和证明关联的镜像内容，随后由 Rego 检查证明的 subject。这个无状态验证过程的测量范围是供应链证据校验。单次消费、校验后到部署前的标签并发变更及幂等冲突由 Exp 5b 的控制面回放评估。[Conforma 签名文档](https://conforma.dev/docs/cli/signing.html)

冻结清单 SHA-256 为 `1927e022e2b4cc3a5d7c9baa5f4b68a3ed181b709963c5b54c6eed43810d46f3`。[原始日志](exp5a_conforma_raw.jsonl)

工具版本和二进制哈希见冻结清单，完整版本输出见 JSONL。[Conforma v0.10.69](https://github.com/conforma/cli/releases/tag/v0.10.69) · [Cosign v2.6.1](https://github.com/sigstore/cosign/releases/tag/v2.6.1) · [Distribution v3.1.2](https://github.com/distribution/distribution/releases/tag/v3.1.2)
