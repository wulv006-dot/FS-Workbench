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
