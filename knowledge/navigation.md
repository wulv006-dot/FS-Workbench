# MMOEXP 业务知识导航

用这页为一个业务问题选出处。Agent 从主题下的原文开始，Hermes 从本人本次任务可见的知识目录按所列 ID 取正文。引用实际读到的条目 ID 和修订。若用导航中的原文引述，注明导航版本和引述的原始段落；目录只列出、正文未能读取的来源，标明待核。涉及订单、报价或执行结果时，通过已授权的只读入口核对当时记录。

## FC 金币定价与经营复盘

**先定位要解释的那一次。** 从计划修订或原操作查平台、写入协议及生效时间。同一平台可能经历多个版本。只有平台名称、双 20 旧链接、采集故障或一张报价截图时，可以查原计划；缺少定位条件时，向提问人要能定位该笔的操作号，或平台、日期和大致时间。[按计划选择合同](../docs/agents/fc-pricing.md#pricing-contracts)

| 业务问题 | 去哪里查，如何使用 |
|---|---|
| 这笔使用哪份定价合同？ | 写入协议为 `fc27_curve_v6` 时，从 `fc.pricing.constraints` 与 `fc.pricing.v3` 读当时适用的 V6.1 修订。优惠窗按该修订的业务时区和完整日期取，具体天数以原条文为准。[V6.1 优惠窗口](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#三日平均优惠与午夜归档) |
| 复核一笔旧标量写价，或材料里写着“双 20”？ | 先确认原操作为旧标量，再查对应日期的规则。`fc.reporting.business` 说明新旧合同的适用范围。[旧标量合同](../docs/planning/fc-three-platform-20261110/CONTRACT.md) · [双 20 原文](../docs/planning/fc-pricing-v3-20261026/DUAL20-NO-BUDGET-CHANGE.md) |
| 怎样判断价格真的写成功？ | 核原操作与同商品的写后读回。V6.1 对照本次 Admin 成功回执与 MMOEXP 主站完整价表；旧标量对照本次 Order 成功回执与 Admin 同商品单位价。缺回执或读回不全时，说明还缺哪项。[两种协议的写入核验](../docs/agents/business-knowledge.md#implementation-and-verification) |
| 周报、月报怎样复盘跨版本的改价效果？ | 同一报告范围内分别核实每段的计划修订和写入协议，按实际生效点分段，用 `fc.reporting.business` 确定适用阶段，用 `fc.reporting.data` 核对实际价格窗口、同单采购毛利与成本覆盖。比较期间、平台、量段和已覆盖订单，列明未能归属或核实的部分。[定价效果判断](reporting/fc27-monthly/BUSINESS.md#定价效果判断) · [取数和计算](reporting/fc27-monthly/DATA.md#定价效果取数与计算) |

### 写入核验原文

> FC 改价按原协议确认。`fc27_curve_v6` 使用本次 Admin 成功回执与 MMOEXP 主站完整价表读回。旧标量使用本次 Order 成功回执与 Admin 同商品单位价读回。公开页和地区展示可按需独立验证。超时或没有明确成功回执时沿原 ID 核对，保留身份、原回执、CAS 和幂等保护。

[原文段落](../docs/agents/business-knowledge.md#implementation-and-verification)

旧案例可以说明当时如何排查。要判断本期采用什么规则，应回到目标操作的协议与修订；当期的成本、售价、订单量及效果从业务接口取。[报告与历史版本](reporting/fc27-monthly/README.md#事实有效期与冲突取舍)
