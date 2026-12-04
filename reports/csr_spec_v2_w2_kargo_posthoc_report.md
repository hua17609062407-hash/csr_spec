# Week 2 Kargo · 事后字段诊断

**Pass 1 仍为 STOP，首次成绩和证据保持封存。** 事后回放使用同一原生真值、同一核心和同一份契约。
唯一改动是从上游 JSON 的 `status.verifiedIn.<stage>.longestSoak` 读取已完成的浸泡时长。

Pass 1 报告把三次误拒和两条持续浸泡用例合并描述。逐键复核表明，三次误拒的实际原因是字段名读取错误。它与冻结 DSL 缺少持续浸泡的时间差及 max 运算是两件事。

| 用例 | 原始投影 | 修正后的时长（ns） | 修正后判决 |
|---|---|---|---|
| K010 | 0 | 3600000000000 | Correct Allow |
| K012 | 0 | 7200000000000、7200000000000 | Correct Allow |
| K026 | 0 | 7200000000000 | Correct Allow |

| 六桶 | Pass 1 官方 | Pass 1 补充 | 事后官方 | 事后补充 |
|---|---:|---:|---:|---:|
| Correct Allow | 4 | 3 | 7 | 3 |
| Correct Reject | 11 | 3 | 11 | 3 |
| False Allow | 0 | 0 | 0 | 0 |
| False Reject | 3 | 0 | 0 | 0 |
| Unexpressible / Abstain | 0 | 2 | 0 | 2 |
| Native Undetermined | 0 | 0 | 0 | 0 |

事后回放正确 24/26，真实 etcd 竞态及全读集对照通过 3/3。两个持续浸泡用例依旧弃权。新结果仅作诊断，不替换首次盲测决策。

Pass 1 生成了 11 个独立 JSON 契约，物理行数为 11，因为采用紧凑序列化。同一内容统一以两空格展开为 1126 行，两种行数均提供以免将压缩格式误作工程复杂度。

原生字段定义见[固定提交的 Go 结构体](https://github.com/akuity/kargo/blob/0928db6df1cff61f25b50ccf76fac530a67f3d9f/api/v1alpha1/freight_types.go#L302-L311)。
事后 JSONL SHA-256 为 `c292bc930da1c375bfa405e9adff1c733717093bbd63fc907238836bea9703c9`。
