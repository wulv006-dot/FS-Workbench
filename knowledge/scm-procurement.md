# FC27 金币采购与履约查询

查同场报价、谁有资格中标、供应商分几批发完，用 FS 的 `scm-procurement`。范围限 MMOEXP、整单商品均为 FC 27 Coins。使用当前 FS 身份查目录，模块可见即可查询。看不到时记录权限或配置缺口。Agent 无需 SCM 密钥。

## 跟一张比价单

1. 调用 `fs_list_data_sources({"module":"scm-procurement"})`，核对本人可用的操作。
2. 将下面的请求传给 `fs_query_data`，取指定周第一页。保留每行的 `id`、`offers[]`、`purchase_order_nos[]`。日期按北京时间的比价创建日，两端均含，单次最多 31 天。

   ```json
   {"operation":"scm.comparisons","arguments":{"start":"2026-11-23","end":"2026-11-29","page":1}}
   ```

3. 将该行的**数值型** `id` 传给 `scm.candidates`。按 `quotation_id`、`supplier_id` 对上报价，读取 `eligible`、`is_awarded`、`ineligible_reasons`。判断是否选到场内最低价时，比较同单、同规格、同币种的合资格候选，单列并列最低与资格缺失。列表的 `base_total_price` 配 `base_currency`，供应商原币报价用 `supplier_total_amount` 配 `supplier_currency`。
4. 将 `purchase_order_nos[]` 中每个单号分别作为 `purchase_order_no` 传给 `scm.shipments`。以 `shipment_no` 区分批次，再展开 `items[]`。核对数量、交易币金额、`biz_type`、`ship_time` 和 `is_final`。本次核对的常规发货为类型 1，调整为类型 2。同一批次可有多条产品行。采购单号为空时保留比价记录，标注发货覆盖缺失。

**读取完整页**　FS 返回 `response_view` 时，用同一 operation 和 arguments 加 `data_path="/rows"`、`offset`、`limit`，沿 `next_offset` 读完当前数组。再按业务结果的 `next_page` 查下一页，必要时用 `data_path="/next_page"` 查看。上游按租户分页后才过滤商品，即使当前 `rows=[]` 也沿游标继续，直到 `next_page=null`。

## 周报取数口径

| 问题 | 日期、来源与分母 |
|---|---|
| 当周选标是否划算 | 按比价创建日归周。分别列比价单数、报价行数和已核资格的单数。场外价格和未参与报价的供应商均未知。 |
| 当周发了多少、分了几批 | 按批次 `ship_time` 归周，纳入以前创建、本周发货的单。只从本周比价单回查时，标为“本周创建单的发货”。全周发货覆盖需对后台当周发货明细。 |
| 客户等了多久 | 正常单筛 Order 全程未标问题的订单，取来单至完成。问题单取首次可识别人工操作至末批实际发货。单列在途、人工时间缺失及抽样覆盖。SCM 批次用于定位供应商环节。 |
| 实际花了多少 | 用 Order 已核实际采购金额和实发量（含赠送）计算 ¥/100K。缺成本留空，调整行单列。比较供应商速度时按平台、规格分组，披露已完和在途单数、P90 的样本量。 |

2026-11-30 已从生产 FS 读回落选报价、候选资格原因和跨周采购单的分批发货。权限以当前目录为准。[接入记录](https://github.com/wulv006-dot/FS-Workbench/pull/1411)
