# FC27 SBC 工具现役源码基线（2026-12-11）

吴律 2026-12-11 同意把 187 `/opt/fc27-sbc-tool` 现役源码纳入仓库，作为"SBC 改用 8001 数据库按 set_id 维护"的施工基线。之后的改动都基于本目录，不再用 `security-20261015/source` 的旧副本。

## 内容

`source/` 下 12 个文件按原字节从 187 复制，SHA-256 与线上逐个一致（2026-12-11 16:30 前后核对）：

| 文件 | SHA-256 |
|---|---|
| webapp.py | 7f20fb7d3d3d5b8a1af770530c9ecefb83a59fe7e08c34dcf314dc23eb8a4963 |
| auto_flow.py | adff8ababda2a544230eee64a9508b6ea75c043917a67d937fece92df0e65619 |
| fetch_futgg.py | ab7fd79b203cac47c5694055dd1ed02943dc278d06b36037e763ae6e7828f787 |
| fetch_sbc.py | 314642bc01ee10b897b96c308c2391cbe338c123bc1930e6f709e1ba236b4056 |
| repricer.py | 96be26bb24dc099ff3f63d44ed8b479e5e4e45d8c4d700eb87eeae7f9366b458 |
| pricing.py | 88893d9509d82e980fca5c81391afb612b798138667db3725dcd05cfa15c2034 |
| uploader.py | f761d3b7bec0eee21cf4d5554d331678c9d383143b430e257c74be985f026245 |
| workbook.py | 6286f9f8fedf7a5e99b766c2276348f25e4b2bc514702d04fd29041d755ad3a4 |
| sbc_index.py | 1be718ff05d21ed3ada42f7450ae45eef57c1936dca3b5834be9c4b054e393f9 |
| watermark.py | 5684cd42e33534635c3463c773211eb832fa3ef48d2c6622b4fead6d28a586bd |
| iconfix.py | d8da7a66c9b7391ff5092b7989c8cb28c6c81d338205655b2ffc7049fb417d70 |
| requirements.txt | ecc2c16a5b88cd5b67b9caebebad9c2249be7cac37d54796696dcd6198e1e3f1 |

**不入库**：`admin_client.py`（含 Admin 签名常量；现役 SHA `4fd818cd…1ea02`，即 [tag-index 修复](../tag-index-20261108/README.md) 后版本）、`output/`、`cache/`、会话、`*.bak*`、`maintenance/` 备份目录。测试用假 Admin 客户端代替。

服务：`fc27-sbc-tool.service`，`/opt/python39/bin/python3 -u /opt/fc27-sbc-tool/webapp.py 8793`，服务器本地时间为北京时间。

## 12/11 核实的现状

- 自动流水线每天 02:25 跑一次（① 采集 SBC → ② 采集 Packs → ③ 上架 → ④ 拉后台现价 → ⑤ 水印 → ⑥ 取每金币价 → ⑦ 填金币 → ⑧ 改价），自动下架同样每天 02:25。
- ① 名义上走 fut.gg，但 187 直连 fut.gg 一直返回 403，日志显示每次都回退到 FUTGenie 网页解析。set_id 再按**名字**去 8001 数据站 `/api/sbc` 配；futbin 对照表因 Cloudflare 只剩旧缓存。
- ⑦ 填金币按**归一化标题**匹配 Admin 模型，没用 set_id。数据站里同名多期很常见（Marquee Matchups 13 期、3x 79+ Upgrade 4 期）。
- 同一时刻（16:09）比较 27 期在售 SBC：数据站与 FUTGenie 的 set_id、名称 27/27 一致；截止时间一致（数据站为 UTC 无时区字符串）；数据站金币价中位数比 FUTGenie 低约 9%。

## 已定的改造口径

见 [本轮计划](../../../docs/planning/fc27-sbc-db-sync-20261211/PLAN.md)。

## 采集来源与并跑

- `sbc_source` 默认 `legacy`。流水线和手动采集继续使用 fut.gg → FUTGenie 的结果，数据站只向 `output/sbc_source_shadow.jsonl` 追加对比。每次 SBC 采集先调用数据站的异步采集入口，沿用 5 秒等待。
- `db` 采集按 `set_id` 取未过期且主机金币价高于门槛的期次。主机和 PC 分别取 `ps_price`、`pc_price`，PC 金币价在导入表单列作为参考。现有期次保留原分类，新期次按奖励版本与挑战类型判断，待确认的分类查 FUTGenie。图标沿用 FUTGenie 卡图和占位图。
- 数据站失败、空列表、无合格期次、分类无法确认或最新 `updated_at` 超过 `sbc_db_max_age_hours`（默认 3 小时）时，切回既有采集链路并记录原因。切源和加成修改由人工在并跑验收后操作。
- 并跑报告每期一行，包含 `observed_at_utc`、`set_id`、`presence`、`legacy`、`db`、`legacy_over_db`。两侧各记录名称、主机和 PC 金币价、UTC 截止时间及分类 ID。比值为旧源除以数据站。单边缺失或来源没有提供对应币价时记录 `null`。

## 模型与调度

上架和填金币先匹配模型 `set_id`。同名的新一期在身份唯一、原期次已离开本轮导入表且原模型仍在售时沿用该模型。换期回执保存在 `output/sbc_set_id_receipts.json`，确认包括 Admin 扩展属性读回和按模型保存的金币数读回。出现 `unknown` 时停止本轮，下一次核对同一模型与原操作。自动下架按 `time_left` 的 UTC 时间点判断，日志显示北京时间。已绑定模型的截止缺失或数据站快照过旧时保留，未绑定的模型和 Packs 沿用标题检查。

默认北京时间 02:30 起每 4 小时运行一轮。两项自动化使用 `schedule_anchor` 和 `schedule_interval_hours`，各自保留启用开关，每个时段各记一次。自动下架保留原 90 分钟窗口，采集改价启用时等本时段流水线成功后执行。旧文件中的 02:25、01:00 迁移到 02:30，有其他自定义采集时间时沿用为锚点。历史运行记录按原开始时间归入时段，旧默认定时回执继承到同日首轮。

## 离线验证

分类夹具仅保留 12 月 11 日 16:09 对比中数据站的公开 SBC 字段，以及同批现役导入表的 27 个期次分类。测试使用假 Admin 和数据站响应，覆盖来源选择、对比、导入表、写后读回与下架。

```powershell
python -m pip install -r releases/fc-sbc/live-baseline-20261211/source/requirements.txt
python -m unittest discover -s releases/fc-sbc/live-baseline-20261211/tests
```
