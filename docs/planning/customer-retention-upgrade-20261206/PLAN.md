本文是 12/06–12/07 的施工记录，现行规则见 [`fc.marketing.retention-email`](../../../knowledge/customer-tracking/RETENTION-EMAIL.md)。

## 活动群发工作流

1. 吴律确定主题、目标人群、优惠和发送时间。优先选北京时间 21:00 至次日 05:00，按主要受众所在时区避开当地凌晨。
2. 在 FS「客户维护专区 → 活动群发」预览并冻结符合条件的名单。按现有拉黑和频控规则过滤后，用一次性 `CAMP-YYYYMMDD-slug` 标签导入 Mamba。手工导入时启用「覆盖导入」「叠加标签」，关闭「设置为订阅」。Mamba 标签值最多 20 个字符。长活动标签用完整名称创建独立手动标签，保留与 FS 活动账一致的标识。
3. 新建 Mamba 草稿时逐项确认显示名和发件邮箱，勿复制旧活动设置。已购老客默认用 `MMOEXP <service@mmoexp.com>`。外部导入名单或全站冷库大群发可用 `MMOEXP <affiliate@mmoexp.com>` 隔离发件信誉。两类活动的显示名均为 `MMOEXP`，省去 Team 字样，以免收件人误以为发件人是假冒品牌。
4. 给活动落地链接加活动账提供的 `utm_source=mamba&utm_medium=email&utm_campaign=<tag>`，用测试邮件核对跳转后的标签。自定义 HTML 正文的退订链接使用 `{Unsubscribe}`。Mamba Preview 测试信会保留该占位符。核对对应受众标签，沿现有审批流程确认后发送。
5. 在 FS 登记实际发送时间、Mamba 活动 ID 和实发人数。Mamba Open API 不提供活动汇总报告。发后约 24 小时、满 7 天和满 14 天复盘前各打开同一活动报告，在「补录 Mamba 回执」录入累计送达、去重打开、去重点击、退订及退信人数。报告提供分链接点击时，录入各链接的点击人数。投诉单独核对，FS 当前可录入的五项指标见[后台取数说明](../../agents/backend-access.md#campaign-review)。
6. 满 7 天、14 天按活动标签查看 Mamba 点击与点击率、GA4 会话与购买收入，以及 FS 名单内的订单数、销售额和同单毛利。GA4 按北京时间自然日，FS 按实发时刻。Mamba 显示最近一次补录的累计快照。页面单独标明未满期、数据覆盖不足和毛利缺失。
