# FS 首页多游戏：前端期望的快照约定（G1 → G0-2）

更新：2026-12-10，按吴律 12/10 定的「首页一律收口到昨天」。基线 `origin/main` 661220e5（含 #1544）。

前端只读已发布快照，不发任何现算请求，也不读「今天」。代码里的同一张表在 `ui-system/modules/native/home-motion-games.js`：`HOME_SNAPSHOT_PERIOD`（区间名）、`HOME_READY`（就绪表）、`homeSnapshotSpec`（模块 → part）。

### 就绪表 `HOME_READY`

键为 `视图|区间|模块`，值为 `ready` 或 `preparing`；不在表里即「接入中」。切换某格只改这一行，页面逻辑不用改。

| 模块 | 页面位置 | 区间 | 读的来源 |
|---|---|---|---|
| `cards` | 四卡 | 昨天／近 7 天／本月 | 全站 `main`，单游戏 `summary` |
| `ranking` | 全站贡献排行 | 同上 | 与四卡同一份 `main` 的 `games` |
| `sites` | 单游戏站点销售（非 FC） | 同上 | 与四卡同一份 `summary` 的 `channels` |
| `trend` | FC27 走势和平台 | 同上 | `detail` |
| `goal` | 目标环 | 只有 `month` | 全站：管理台总览；单游戏：`summary month-closed` |
| `board` | 全站进度板 | 只有 `month` | 管理台总览 |

- `ready`：读已发布来源并显示。`preparing`：显示「数据准备中」，不发请求，文案与 FC27 本月准备态相同。不在表里：显示「接入中」，不发请求；单游戏目标环和全站本月排行此时改用经营管理台口径。
- `ranking`、`sites` 跟四卡读同一份文档，需四卡为 `ready`。
- 当前全为 `ready`：全站和 FC27、POE2、D4、Aion2、WoW Forever 的 `cards` × 三档（单游戏非 FC 另有 `sites`，全站另有 `ranking`，FC27 另有 `trend`），以及 `ALL|month|goal`、`ALL|month|board` 和五款热门游戏的 `游戏|month|goal`。这正是 #1549 `home_closed.build_cells` 发布、#1550 `home_closed_store.read` 提供的格；`days` 未发布，不在表里。
- 动态准备态（不靠表）：FC27 本月 `summary`／`detail` 为 `not_ready` 或冷开退回的前一日包（`retained`）时显示「数据准备中」，不沿用旧版；全站排行的回包没有 `games`（或有销售额但 `games` 为空）时排行显示「数据准备中」，四卡、目标环、进度板照常。「本区间暂无成交」只在总额为 0 时出现。

## 0. 去掉「今天」后删了什么

| 位置 | 删掉的内容 |
|---|---|
| 区间按钮 | 「今天」按钮；只剩「昨天｜近 7 天｜本月」，默认「全站 · 昨天」。地址里的 `range=today` 回落到昨天 |
| 全站四卡 | 不再读 `/dashboard/fs-home/today.json`，也不轮询它 |
| 全站贡献排行 | 不再用 today.json 的 `dimensions.games` |
| FC27 走势和平台 | 不再读 #1544 的 `detail` today（小时、盘中）；昨天改为 24 个整点，不标「盘中」 |
| 本月 | 不再读 #1544 的 `main` month 和 `goal` month（这两份含当天），改为收口到昨天的 `month-closed` |
| 单游戏 | 不再有逐游戏今天的 `summary`、站点和参考率请求 |
| 异常扫描 | 不再按天发 `days` 请求；只保留吴律确认的 Aion2 12/05 说明 |
| 本文档 | 删除所有「今天」格和 today.json 字段 |

## 1. 读取方式（沿用 #1544）

```
GET /dashboard/fs-home/range.json?mode=fc-detail&profile={P}&home={period}&part={part}&anchor={北京日期}
```

- `period`：`yesterday` / `week` / `month-closed`。`anchor` 是浏览器算出的北京日期，跨日后服务端回 `409 {status:'date_changed'}`，前端按新日期重读。
- #1544 现有 part 的 `profile` 都传 `FC27`（`main` 实际装的是 MMOEXP）。G0-2 新增的 part 传游戏自己的 profile，见第 3 节。
- 外层字段（#1544 `home_snapshot.read`）：`period`、`part`、`status`（`available` / `not_ready`）、`failure`、`stale`、`ageSeconds`、`sourceAgeSeconds`、`publishedAt`、`data`。前端校验 `period`、`part` 与请求一致。

### 日期边界（北京时间，全部左闭右开，D = 北京今天）

| 区间 | 查询 `query.start/end` | 来源 `period.start` → `period.end` |
|---|---|---|
| 昨天 | D-1 / D-1 | `D-1 00:00` → `D 00:00` |
| 近 7 天 | D-7 / D-1 | `D-7 00:00` → `D 00:00`（7 个完整自然日） |
| 本月 | M-01 / D-1 | `M-01 00:00` → `D 00:00` |

- 每月 1 号没有本月已收口的日子：本月区间显示「本月刚开始，昨天属于上月」，并给「看上月 →」链接（经营看板上月整月），不发本月请求。
- 某格当天还没收口（快照仍是前一天的）：照常显示上一版，按它自己的 `period.end` 标「收口至 MM-DD」。
- FC27 走势：昨天按小时（`grain=hour`，00:00–23:00 共 24 个点，`query.end='D-1 23:00'`），近 7 天和本月按发货日。

### 单位与精度

| 字段 | 单位 | 精度 |
|---|---|---|
| `supplement.metrics.revenueUsd.value` | 美元 | 2 位小数，Admin 已付款 |
| `supplement.metrics.orders.value` | 笔 | 整数 |
| `primary.metrics.profitMarginPct.value` | 百分数（`unit:'percent'`） | Order 原值，2 位小数 |
| 预估毛利（前端算） | 美元 | `销售额 × 参考率 ÷ 100`，四舍五入到美分（与管理台 `project_summary` 一致；Aion2 14,828.30 × -28.85% = -4,277.96） |
| `fc_dashboard.totals/trend[].gross_profit_cny`、平台小计 | 人民币 | 2 位小数 |

### 缺失和异常时页面怎么显示

| 情况 | 页面 |
|---|---|
| 该格不在 `HOME_READY` | 数值「—」，卡内写「该游戏／区间的后台快照接入中（G0-2）」，不发请求 |
| 该格为 `preparing`，或上文的动态准备态 | 数值「—」，写「数据准备中：合格的整段数据到位后自动显示，不用半日或旧数顶替。」，不用上一版顶替 |
| 切换游戏或区间 | 新回包到达前，旧范围的四卡、说明里的主站拆分、排行和复制内容立即清空 |
| `status:'not_ready'`（等待收口） | 有同游戏、同区间、已收口的上一版时显示它，并标「已过期」。四卡标签、说明、排行副标题、复制摘要都用这一版实际的起止日期（例如「昨天（2026-12-30）」），不用当前选择的日期。没有上一版时显示「—」和「本区间快照尚未生成」 |
| `stale:true` | 照常显示数值，标「已过期」和收口日期 |
| HTTP 503、普通超时、网络失败 | 只沿用同游戏、同区间、同起止（同截止）的成功版，标「已过期」。日期已变或没有同键版本时显示「—」。不用别的游戏或区间的旧值顶替 |
| 来源截止不是收口时刻 | `profile.supplement.period` 必须是 `{起始日 00:00, 结束日次日 00:00}`；不是的话（例如截至 13:00）四个数都留空，并提示「来源截止不是收口时刻」 |
| 金额不是美元 | `supplement.currency` 和 `metrics.revenueUsd.unit` 必须为 `USD`；不符时销售额、预估毛利、主站拆分、站点金额和排行都留空，订单数照常显示 |
| `403 {status:'denied', reason:'order_login_lost'}` 或无权限 | 清空以下内容，并提示「Order 来源登录已失效，需要重新登录」：<br>• 所有游戏、所有区间已保留的版本；<br>• FC 走势和平台；<br>• 说明和复制内容。<br>之后再遇 503 也不恢复。原壳「昨日经营」读同一份 `main` 时，如果先收到撤权，会发出 `fs-home-source-withdrawn` 事件，可见页按同样方式收回 |
| HTTP 401 | 交给首页壳：清空并提示重新登录 |
| 409 `date_changed` | 本机北京日期已变时立即按新日期重读。未变时等到本机跨日（等待 5–60 秒），同一日期最多重试 3 次，之后停止并提示检查本机时间。不会立即反复请求同一日期（`homeDateRetry`） |
| FC27 走势／平台：来源截止 | 先核对全站和每个平台的 `source_period`，必须为 `{起始日 00:00, 结束日次日 00:00}`；近 7 天必须截至昨天收口。不符时（例如 13:00 的半日数据）不展示，也不写入保留版 |
| FC27 走势／平台：503 或超时 | 保留版按「区间 + 实际起止」分别存放。同区间、同截止已有成功版时，保留走势和三个平台，标「已过期，收口至 MM-DD」。从别的区间切回来也恢复这个区间自己的版本。撤权时全部清除 |
| FC27 走势／平台：409 | 先释放这次在途读取，再进入有界等待；等待结束或手动刷新都能重新读取。重试上限同上 |
| 站点销售 | 来源截止不是收口时刻或金额不是美元时，站点留空。站点份额的分母是同一次返回的该游戏销售额（四卡销售额），不是已知站点小计。站点明细对不平或有站点缺金额时，写明「站点明细合计 $X，占该游戏销售额 Y%」并列出缺几个，缺的留空 |

复制摘要只取当前游戏、当前区间的数；没有收口数时按钮不可用，不带上一个游戏的数。

## 2. 逐格约定和现有接口证据

证据为 2026-12-10 14:06（北京）只读读回 187。「range 缓存」指 `/var/lib/fs-business-ranges/*.json`，由每晚 00:00–03:10 的管理台采集写入，合同 `all-websites-order-primary-admin-supplement-v1`，全部网站口径，含 `dimensions.channels` 和 `dimensions.games`，17 个 profile 自 12/01 起都有单日、D-7..D-1、M-01..D-1 的收口汇总。#1544 在 14:06 读回时还没部署；14:26 只读复核时已上线（首页 `f628d0b9…`，`fs-home-precompute.timer` enabled/active，首轮 14:26 启动），下表 #1544 各格的线上读回见第 4 节。

### 2.1 四卡（销售额、订单数、预估毛利、参考毛利率）

| 游戏 | 区间 | part / profile | 读的字段 | 现有接口证据 | 结论 |
|---|---|---|---|---|---|
| 全站 | 昨天 | `main` / FC27（装 MMOEXP） | `data.profile.supplement.metrics`、`data.profile.primary.metrics`、`data.query.period` | #1544 已定义；range 缓存 MMOEXP 12-09：$28,183.25 / 899 笔 / 39.30%，截止 2026-12-10 00:00 | 可复用，已标 ready |
| 全站 | 近 7 天 | `main` / FC27 | 同上 | range 缓存 MMOEXP 12-03..12-09：$228,089.62 / 7,056 笔 / 36.58%，截止 12-10 00:00 | 可复用，已标 ready |
| 全站 | 本月 | `main` / FC27，`month-closed`（新） | 同上 | 12/10 在 187 复核 native 归档与 range 缓存，MMOEXP 12-01..12-09 为 $278,545.72 / 8,135 笔 / 35.36%，native 版本 `ed69c2afa56d…` | 需 G0-2 放开 `month-closed`，不需新采 |
| FC27 | 昨天、近 7 天、本月 | `summary` / FC27（新） | 同上 | range 缓存 FC27 12-09：$11,824.46 / 223 笔 / 34.59%；12-03..12-09：$88,301.87 / 35.42%；12-01..12-09：$118,676.82 / 2,187 笔 / 34.27% | 可复用（闭合区间） |
| POE2 / D4 / Aion2 / WoW Forever | 昨天 | `summary` / 各自 profile（新） | 同上 | range 缓存 12-09：POE2 $34.52 / 63.70%；D4 $9,590.03 / 58.00%；Aion2 $907.64 / 27.76%；WoW $561.94 / 31.69% | 可复用 |
| 同上 | 近 7 天 | `summary`（新） | 同上 | range 缓存 12-03..12-09：POE2 $1,514.40 / 51.22%；D4 $78,555.42 / 56.57%；Aion2 $12,009.97 / -39.62%；WoW $5,452.22 / 30.02% | 可复用 |
| 同上 | 本月 | `summary`，`month-closed`（新） | 同上 | range 缓存 12-01..12-09（例：Aion2 $14,828.30 / -28.85%，预估 -$4,277.96，与管理台一致到分） | 可复用 |

FC27 本月：四卡和目标环读同一份 `summary month-closed` 文档，数字相同到分（测试 `test_fc27_closed_week_and_month_cards_equal_the_ring`）。

### 2.2 站点销售（单游戏视图右下，非 FC 四款）

| 游戏 | 区间 | part | 字段 | 现有接口证据 | 结论 |
|---|---|---|---|---|---|
| POE2 / D4 / Aion2 / WoW | 昨天、近 7 天、本月 | `summary`（新） | `data.profile.supplement.dimensions.channels[] {code,name,orders,revenueUsd}` | range 缓存均有 channels：D4 12-09 2 个站点，12-03..12-09 4 个；Aion2 3 个；POE2 1–2 个；WoW 2 个 | 可复用 |

金额单位美元，按 Admin 付款站点汇总，不按主机平台拆。#1544 的 `summary_projection` 已保留 channels。

### 2.3 FC27 走势和平台

| 区间 | part | 字段 | 现有接口证据 | 结论 |
|---|---|---|---|---|
| 近 7 天 | `detail` / FC27 | `data.{all,PS,XBOX,PC}` 每项：`query`、`snapshot_id`、`source_period`、`coverage`、`fc_dashboard.{totals,trend,coverage,platform_shipping}` | #1544 已定义并有离线浏览器测试；187 未部署 | 可复用，已标 ready |
| 昨天 | `detail` / FC27（G0-2 放开 `yesterday`） | 同上，`grain=hour`，`query.start='D-1 00:00'`、`query.end='D-1 23:00'`，`source_period.end='D 00:00'` | fc-detail 原始输入缓存已有 12-09 全日（`2026-12-09 00:00` → `2026-12-10 00:00`） | 不需新采，#1544 的 `Inputs` 已按日分片保存，加一个投影即可 |
| 本月 | `detail` / FC27，`month-closed`（新） | 同上，按发货日 | 同一份按日分片输入，12-01..12-09 齐全 | 不需新采，加一个投影 |

单位人民币，按发货时间。缺失时点曲线断开不补 0。

### 2.4 全站按游戏贡献

**口径（总司令 12/10 裁定）**：标题「热门游戏贡献排行（销售额）」，按销售额排。占比 = 该游戏全部网站已付款销售额 ÷ 全部网站销售额合计，来自同一次 Admin 响应。热门 5 款各一行，按销售额排序；其余合并成「其他游戏（N 款）」放在最后、不参与排序，N = 同一次 Admin 响应里销售额大于 0 的非热门游戏数，金额是这 N 款之和。合计为 0 时占比留空，写「本区间暂无成交」。前端 `homeContribution` 实现并有测试。

**对平（首审 ④）**：明细各行按美分相加，必须等于同一次响应的 `supplement.metrics.revenueUsd.value`，且每行都要有值，才算完整。不完整时：
- 明细里有的游戏照常显示；
- 明细里没有的热门游戏和「其他游戏」留空（「—」），不显示 $0；
- 状态行写「分游戏明细不完整：明细合计 $X，占全站 Y%」，不给「销售额最高」的结论。

金额保留到美分。

| 区间 | part / 来源 | 字段 | 现有接口证据 | 结论 |
|---|---|---|---|---|
| 昨天、近 7 天、本月 | `main` / FC27（扩字段） | `data.profile.supplement.dimensions.games[] {adminGameId, name, orders, revenueUsd}`；合计 `data.profile.supplement.metrics.revenueUsd.value` | range 缓存 MMOEXP 有 games：12-09 28 款（合计 $28,183.25），12-03..12-09 53 款，12-01..12-09 56 款；#1544 的 `summary_projection` 目前只保留 channels | 需在 main 投影里加上 games 维度，不需新采 |

按游戏匹配用 `adminGameId`（FC27 1327、POE2 552、D4 456、Aion2 891、WoW Forever 1367）。金额美元，2 位小数；占比保留 1 位小数。

G0-2 前的临时显示（协调方已确认）：
- 本月用管理台 `facts.projects[].month.values.rev`（`homeProjectRanking`）。
- 副标题和脚注用同一个事实截止：期间写 `facts.period.start` 至 `facts.period.end`，不用所选区间的日期。
- 分母统一称「已知项目销售小计」。副标题写「占比 = 项目销售额 ÷ 已知项目销售小计 $X（经营管理台 k/M 个立项游戏有值），不是全站销售额」，「这块怎么读」也用同一说法。
- 没有本月值的项目留空；非热门项目合成一行「其他立项游戏（有值/总数 款有值）」。
- 昨天、近 7 天显示「分游戏销售额接入中」。

### 2.5 逐日参考利润率（单独一列：异常提示用）

| 游戏 | 区间 | part | 字段 | 现有接口证据 | 结论 |
|---|---|---|---|---|---|
| 热门 5 款 | 本月每个已收口日 | `days` / 各自 profile（新），`home=month-closed` | `data.days[] {date, revenueUsd, orders, profitMarginPct, period}`，`profitMarginPct` 是 Order 全部网站该自然日的参考利润率原值 | range 缓存单日汇总：Aion2 12-05 -313.46%（primary，all-websites，`2026-12-05 00:00` → `2026-12-06 00:00`）；Aion2 12-04 27.73%；D4 12-05 55.28% | 可复用；来源必须是 Order 逐日参考率，不能用发货毛利或管理台 `daily`（后者只有 rev/ord） |

异常扫描已停（协调方 12/10）。G1 不发 `days` 请求，只显示吴律确认的 Aion2 12/05 说明，且只在区间包含 12-05 时显示。

### 2.6 目标环（不进快照，除 FC27 本月接上后）

| 视图 | 来源 | 字段 | 证据 |
|---|---|---|---|
| 全站 | 直接取经营管理台首页总览卡：`GET /dashboard/management/config/api/view?period=YYYY-MM`（187 auth_portal → `/opt/fs-access-policy/management_config_http.py`）。需要经营管理台查看权限：RBAC 允许 `GET /dashboard/management/config`，且账号有该月份的 view grant；没有时返回 403，环上写「当前账号暂无经营管理台查看权限」 | `config.period`、`config.models[P].l1[id='prof'].val`；`facts.targetPeriod`、`facts.contract`、`facts.dataScope`、`facts.period.{start,end,observed,month_days}`、`facts.projects[].{profile,targets.prof,month.values.prof}`。累计 = 已知 `month.values.prof` 之和；覆盖 = 已知项目数 / 全部项目数；目标 = 全部项目 `targets.prof` 之和；截止 = `facts.period.end`。标题「全站本月预计毛利（美元）」，状态行「实绩覆盖 N/M 款 · 数据截至 MM-DD」。前端不重算口径 | 12-09 截止读回：累计 $95,780.56、目标 $642,795.00、覆盖 21/22 款，与总览卡一致到分 |
| 单游戏（含 FC27，G0-2 前） | 同一个管理台接口 | 目标 `config.models[P].l1[id='prof'].val`；累计 `facts.projects[profile=P].month.values.prof`，标「管理台口径，截至 MM-DD」。**版本配对（首审 ⑤）**：与管理台相同，`SHA-256(按键排序的 config JSON)` 必须等于 `facts.targetVersion`（`homeTargetVersionMatches`），不等时不算进度，写「目标与实绩的配置版本不一致，等待同版数据，暂不计算进度」。12-09 读回两者相同（`6f9ffd91…`） | Aion2 -$4,277.96 / 目标 $25,000.00，截至 12-09，与 range 缓存 12-01..12-09 的销售额 × 参考率核至美分 |
| 单游戏（`summary month-closed` 上线后） | 本月四卡同一份快照 | 见 2.1 | 口径不变（已付款销售额 × Order 参考率，截至昨天），环与本月四卡相同到分 |

## 3. G0-2 需要新增或放开的 part（汇总）

| part | profile | 区间 | 内容 | 需新采？ |
|---|---|---|---|---|
| `summary` | 每款游戏 | yesterday / week / month-closed | `summary_projection` 原样（四卡＋channels） | 不需，range 缓存闭合汇总可复用 |
| `main`（扩字段、放开区间） | FC27（装 MMOEXP） | yesterday / week / month-closed | 在 `supplement.dimensions` 加 `games` | 不需 |
| `detail`（放开区间） | FC27 | yesterday（小时）/ month-closed（日） | 投影 | 不需，按日分片已在 |
| `days` | 热门 5 款 | month-closed | 本月每个闭合日一行 | 不需，异常扫描暂停，可后置 |

「更多游戏」逐款：NFL27、CFB27、MLB26、NBA2K27、MapleStory Classic、Arc Raiders、Dark and Darker 在 range 缓存里有 12/1 起的闭合日汇总；POE、Last Epoch、Skull and Bones、ArcheAge Chronicles、D2R、Odin、COD MW4、Monopoly Go 没有 range 缓存，只有管理台月值；GTA 5/6、Rob Run 未接入实时数据。它们的四卡和站点销售都按 `summary` 同一约定接，接入前显示「快照接入中」。

## 4. #1544 上线后的线上读回（只读）

2026-12-10 14:26 首轮。用 `mode=ro` 只读打开 187 `/var/lib/fs-business-ranges/fc-home/published.sqlite3`，只看汇总值。

| 格 | 读回 | 与 range 缓存对照 |
|---|---|---|
| 全站 · 昨天（`main yesterday`） | 12-09：$28,183.25 / 899 笔 / 39.30%，来源截止 2026-12-10 00:00，dims 只有 channels | 与 range 缓存 12-09 完全一致 |
| 全站 · 近 7 天（`main week`） | 12-03..12-09：$228,084.18 / 7,055 笔 / 36.58%，来源截止 2026-12-10 00:00 | range 缓存（夜间采集）为 $228,089.62 / 7,056 笔；差 $5.44 和 1 笔，是两次采集之间的已付款变动，页面按快照自己的截止显示 |
| FC27 · 近 7 天（`detail week`） | 首轮仍在采集按日输入，读回时未发布 | 待首版发布 |
| `main month` / `goal month` / `detail today` | 已发布，含当天（截止 14:26） | 多游戏页不读 |

全站昨天和近 7 个完整日的 `main` 优先读取已发布的同授权、同截止 native 闭合整版。逐游戏销售额和订单数与该版 Admin 总额对平时，四卡、排行和份额分母都取该整版，保留 Admin 和 Order 的实际采集时间。若缺少完整的 `games`，沿用原整版选取规则。来源撤权时返回拒绝。
