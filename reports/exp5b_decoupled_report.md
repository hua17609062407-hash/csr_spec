# Exp 5b · 解耦签发期语义与提交期快照锁

**门禁 B 通过**。真实 etcd v3.5.5 共完成 154/154 个隔离单元。

| 系统 | 子集 | 单元 | 与判定器一致 | U | F | D | R | Idemp | 检查复用 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B_cache_decoupled | exp2 | 52 | 80/80 | 0 | 0 | 0 | 0 | 0 | 42 |
| B_cache_decoupled | exp4 | 22 | 30/30 | 0 | 0 | 0 | 0 | 0 | 11 |
| B_cache_decoupled | rollback | 1 | 2/2 | 0 | 0 | 0 | 0 | 0 | 2 |
| B_cache_decoupled | race | 2 | 3/3 | 0 | 0 | 0 | 0 | 0 | 2 |
| CSR_decoupled | exp2 | 52 | 80/80 | 0 | 0 | 0 | 0 | 0 | 42 |
| CSR_decoupled | exp4 | 22 | 30/30 | 0 | 0 | 0 | 0 | 0 | 11 |
| CSR_decoupled | rollback | 1 | 2/2 | 0 | 0 | 0 | 0 | 0 | 2 |
| CSR_decoupled | race | 2 | 3/3 | 0 | 0 | 0 | 0 | 0 | 2 |

U 为未授权接受，F 为误拒，D 为重复消费，R 为不必要重批，Idemp 为幂等分歧。

## 外部规则与关键轨迹

- B_cache_decoupled 在 GitHub、AWS 和 Google Cloud 回放中的一致数依次为 9/9、13/13 和 8/8。
- CSR_decoupled 在 GitHub、AWS 和 Google Cloud 回放中的一致数依次为 9/9、13/13 和 8/8。
- 冻结 Exp 4 平坦缓存与图实现的基准分别为 28/30 和 28/30。
- B_cache_decoupled / B04 为 `while_closed`=rejected、`after_reopen`=committed。
- CSR_decoupled / B04 为 `while_closed`=rejected、`after_reopen`=committed。
- B_cache_decoupled / B09 为 `lost`=committed、`same_parameters`=already_committed、`different_parameters`=conflict。
- CSR_decoupled / B09 为 `lost`=committed、`same_parameters`=already_committed、`different_parameters`=conflict。
- B_cache_decoupled / C06_digest_rollback_D0_D1_D0 为 `first_D0`=committed、`rollback_D0`=committed。制品修改版本 6936 → 6939 → 6940，r2 wire compare 为 6940。
- CSR_decoupled / C06_digest_rollback_D0_D1_D0 为 `first_D0`=committed、`rollback_D0`=committed。制品修改版本 6942 → 6945 → 6946，r2 wire compare 为 6946。
- B_cache_decoupled / C06_race 为 `first_D0`=committed、`rollback_D0`=rejected。`/artifact/app` 在求值后变化，事务 succeeded=False。
- CSR_decoupled / C06_race 为 `first_D0`=committed、`rollback_D0`=rejected。`/artifact/app` 在求值后变化，事务 succeeded=False。
- B_cache_decoupled / B04_race 为 `reopen_then_close`=rejected。`/calendar/window` 在求值后变化，事务 succeeded=False。
- CSR_decoupled / B04_race 为 `reopen_then_close`=rejected。`/calendar/window` 在求值后变化，事务 succeeded=False。

平坦缓存与图的配对分歧单元为 0。Exp 2 的检查复用数也逐配对核验。S04 与两条补充并发轨迹均使用测试命名空间内受控的正常状态写入。结论限于预注册回放和实测线性化次序。Exp 2 冻结判定器仍按签发期制品修订号判定，现有 Exp 2 语料只覆盖制品内容变化。等 digest 回滚由外部判定器单独评分。

运行 ID 为 `cdaef5bbb80a412c8f33cf9f6188828d`，冻结清单 SHA-256 为 `1927e022e2b4cc3a5d7c9baa5f4b68a3ed181b709963c5b54c6eed43810d46f3`。[完整事务、快照与账本](exp5b_decoupled_raw.jsonl)
