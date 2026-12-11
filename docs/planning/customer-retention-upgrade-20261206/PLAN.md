本文是 12/06–12/07 的施工记录，现行规则见 [`fc.marketing.retention-email`](../../../knowledge/customer-tracking/RETENTION-EMAIL.md)。

## 活动群发工作流

1. 吴律确定主题、目标人群、优惠和发送时间。
2. 在 FS「客户维护专区 → 规则与设置 → 活动群发」预览并冻结符合条件的名单。按现有拉黑和频控规则过滤后，用一次性 `CAMP-YYYYMMDD-slug` 标签导入 Mamba。用手工导入时启用「覆盖导入」「叠加标签」，关闭「设置为订阅」。
3. 给邮件里的活动落地链接加活动账提供的 `utm_source=mamba&utm_medium=email&utm_campaign=<tag>`。测试邮件里核对跳转后的标签。
4. 在 Mamba 选择对应标签，沿现有审批流程确认后发送。
5. 记录实际发送时间、Mamba 活动 ID 和实发人数。复盘前从同一活动补录送达、打开、点击、退订、退信的去重人数。Mamba 提供按链接的去重点击人数时一并录入。实发满 7 天、14 天按标签分别查看 Mamba 点击与点击率、GA4 会话与购买收入，以及 FS 名单内的订单数、销售额和同单毛利。GA4 按北京时间自然日，FS 按实发时刻。未满期、数据覆盖不足和毛利缺失在页面单独标明。Mamba 回执显示最近一次回填的累计值，详见[后台取数说明](../../agents/backend-access.md#campaign-review)。
