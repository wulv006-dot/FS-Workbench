# Reino 排名看板 × FS 现状：共同事实清单（Claude 逆向，2026-11-30）

> 只列已核实的事实，不含方案。两份方案都以此为准；发现与此不符的地方请注明并给证据。

## A. 工具本体（rank.reino.gg「丰实全球排名看板」）

- 公司内部技术团队（丰实科技）用 Readdy.ai 搭建的单页应用，前端包是 `https://rank.reino.gg/assets/index-BIZzuHDZ.js`。后端是 Supabase：项目 `xnbbpvuzegtajyjgxdgw.supabase.co`，PostgREST 接口在 `/rest/v1/*`，edge function 在 `/functions/v1/*`。
- 鉴权：Supabase 邮箱密码登录。浏览器 localStorage 键为 `sb-xnbbpvuzegtajyjgxdgw-auth-token`，内含 access_token 和 refresh_token。请求头需同时带 `apikey: sb_publishable_…`（公开 key，写在前端包里）和 `Authorization: Bearer <access_token>`。
- 当前登录的是登录页公开展示的“内部测试账号”（管理员，admin@ranker.app）。登录页原文：“仅供内部验收使用，请勿用该账号录入真实数据”。权限显示为“管理员 · 最高权限 · 不受积分与席位限制”。
- **数据来源**：edge function `serp-rank-check` 通过 DataForSEO 实时抓取 Google 自然结果，地区和语言按国家自动匹配。每个关键词同时抓桌面和移动两条结果线，额度约为单设备的 2 倍。调用参数为 `{projectId, countryId, groupId, keywordId, device, force}`，可以按项目、国家、分组或单词触发；`force=true` 表示忽略进度、全部重抓。
- **自动同步**：设置存在 `profiles` 表的 `sync_enabled / sync_interval_days(1|2|3|7) / sync_time / sync_timezone / crawl_depth(10–100，步长 10)` 字段。现值为每天 03:00（Asia/Shanghai）同步一次，抓取深度 10，即只看 Top10。最近一次运行 11-29 19:00 UTC，下次 11-30 19:00 UTC。
- **积分**：`billing_plans`、`credit_ledger` 两张表返回 404，`my_billing_summary` RPC 不存在，前端会显示“会员体系尚未在数据库中启用”。也就是说，目前**没有生效的积分扣费**；成本落在 DataForSEO 账户上，由技术侧承担。
- **数据表与字段**：
  - `projects`：id、name、target_domain、include_subdomains、timezone、default_device、daily_enabled、website_id
  - `websites`：domain、include_subdomains
  - `project_countries`：project_id、code、name、language
  - `keyword_groups`：project_id、country_id、name（分组在国家之下）
  - `keywords`：project_id、country_id、group_id、text、language、device、target_domain、enabled、archived_at
  - `rank_observations`：keyword_id、report_date、state(valid|failed)、rank（0 表示未进抓取深度）、hit_url、serp_items[]、mobile_state、mobile_rank、mobile_hit_url、mobile_serp_items[]、sampled_at
  - `serp_items` 每条包含 url、rank、rankGroup、title、domain、breadcrumb、description，**即每次都保存 Top10 全部竞品**
  - 另有 `board_layouts`、`board_preferences`（看板 UI 状态），以及 `workspace_members`（角色 owner/editor/viewer，邀请走 edge function `workspace-invite`）
- **视图**：看板含节点、表格、图表三种视图，另有历史趋势、竞品对比（由 serp_items 前端计算）、网站、团队协作、套餐与积分、设置页面。可按 Google 搜索引擎、Desktop/Mobile、国家筛选；支持手动“同步排名”（全量、按国家、按分组、按单词）。单个关键词的历史图读最近 60 条观测。
- **命中规则**：在 serp_items 中找域名等于 target_domain 的结果（include_subdomains 时子域名也算），取最小 rank。

## B. 当前配置与数据（11-30 读取）

- 工作区内共 5 个项目：FC、D4、wow gold（mywowgold.com）、buy aion 2 kinah、poe。除 wow gold 外，目标域名都是 mmoexp.com。
- FC 项目：11 个国家（de fr es it gb us au jp sa kr ro，其中 sa、kr、ro 没有关键词），18 个关键词，**全部只设为 desktop**。关键词以 FC26 为主，例如 `fut coins kaufen`、`fc 26 coins kaufen`、`cheap fc 26 coins`、`buy fc 26 coins uk`、`fc 27 coins vorbestellen`、`fc26 コイン 購入`；德国 10 个，其余国家各 1–2 个。
- 真实历史从 2026-10-30 开始（10-07、10-08 是前端种子演示数据），每天每词 1 条。（初稿误写为 11-19 起，原因是只读了前 200 条，合稿时已更正。）失败率约 10%，集中在少数长尾词。
- MMOEXP 在 FC 各词中，11-01～11-13 每天有 2～6 个词进前十，11-14 起几乎清零（此后仅 3 次零星命中）。
- 11-30 FC 各词 Top10 中出现最多的域名：kinguin.net 9 次，buyfifacoins.com 5，g2a.com 5，fifacoins.nl 4，mmoga.de 3，futcoin.net 3，fr.ufifa.com 3，reddit/youtube/tiktok 各 3 次。还混有 gov.au、gov.tr 等疑似被劫持的垃圾页。

## C. FS 现有 SEO 板块（即“半废弃”的那块）

- 源码：`mmoexp_google_data/seo/`（README.md 为入口），前端在 `ui-system/modules/seo/`，规划文档在 `docs/planning/seo-daily-four-games-20261104/`（SPEC、PROGRESS、SERP-CALENDAR-20261105 等）。FS 路由为 `/dashboard/analytics/seo/`。
- 在 187 上**仍在运行**：`fs-seo-daily.timer` 每天 03:20 执行，`fs-seo-web.service` 常驻，端口 8957；数据库在 `/var/lib/fs-seo/core.db`，每日快照在 `snapshots/seo-YYYY-MM-DD.sqlite`。最新快照 2026-11-30，data_status=partial。
- 覆盖四款游戏：FC27、D4、AION2、WOW_FOREVER。来源包括 GSC、GA4、Admin 和订单，均为**游戏 × 日的汇总**。GSC 只保存 clicks、impressions、position 三项总数，没有查询词或国家维度；GA4 保存 sessions、engagedSessions、ecommercePurchases；成交按“GA4 购买次数 × Admin 客单价”预估。
- **FS 已有一套自建 SERP 采集**（`seo/serp.py`）：走 Bright Data，免费月池 5000 次。配置在 `sources.20261105.json`：4 款游戏 × 8 国（US GB DE FR ES PT NL BR）× 每国 3 个 FC27 等核心词，只抓桌面、深度 10；另配 7 个竞品品牌：IGGM、U4GM、U7BUY、LootBar、G2G、Eldorado。
- **这套 SERP 的实际质量很差**：累计 17,472 条品牌观测中，unresolved（Google `/goto` 中转链接未能解析）占 69%，failed 占 19%，found 只有 8%。MMOEXP FC27 自 11-09 之后几乎全部是 unresolved 或 failed。每天还有 10–20 个请求处于 SUBMISSION_UNKNOWN。11-05～11-09 曾测到 MMOEXP 在美国 `fc 27 coins` / `buy fc 27 coins` / `cheap fc 27 coins` 排第 3–4。
- AI 桥接、人工行动台都还没接；README 写明“可选 SERP/页面 URL 未配置”“AI 未启用”。
- 周报和月报目前用 GSC 和 GA4 的自然搜索数据（技能 `fc-weekly-business-review`、`fc27-monthly-report`、`fc-growth-page-audit`）。复盘分工上，SEO 相关问题交给 SEO 负责人核实（`knowledge/reporting/fc-project-owner.md`）。
