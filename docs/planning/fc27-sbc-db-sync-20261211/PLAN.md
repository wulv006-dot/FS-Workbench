# FC27 SBC 改用数据库按 set_id 维护 + 动态球员跟库同步

负责人：吴律（业务决定），Claude（主控、验收）。2026-12-11 定稿。这是对现有 SBC 工具和球员维护工具的**优化升级**，不新做选品、阵容或捆绑包功能。

## 2026-12-12 SBC 维护台修订

SBC 调价统一交 Admin，含 Players、Upgrade 和 Icons。FS 负责上下架、换期、新品补图和分平台价格监控。Packs 保持现有流程。切换 8001 主源时保留现有初始加成，不执行原定 1.31 调整。仅对已核实的 Marquee Matchups 新期恢复原停售模型，保留三项人工停售。详见[维护台说明](../../../releases/fc-sbc/live-baseline-20261211/README.md)。

## 12 月 11 日原计划（变更项以 12 月 12 日修订为准）

| # | 决定 |
|---|---|
| 1 | SBC 采集主源改为 8001 数据站 `GET /api/sbc`（采集前照旧 `POST /api/sbc/crawl`）。FUTGenie/fut.gg 保留为备用源：数据站不可用、为空或过旧时自动回退并记日志。Packs 仍走 FUTGenie（数据站没有 Packs）。 |
| 2 | 全程以 **set_id** 识别一期 SBC：上架、填金币、下架都先按 set_id，模型没有 set_id 才回退标题。 |
| 3 | 同名新一期（如每周的 Marquee Matchups）**沿用原 Admin 商品**：改写其 set_id 与金币，保留链接；不新建。 |
| 4 | 图片维持现有来源与逻辑，不改用数据站图片。 |
| 5 | 切源当天把 SBC 加成从 1.2 调到约 1.31（16:09 同刻 27 期对比，FUTGenie/数据站金币中位数比 ≈1.093），使客户售价不变。这是设置项，不写死在代码里。Packs 加成不变。 |
| 6 | 上新、下架、改价从"每天 02:25 一次"改为**每 4 小时一次，锚点 02:30 北京时间**：02:30、06:30、10:30、14:30、18:30、22:30。游戏每天 02:00 统一更新 SBC。 |
| 7 | 先并跑：新代码上线时默认仍用现有来源，同时生成数据站对比报告；确认一致后再切主源。 |
| 8 | 球员：只同步**用户指定的版本**，首批仅 `Thunderstruck`，名单在工具里可增删。命中的已上架模型：数据库有的属性全部同步，标题里的评分/位置跟着变，并重新采集卡图（沿用 #1565 流程）。不碰价格、系数、折扣、标签、推荐、上下架。每天数据库采集后自动跑一次（约 03:00）+ 手动"立即同步"，每轮留回执；FUTBIN ID 或版本身份对不上时只记录不写。 |

## 数据站要点（12/11 实测）

- `/api/sbc` 每条含 `set_id, name, img, ps_price, pc_price, xbox_price(恒 0), time_left(UTC, 无时区), repeatable_mode, repeats, reward_type(player/pack/none), reward_version, reward_rating, first_seen_at, updated_at`。共 259 条，含过期期次；在售 40 期，>10,000 金币 25 期。
- 数据站 set_id = FUTGenie/fut.gg 的 SBC 编号（导入表 `SBC ID=gg<set_id>`），27/27 一致。
- 同名多期常见；在售同名目前为 0，但不能依赖。
- 主机价 `ps_price` 对应现有 "PS/Xbox"，`pc_price` 对应 PC。
- 分类不能只靠 `reward_type`：现有 10203 Players、10931 Icons、9971 其余（Upgrades/Challenges/Foundations）。例：Gallery Milestone SBC 奖励是球员但在 9971；Base Icon Matchday Player Pick 奖励为 none 但在 10931。
- 球员库 `/api/players` 每 30 分钟采集一次，`updated_at` 每轮都刷新，不能当"属性变了"的信号；没有按 FUTBIN ID 精确查的参数（`q` 按名字），`per_page` 上限 200。

## 施工顺序

1. **基线**：`releases/fc-sbc/live-baseline-20261211/`（已完成）。
2. **SBC 改造 PR**：数据站采集源 + 并跑对比 + set_id 贯通（填金币、同名换期、精确下架）+ 4 小时调度。默认配置保持现有来源，打开对比。
3. **SBC 并跑验收 → 切源**：看 1–2 轮对比报告，用户确认后切主源、同时调加成。
4. **球员动态版本同步 PR**：在 `fc27_players_cloud` 现有工作台加版本名单、差异计划、写回与卡图重采、定时与回执。
5. 每步部署前给用户看结果；部署后核对真实入口与 Admin 读回。
