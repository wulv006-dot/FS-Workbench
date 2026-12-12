# FC27 收藏馆调价

`BASELINE.sha256` 记录 187 在本次改造前 `/opt/fc27-gallery` 的九个原始文件。原样源码在提交 `5be774c0`。校验原文件时使用该提交中的 Git 内容和清单。

- 只有站点 ALL 的六个固定商品可写。金币价格来自 FC27 Coins 三个 ALL 商品的 Admin `unit_price`。HTTP 入口复用 187 宿主机 `8911`，任务校验 Admin 回传 `chenchaoapi`。任务保留原 UID 和附加组。
- 前台区间价等于起点之后直至终点的 `lv_price` 增量之和。先用 Decimal 算每档的目标合计，再将相邻目标的差额写入后台。读取主站默认 PS 的内嵌 `goods_list`，Xbox 与 PC 由同页平台切换的 `/ajax/goods` 读取。
- 写后以 Admin 两个模型、六个 ALL 商品的身份、受保护字段和完整档位价格复核。对账只读原计划，六项均达到目标才将原任务确认为 confirmed。前台数据仅供预览，前台不可用时仍显示 Admin 报价。
- 每个商品保存成功后立即读回。读回不一致时每隔 5 秒再读取一次，最多补读两次。任务记录不匹配的价表，三次均不匹配时进入原对账流程。
- Admin 读回完成后先确认价格。清缓存最多请求三次，重试前分别等待 31 秒和 60 秒。仍未成功时保留 `confirmed` 和 `cache_clear_pending`，下一次 Admin 核价成功后补清，即使这一轮没有价格变化。
- 金币自然轮每小时 :15 触发。收藏馆开启后，从 :20 起等待当小时活跃 V6 计划同版本的成功或无改价回执。缺少该回执则跳过当小时。预览、立即运行和对账仍走各自原入口。
- 首次发布由旧五档配置迁移为 21 档参数，保留 `revision`、`settings.enabled`、`settings.interval_minutes` 及历史回执，自动运行初始关闭。历史候选的旧字节、revision 和 600 分钟断言属于当时的冻结证明。

## 发布与回退

用合并后的 Git 文件字节，核对活动 `/opt/fc27-gallery` 的原始 SHA256、当前关闭状态，确认没有排队、运行中或结果待对账的旧任务。先保存独立的代码与状态快照，保留旧设置、报价、调度和任务文件。发布目录的 Python、HTML、JS、JSON 文件设为 0644，`run_task.sh` 保持 0755。复用 `fc27-gallery.service` 和现有价格写入锁。重启后核对设置仍关闭，然后提交一次预览并沿原任务 ID 读取六个商品的改前、计划改后和前台数据。

回退时保持自动关闭。停掉本服务后从备份恢复旧代码与旧版本配置，预览及本次新增任务回执单独归档。保留其他任务账本和状态文件。重启后核对版本、入口及关闭状态。

## 本地检查

```text
python -m unittest discover -s releases/fc27-gallery
python -m unittest fs_mcp_connector.tests.test_gallery
node --check releases/fc27-gallery/app.js
```
