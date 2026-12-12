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

## 12/11 历史基线

- 自动流水线每天 02:25 跑一次（① 采集 SBC → ② 采集 Packs → ③ 上架 → ④ 拉后台现价 → ⑤ 水印 → ⑥ 取每金币价 → ⑦ 填金币 → ⑧ 改价），自动下架同样每天 02:25。
- ① 名义上走 fut.gg，但 187 直连 fut.gg 一直返回 403，日志显示每次都回退到 FUTGenie 网页解析。set_id 再按**名字**去 8001 数据站 `/api/sbc` 配；futbin 对照表因 Cloudflare 只剩旧缓存。
- ⑦ 填金币按**归一化标题**匹配 Admin 模型，没用 set_id。数据站里同名多期很常见（Marquee Matchups 13 期、3x 79+ Upgrade 4 期）。
- 同一时刻（16:09）比较 27 期在售 SBC：数据站与 FUTGenie 的 set_id、名称 27/27 一致；截止时间一致（数据站为 UTC 无时区字符串）；数据站金币价中位数比 FUTGenie 低约 9%。

## 已定的改造口径

见 [本轮计划](../../../docs/planning/fc27-sbc-db-sync-20261211/PLAN.md)。

## 采集来源与并跑

- `sbc_source` 默认 `db`，已保存的设置优先。发布时只切换这个字段，保留原加成、开关、保护名单、定时和回执。保留 `legacy` 备用源与并跑对比选项。使用 8001 的期次及截止时间，空列表、过旧、不可用或分类不能确认时回退原采集链路，记录实际来源。Packs 仍走 FUTGenie。
- PS / Xbox 使用 ps_price，PC 使用 pc_price，缺失单列。仍按主机价高于门槛、未过期筛选，新建模型沿用原必填初始价。所有已上架 SBC（包括 Icons）的售价与折扣由 Admin 管理。手动上架默认读取自动维护的 SBC 系数、SBC 固定费用和 Packs 系数，在上架页修改仅用于本次。Packs 在售价使用另外保存的默认系数或单品覆盖值，单价按金币数 × 平台每金币价 × 系数计算到美分，保留原折扣。
- 普通 Packs 的手动和定时改价都排除原 Bundle 服务 `/opt/fc27-pack-bundles/data/config.json` 中绑定的商品 ID，提交前重新检查。Bundle 页直接使用原 `/dashboard/fc27-bundles-api/api/` 接口保存设置和球员、核对版本、试算及提交，保留原调度、权限和回执。试算显式指定 `dry_run=true`。任务受理不代表已写入。SBC 服务只读绑定及 Admin 在售状态，不保存第二份 Bundle 配置。
- Bundle 删除仅针对已有绑定且全站模板全部绑定明确停售的组合包。确认后重查商品 ID、游戏、类目、站点、平台、名称和停售状态。使用原 Bundle 配置版本保存其余组合包并读回核对，保留 Admin 商品、历史回执及原有定价设置。
- 默认每 4 小时随自动维护核对在售 SBC。打开页面读取最近 4 小时内的 `output/sbc_overview.json`，无报告、报告超时或人工点击立即核对时刷新。仅读取页面不追加监控历史。
- 维护总览按期次匹配。价格监控读取 MMOEXP 266 的平台行，检查缺行、重复、无效或低于平台参考金币折算值的售价。缺挑战成本或参考价单列。自然轮只保留一份本地 `output/sbc_monitor.json`，分模型、期次及平台记录本次价格第一次出现的时点及挑战成本。成本变化、售价至少 4 小时未变提示复核。此提示不证明 Admin 脚本故障或实际亏损。
- 新上架球员奖励按 8001 的 EA 资源 ID、版本与评分校验唯一球员。复用 187 现役球员服务的成品卡与合成模块，不复制凭据。缺素材、版本不符或模块不可用时沿用原图源。手动上传优先，预览不写 Admin，已有在售图不批量替换。
- 并跑报告每期一行，包含 `observed_at_utc`、`set_id`、`presence`、`legacy`、`db`、`legacy_over_db`。两侧各记录名称、主机和 PC 金币价、UTC 截止时间及分类 ID。比值为旧源除以数据站。单边缺失或来源没有提供对应币价时记录 `null`。

## 模型与调度

上架和填金币先匹配模型 `set_id`。同名的新一期在身份唯一、原期次已离开本轮导入表且原模型仍在售时沿用该模型。停售的 Marquee Matchups 仅在唯一匹配、旧期已结束、新期编号更大且有效时先写期次、读回，再恢复并核对状态。同一期不恢复。Intro to Upgrade SBCs、League & Nation Advanced 和 Gallery Milestone SBC 保持手动停售。换期回执保存在 `output/sbc_set_id_receipts.json`，确认包括 Admin 扩展属性读回和按模型保存的金币数读回。出现 `unknown` 时停止本轮，下一次核对同一模型与原操作。自动下架按 `time_left` 的 UTC 时间点判断，日志显示北京时间。已绑定模型的截止缺失或数据站快照过旧时保留，未绑定的模型和 Packs 沿用标题检查。

默认北京时间 02:30 起每 4 小时运行一轮。两项自动化使用 `schedule_anchor` 和 `schedule_interval_hours`，各自保留启用开关，每个时段各记一次。自动下架保留原 90 分钟窗口，商品维护启用时等本时段流水线成功后执行。旧文件中的 02:25、01:00 迁移到 02:30，有其他自定义采集时间时沿用为锚点。历史运行记录按原开始时间归入时段，旧默认定时回执继承到同日首轮。

## 离线验证

分类夹具仅保留 12 月 11 日 16:09 对比中数据站的公开 SBC 字段，以及同批现役导入表的 27 个期次分类。测试使用假 Admin 和数据站响应，覆盖来源选择、对比、导入表、写后读回与下架。

```powershell
python -m pip install -r releases/fc-sbc/live-baseline-20261211/source/requirements.txt
python -m unittest discover -s releases/fc-sbc/live-baseline-20261211/tests
```

## SBC 金币组合只读预览

维护台「SBC 金币组合」沿用管理员鉴权。打开标签时通过 GET /api/sbc-combo-preview 读取主站 266 的在售模型、三平台单卖价、8001 当前期次和三个金币商品的实际档位。只核对数据，不触发 8001 采集，不保存配置或改价。原球员 Bundle 和定时流程不变。

- 每个 Set ID 首次读取时取三平台未舍入最高价。低于 $2 配 200K，达到 $2 且低于 $4 配 100K，其余仅单卖。页面内重新取数沿用当期分档基准，人工例外只跟随该 Set ID。刷新整个页面则重新开始预览。
- 组合价 =（各平台单卖价 × 服务系数 + 平台金币档位实价）× 组合系数，最后四舍五入至美分。两项系数默认均为 1。仅展示相对分开购买的实际节省，默认展示门槛 10%。缺少任一平台报价或档位含额外赠币时不外推。
- 预览商城依次显示组合、仅单卖和组合对应的普通版。组合图保留原商品图，叠加现有金币素材，不印数量。英文标题、描述和清单随数量变更。试卖实价与策略试算分开显示。经营汇总仅用测试数据核对统计口径。真实订单接入前不显示模拟业绩。
- 离线版从工作区外的快照目录打包。目录内放只读快照 snapshot.json 和已验证的同名原图 PNG。在 source 目录运行 python -B combo_export.py <快照目录>。导出的 HTML 内嵌素材，包含主站报价及商品标识，仅供内部核对。快照、图片与导出文件不入库。
- 本地回归在 source 下执行 python -B -m unittest discover -s ../tests 和 node --test ../tests/test_combo.cjs。本轮只授权 3x 80+ Upgrade 配 200K、Marquee Matchups 配 100K，在主站试卖。未授权扩大到其他组合。

### 两款试卖

管理者在已发布版本中手工调用 sbc_trial.publish，固定原模型、期次、金币数和已审核图片，复核当期在售价与指定的三平台预期金额。一款一个回执，先以关闭状态创建模型，仅为主站三个平台生成商品，核对价格后启用并读回。Admin 会额外生成站点 0 的全站模板。只核价并修改站点 266 的三条商品，出现其他真实站点立即停止。任何步骤不明都先查 output/sbc-combo-期次.json 及对应模型、商品，不重发。仅原回执为 shelves:accepted、关闭模型与计划一致且未开始改价时，允许指定原 resume_mid 从读回继续。若仅单价变化，必须重新核对最新三平台金额，并保留原始报价。已在售的本期试卖数量不随普通商品价格跳档。试卖没有网页写入口。

组合不填普通 set_id，使用 combo_issue 与 combo_until。原自动维护跳过组合的普通换期和价格监控，保留原期次到期检查。主站组合实价来自 Admin 在售行，预览配置不控制已创建商品。尚未开启每小时组合改价、自动生成新品或自动续期。
