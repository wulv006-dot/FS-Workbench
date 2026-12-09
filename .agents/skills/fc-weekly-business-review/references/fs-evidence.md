# 取数入口与对账

## 先核现役入口

- 按[发起人授权](https://github.com/wulv006-dot/FS-Workbench/blob/main/docs/agents/backend-access.md#read-routing)（本地 `docs/agents/backend-access.md`）查目录和只读服务。管理者从已授权本地环境经管理者 SSH 通道调用服务。成员用本人连接器的 `fs_list_data_sources()` 和 `module` 查可见操作，再用 `fs_query_data` 执行。身份不明、通道不可用或接口拒绝时报告阻塞。两种入口均以当期目录核参数、路由、方法、维度、缓存及权限。Git 文档、历史链接、旧 JSON 和网页静态资产可帮助定位。当前数据范围和字段以实查返回为准。
- 首选 `unified-business` 模块的 `business.fc_project_review`，按当前 schema 给游戏 `profile`、北京时间起止日。目录提供 `view=same-order` 时，用现场接受的近三完整日范围取同单成本与覆盖。若子范围请求被拒绝，改读实际可用的默认视图或原生同单来源，保留范围差异。当前后台看板入口是 `/dashboard/modules/sports/fc-project-review/`，范围请求从目录确认。核 Admin 首屏或今日截至实付用 `business.summary`，需要原生区间时先核当前 `business.catalog` 所需快照。FC26 与 FC27 分别取数，尤其赛季交接时。
- 渠道附加证据读 `channel-effects` 的 `channels.facts`，有同单实际成本需求时看 `channels.profit`。全营销范围优先查 `marketing.range` 返回的 Ads 账号、系列、来源和覆盖。若目录中的 `campaigns.ads`、`campaigns.ga4`、`campaigns.gsc` 限定活动范围，就只作为活动子样本。素材资格、真实转化动作、首次采集时点和落地页查询仍须找当前可用的原生证据。
- 客户及原单看 `user-analytics` 的 `users.catalog`、`users.summary`、`orders.live`、`orders.customer`，按同会话当前的 private 权限取必要明细。精确邮箱只经已允许的 JSON 请求体输入。获准开展实际跟进时，先复核客户、最新实付及过去联系记录。具备许可的现有固定 ES、原生客户及交付归档可按原来源合同补足。
- 202 或 pending 按原参数、快照或游标接续。大响应的 `data_path`、`next_offset` 是展示层下钻，记录源端续页和覆盖；完整显示不意味着源业务完整。详情查不到、过期或权限拒绝时，记录实际受影响范围，按原权限使用其他可取事实。按源已验证的单次窗口切分详情，跨窗在去重后聚合。
- 按需读取[FC 复盘取数与方法](https://github.com/wulv006-dot/FS-Workbench/blob/main/knowledge/reporting/fc27-monthly/README.md)（本地 `knowledge/reporting/fc27-monthly/README.md`）、[报告呈现规则](https://github.com/wulv006-dot/FS-Workbench/blob/main/docs/planning/fc27-daily-teaching-20261024/REPORT-RULES.md)（本地 `docs/planning/fc27-daily-teaching-20261024/REPORT-RULES.md`），或已获准的 `knowledge.index`、`knowledge.read`。核批次变更时读现役合同和真正运行入口。

## 每条指标给独立证据

| 指标 | 主证据 | 汇总与缺失 |
|---|---|---|
| 销售、订单、客户与客单 | Admin 原生同范围付款 USD、计数和网站 | 订单按站点+原单号去重，人数用可验证的身份。订单客单=付款销售÷付款订单；每客均额另用客户分母。固定 ES 总额与实时 Admin 总盘有口径或刷新差异时各自对账。 |
| 采购毛利 | Order 同范围发货统计的发货人民币销售及采购 | 毛利=发货人民币销售−采购；比率为同源合计毛利÷同源合计销售。逐单只在收入和成本完整关联时核已覆盖子集。观察净利还需同范围费用与退款依据。 |
| 品类、平台、优惠与数量档 | 整单原生商品目录、同单 ES 及有效 Admin 价格证明 | 整单按现行归属合同只计一次，未知保留。金币大小单取真实购买 K，非赠送后的总交付 K，低于 1000K 与 1000K 及以上分列。优惠为同单优惠 USD 总额÷同一批优惠前 USD 总额。 |
| 渠道、组合与归因 | ES/后台订单渠道、Google Ads 归因、GA4 事件、GSC 搜索 | 先核渠道链接覆盖、未知、冲突、国家与页面口径。订单归因、广告互动日、GA4 事件日和 GSC 属性日各自对齐。任何未知都保留在其自身分母。 |
| 定价、成本与竞品 | 已确认写入并读回的生效时段、同平台订单及购买量、同口径有效成本和实际竞品价 | 比较标价、赠送、实付、实交 K 与成本时保留单位和覆盖。竞品公开价可供对照，定价方案还需有效成本、真实竞品和原执行合同。 |

每窗留来源、查询范围、日期轴、时区、单位、过滤状态、修订、获取时间、字段覆盖与页完整性。金额精确到源的最小单位再汇总。按来源独立对账，地理、客户、商品和渠道等边际切面不得相加；要判断组合使用真实同单连接。数据不足时显式表现未知，历史事实与本轮观察分开。
