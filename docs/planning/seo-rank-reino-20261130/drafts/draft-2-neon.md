# Reino 全球排名看板深度逆向、业务使用与 FS 接入升级方案（Gemini 第二方案）

> **任务定级**：S 级（跨模块架构、业务流程与产品方向设计）｜**起草日期**：2026-11-30｜**起草角色**：Gemini（第二方案起草人 & 定向交互设计）
> **事实依据**：以共同事实清单 [FACTS.md](file:///C:/Users/Administrator/ego/reino-rank-20261130-facts/FACTS.md) 为基线，并结合独立前端包逆向、数据库只读核验、以及经用户授权在 `FC` 项目 `test-gemini` 分组内完成的真实写入与 `serp-rank-check` 同步实测。所有 FS 仓库与 187 服务器均保持只读未改。

---

## 核心结论（给吴律的顶层判断）

1. **必须用，且必须接入 FS 改造现有“半废弃”的 SEO 板块，但二者严格分工、不重复造轮子**：
   - **Reino（`rank.reino.gg`）定位为「词库配置前台 + 双端 SERP 采集引擎」**：负责管理项目/国家/分组/关键词，并通过内部技术团队维护的 DataForSEO 通道每天 03:00 抓取 Google 桌面 + 移动双端 TopN 与全量竞品。
   - **FS SEO 看板（`/dashboard/analytics/seo/`）定位为「经营归因、历史趋势、竞品格局与复盘消费底座」**：只读同步 Reino 的排名观测，**彻底替换现有瘫痪的 Bright Data SERP 通道**（88% 无效），把 **排名（Reino）→ 搜索点击/展示（GSC）→ 自然会话/购买（GA4）→ 成交（Admin/ES）** 串成一条可验证的经营账，并直接供每周项目复盘、FC27 月报和 Hermes 消费。
2. **为什么不能只用 Reino 不接 FS？** 实测确认 Reino 侧栏的「历史趋势」「竞品对比」「项目」「关键词」「国家」5 个模块当前**均未启用**（仅占位弹窗），且 Reino 天然缺少点击、流量、转化与收入数据，无法支撑周/月经营决策。
3. **为什么不能继续用 FS 旧 Bright Data 通道？** FS 现有 `mmoexp_google_data/seo/serp.py` 走 Bright Data 免费池，累计 17,472 条观测中 69% `unresolved`（Google `/goto` 中转解析失败）+ 19% `failed`，11-09 后 FC27 几乎全盲，且**只抓桌面、漏掉占 FC27 约 75% 流量的移动端**。Reino 实测无 `/goto` 污染、移动端竞品识别极准，可一次补齐 FS SEO 最大短板。
4. **本次实测已发现立即可行动的业务警报**：Reino 真实历史（10-30 至 11-30）与本次德/法/英 FC27 核心词实测共同证实——MMOEXP 在 **11 月 14 日前后出现明显的自然排名断崖**（11-01～11-13 曾在美/英/德/法/日/澳多次排进 Top10，11-14 后几乎清空），当前英/法/德 FC27 核心金币词双端均未进 Top10，移动端前 4 被 `u7buy.com / lootbar.com / eldorado.gg / iggm.com / g2g.com` 占据，与 [fc-project-review-20261119/traffic.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/docs/planning/fc-project-review-20261119/traffic.md) 中 11 月中旬自然搜索腰斩（GSC 点击 -55.7%、法国金币页 43→3）完全互证。

---

## 一、工具逆向与实测结论

### 1.1 与 `FACTS.md` 的一致性核对及 3 处补充纠偏

以下基于实盘浏览、JS 包（`index-BIZzuHDZ.js`，约 1.06 MB）解析及 Supabase 只读查询核验，对共同事实中存在差异或需补充的 3 处要点注明证据：

| 核对项 | `FACTS.md` 原述 | 本次独立核验结果 | 实盘证据 |
|---|---|---|---|
| **1. 侧栏模块启用状态** | “另有历史趋势、竞品对比（由 serp_items 前端计算）…页面” | 侧栏「历史趋势」「竞品对比」「项目」「关键词」「国家」**5 个入口当前版本均未启用**，点击仅弹出占位提示 | 实点 5 个侧栏入口均返回弹窗：`“XXX”模块在当前版本尚未启用。此处保留入口位置，功能上线后将在这里提供。` 目前仅**单关键词详情抽屉**（近 60 条趋势）与**「设置 → 运行简报」**（近 12 次批次的逐词 SERP 明细）可用。 |
| **2. FC 历史数据范围** | “历史数据从 2026-11-19 开始，约 12 天” | `rank_observations` 中 FC 项目实际覆盖 **34 个日期（2026-10-07 至 2026-11-30）** | 按 `project_id=eq.745c05b2-...` 正序全拉：`10-07～10-08` 为前端 `Su()` 初始化种子数据；`10-30` 起已为真实 DataForSEO 观测（10-30 法国词出现 `rank=58`，说明当时曾试过更深 `crawl_depth`）；11-01～11-13 期间 MMOEXP 在多国多次命中 Top10，11-14 起断崖消失。 |
| **3. 同步时区显示** | “现值为每天 03:00（Asia/Shanghai）” | 数据库 `profiles.sync_timezone` 确为 `Asia/Shanghai`，但设置页前端预览按浏览器时区渲染为 `Asia/Singapore` | 数据库读回 `sync_timezone="Asia/Shanghai"`、`sync_next_run_at="2026-11-30T19:00:00+00:00"`；页面预览显示 `03:00（时区：Asia/Singapore）`，二者同为 UTC+8，不影响实际执行时间。 |

### 1.2 数据模型与实体关系

Reino 后端基于 Supabase（PostgreSQL + PostgREST + RLS + Edge Functions），前端包中共调用 **13 张表、5 个 RPC、4 个 Edge Function**。核心业务层级如下：

```mermaid
erDiagram
    workspaces ||--o{ workspace_members : "成员与角色(owner/editor/viewer)"
    workspaces ||--o{ websites : "目标网站(domain, include_subdomains)"
    workspaces ||--o{ projects : "监控项目(FC/D4/Aion2...)"
    websites ||--o{ projects : "website_id"
    projects ||--o{ project_countries : "国家(code, language)"
    project_countries ||--o{ keyword_groups : "分组(挂在国家下)"
    keyword_groups ||--o{ keywords : "关键词(UNIQUE country_id+normalized_text)"
    keywords ||--o{ rank_observations : "每日双端观测(desktop+mobile+serp_items)"
    projects ||--o| board_layouts : "节点画布坐标"
    projects ||--o{ board_preferences : "个人视图偏好"
    profiles ||--o| workspaces : "全局同步计划与crawl_depth"
```

**关键约束（实测已踩中验证）**：
- `keywords` 表存在复合唯一约束 **`UNIQUE(country_id, normalized_text)`**（调用 `keywords?on_conflict=country_id,normalized_text` 证实）：**同一国家下，不同分组不能录入拼写相同的关键词**（本次在 US 新建 `test-gemini` 写入 `fc 27 coins` 时因同国已有其他测试分组的同名词而被忽略）。这决定了同国多语种（如加拿大英/法同拼词）或跨分组复用同一词不可行，分组必须按互斥维度切分。
- `keyword_groups` 归属在 `project_countries` 之下，而不是项目全局；因此**各国家必须遵守统一的分组命名规范**，FS 侧才能跨国家按分组聚合统计。
- `profiles` 上的 `crawl_depth`、`sync_enabled`、`sync_interval_days`、`sync_time` 是**账号级全局配置**，对名下所有项目统一生效，无法给不同项目/分组单独设不同抓取深度或不同同步频率。

### 1.3 排名同步机制、实测性能与积分成本

本次在 `FC` 项目的德国（`de/test-gemini`）、法国（`fr/test-gemini`）、英国（`gb/test-gemini`）下新增 4 个 FC27 核心词，实测 `POST /functions/v1/serp-rank-check` 行为，拿到以下精确工程数据：

| 实测场景 | 请求参数 | HTTP 与耗时 | 核心返回字段摘要 | 关键结论 |
|---|---|---|---|---|
| **法国单词 · 单设备** (`crédits fc 27`) | `keywordId`, `device:"desktop"`, `force:false` | `200` · **3,214 ms** | `checked:1, desktop:{notFound:1}, mobile:{notFound:0}` | 耗时约 3.2s；**但落库把 `mobile_state` 写成了 `"failed"`（而非 `null`）**，构成严重副作用！ |
| **法国单词 · 补跑双端** (`crédits fc 27`) | `keywordId`, `device:null`, `force:false` | `200` · **7,649 ms** | `checked:1, desktop:{notFound:1}, mobile:{notFound:1}` | 因上次 `mobile_state='failed'`，`force:false` 无法跳过桌面端，**整条双端重抓**（消耗 2 倍查询）。 |
| **法国单词 · 双端已 valid 后重调** | `keywordId`, `device:null`, `force:false` | `200` · **1,823 ms** | `checked:0, alreadyDone:1, remaining:0, partial:false` | **幂等跳过生效**，返回提示“今日范围内所有关键词均已同步完成”，0 外部抓取。 |
| **英国 2 词分组 · 双端** (`fc 27 coins`, `buy fc 27 coins`) | `countryId`, `groupId`, `device:null`, `force:false` | `200` · **13,763 ms** | `checked:2, desktop:{notFound:2}, mobile:{notFound:2}` | 双端均值 **~6.9s / 词**，全部 `valid`，无 `/goto` 失败。 |

**同步与成本机制结论**：
- **内置分批续跑协议**：响应体含 `total / alreadyDone / checked / remaining / partial / continueHint`，且前端错误处理明确针对 `HTTP 504 / 546` 提示“请先按国家/分组缩小范围后再同步”——说明 Supabase Edge Function 存在单次请求墙钟超时上限，大词表同步须分批触发。
- **积分体系与真实成本**：`billing_plans` / `credit_ledger` / `my_billing_summary` 当前未在数据库启用（404），且管理员账号（`admin@ranker.app`）前端标明 `unlimited: true`（`charged: 0`）。前端内置参考定价为 **1 积分 = 1 次单设备查询（双设备 1 词 = 2 积分）**，套餐参考价约 **$6.45～$9.00 / 1,000 积分**；实际真金白银成本落在内部技术团队的 **DataForSEO 账户**上（DataForSEO Google Organic Live SERP 常规基础价约 `$0.002/次` 起，双端约 `$0.004/词/次`；深度每多一页叠加成本）。

### 1.4 视图与功能现状盘点

- **已启用且好用**：
  - 看板三视图：**节点视图**（可视化心智图）、**表格视图**（支持快捷批量录入、排序、状态/分组筛选）、**图表视图**（Top10/Top3/未上榜 KPI、各国占比柱图、分组占比）。
  - **单关键词详情抽屉**：看单日桌面/移动真实 SERP TopN + 最近 60 条历史排名曲线。
  - **网站 / 团队协作 / 设置 → 运行简报**：支持多站点与项目切换、RBAC 成员管理（`owner / editor / viewer`，RLS 强校验）、最近 12 次同步批次的逐词 SERP 回看。
- **尚未启用（仅占位入口）**：侧栏「历史趋势」「竞品对比」「项目」「关键词」「国家」5 个页面。

### 1.5 可程序化读取的 API 清单（供 FS 接入）

Reino 没有独立的公开 OpenAPI Key，但 Supabase 原生暴露完整、标准的 **PostgREST 只读 REST 接口**，FS 后端（187 Python）可直接以只读方式接入：

- **鉴权流程**：
  1. 登录换取短期 JWT：`POST https://xnbbpvuzegtajyjgxdgw.supabase.co/auth/v1/token?grant_type=password`（Headers 含 `apikey: <公开 publishable key>`，Body 传受控凭据文件中的邮箱密码；后续用 `grant_type=refresh_token` 续期，**凭据与 Token 绝不入库、不进快照、不进日志**）。
  2. 所有数据读取请求均仅用 **`GET`**，带头 `apikey: <publishable key>` + `Authorization: Bearer <access_token>`。
- **核心只读端点与返回摘要**：

| 端点（`/rest/v1/...`） | 建议查询参数 | 返回核心字段摘要 | FS 消费用途 |
|---|---|---|---|
| `projects` | `select=id,name,target_domain,include_subdomains,default_device,daily_enabled,website_id&archived_at=is.null` | 项目列表与目标域名 | 绑定 FS 四游戏（`FC27/D4/AION2/WOW_FOREVER`） |
| `project_countries` | `select=id,project_id,code,name,language&archived_at=is.null` | 国家 ISO 码与语种 | 构建国家×语种维度 |
| `keyword_groups` | `select=id,project_id,country_id,name` | 国家下分组名 | 解析 `[商品]-[意图]` 业务标签 |
| `keywords` | `select=id,project_id,country_id,group_id,text,normalized_text,language,device,target_domain,enabled&archived_at=is.null` | 关键词清单 | 词库快照与归属映射 |
| `rank_observations` | `select=keyword_id,project_id,report_date,state,rank,hit_url,serp_items,mobile_state,mobile_rank,mobile_hit_url,mobile_serp_items,sampled_at&project_id=eq.<id>&report_date=gte.<start>&order=report_date.desc` | 每日双端状态/名次/命中 URL/TopN 竞品数组 `serp_items[]` | **核心数据源**：排名矩阵、竞品 SOV、历史趋势与异常规则 |
| `profiles` | `select=crawl_depth,sync_enabled,sync_interval_days,sync_time,sync_timezone,sync_last_run_at,sync_next_run_at` | 全局同步配置与上次运行时间 | 在 FS「数据来源」页展示 Reino 上游同步健康度与采集深度 |

### 1.6 实测暴露的 6 个关键局限与数据坑

1. **移动端 `serp_items[].url` 被截断为根域名**：实测法国、德国、英国所有移动 SERP 条目均形如 `url: "https://www.u7buy.com"`（真实子路径丢失，偶尔残留在 `title`）。**影响**：移动端只能做**域名级排名与竞品对比**，不能做精确落地页路径归因。
2. **桌面端 `serp_items[].url` 混有面包屑拼接伪 URL**：实测出现 `https://www.g2a.com/Punkte & Währungen`、`https://www.mmoexp.com/Home/FC 27`、`https://www.u7buy.com/Münzen`（含空格和本地化面包屑文本）。**影响**：FS 不可把 `hit_url` 直接当合法 HTTP URL 去爬或做严格路径白名单校验，须先做 URL 合法性清洗，命中判定一律以 `domain` 为准。
3. **`rank`（绝对位次）与 `rankGroup`（自然序号）混用，且 `depth=10` 实返 5～10 条不等**：实测英国 `fc 27 coins` 桌面仅返 5 条（`rank=2,3,5,7,10`，`rankGroup=1,2,4,5,7`），法国 `crédits fc 27` 桌面仅返 5 条、移动返 8 条，德国移动还出现 `rank=11, 12`（因穿插广告/PAA/视频块）。**影响**：FS 必须优先使用 `rankGroup`（自然位次）并保留 `effective_depth = len(serp_items)`，沿用现役 `RETURNED-DEPTH-20261105.md` 口径，未命中时如实展示「未在前 N 名」而非一刀切宣称「未进前 10」。
4. **失败行无错误原因且集中反复失败**：`rank_observations` 无 `error_message` 列；历史全部失败高度集中在德/法 5 个长尾词（`fc 26 coins günstig pc`、`fc 27 coins vorbestellen`、`fut coins sicher kaufen`、`fut credits pas cher`、`fut münzen billig`，单日失败 1～6 词），其余 27 词几乎 0 失败。FS 必须保持 `failed` 独立状态，**绝不按未上榜或掉榜处理**。
5. **公开测试账号安全隐患**：当前账号 `admin@ranker.app` 写在登录页公开展示（注明“请勿录入真实数据”），任何人均可登录增删改。正式使用前须向技术团队申请独立正式工作区/账号。
6. **没有自动告警与经营归因能力**：Reino 自身不连 GSC/GA4/订单，也不推送飞书/FS 告警，单看排名容易陷入“排名没掉但流量跌了（大盘需求降）”或“排名升了但没转化（着陆页/支付问题）”的误判。

---

## 二、业务使用方案（怎么配、怎么跑、谁看、怎么动）

### 2.1 桌面 vs 移动的战略定位纠偏（来自实测的关键业务洞察）

本次实测英国 `buy fc 27 coins` 与法国 `crédits fc 27` 揭示了极其剧烈的**双端 SERP 分化**：
- **移动端 Top10 几乎清一色是直接商业竞品**：法国移动 #1～#8 依次为 `u7buy.com / eldorado.gg / lootbar.com / iggm.com / mmoga.fr / coinlooting.com / gamsgo.com / aoeah.com`；英国移动 #1～#9 依次为 `u7buy.com / lootbar.com / g2g.com / overgear.com / u7buyut.com / eldorado.gg / g2a.com / boostingmarket.com / supercoinsy.com`。
- **桌面端则混杂大量论坛、资讯与攻略站**（如 `forums.ea.com`、`facebook.com`、`gamespace.com`、`tiktok.com`、`thepixel.ai`）。
- 结合 MMOEXP FC27 **移动端流量占比约 75%** 的经营事实：**未来日常看板与复盘必须以「Mobile 为主视角、Desktop 为辅视角（兼查落地页 URL 归属与站内互抢）」**，彻底扭转此前只盯桌面排名的盲区。

### 2.2 项目规划与关键词体系设计

#### 1) 项目层级映射（与 FS 四游戏严格对齐）
建议在正式工作区下维护 `mmoexp.com` 网站的 **4 个核心项目**（1:1 映射 FS 四游戏，不把 FC26 与 FC27 混在同一项目污染统计）：
- `FC27`（主项目，首期核心投入；现有 `FC` 项目中的 17 个 FC26 旧词建议单独归档或迁至 `FC26-Legacy`，不再拉低 FC27 上榜率）
- `D4`（Diablo 4）
- `AION2`（Aion 2）
- `WOW_FOREVER`（WoW Forever，注意目标域名为 `mmoexp.com`，不与现存的卫星站 `mywowgold.com` 混淆）

#### 2) 国家/语种分层矩阵（FC27）
结合 FC27 实际营收国家分布、现役 FS 八国配置（US/GB/DE/FR/ES/PT/NL/BR）与 Reino 现有 11 国，将市场分为三层，避免资源撒胡椒面：

| 市场层级 | 国家 / 语种 | 监控定位 | 每国配词规模 | 合计 |
|---|---|---|---|---|
| **T1 核心营收国**（5 国） | `US(en)`、`GB(en)`、`DE(de)`、`FR(fr)`、`ES(es)` | 营收与搜索核心战场，全意图覆盖 | 12 词 / 国 | **60 词** |
| **T2 重要增长国**（5 国） | `IT(it)`、`NL(nl)`、`AU(en)`、`PT(pt)`、`BR(pt)` | 欧洲/拉美/澳新主力补充，聚焦金币核心与买词 | 6 词 / 国 | **30 词** |
| **T3 观察探索国**（2 国） | `JP(ja)`、`SA(ar)` | 特殊语种与高客单潜力市场，保底哨兵监控 | 4 词 / 国 | **8 词** |
| **FC27 合计** | **12 国 / 9 语种** | （暂不配无营收支撑的 `KR`、`RO`） | — | **98 词** |

> 若同步覆盖其余 3 款游戏（`D4`、`AION2`、`WOW_FOREVER`），每款取 T1 主力 4 国（US/GB/DE/FR）× 4 核心词 = 16 词/游戏（合计 48 词），**全公司首批总规模为 146 词**（控制在 150 词以内）。

#### 3) 统一分组命名规范（解决 Reino 无“商品/意图”标签字段的限制）
在每个国家下严格采用统一前缀命名 `keyword_groups`，FS 接入后即可按分组名自动汇总跨国表现：
- `coins-core`：泛核心大词（如 `fc 27 coins`、`fc 27 münzen`、`crédits fc 27`、`monedas fc 27`、`fut coins`）——衡量品牌核心词自然权重的晴雨表。
- `coins-buy`：强交易意图词（如 `buy fc 27 coins`、`fc 27 coins kaufen`、`acheter crédits fc 27`、`comprar monedas fc 27`）——最直接对应付费转化，优先级最高。
- `coins-cheap`：价格敏感/安全信任词（如 `cheap fc 27 coins`、`fc 27 coins günstig`、`crédits fc 27 pas cher`、`safe fc 27 coins`）——与自动改价/活动折扣联动判断。
- `coins-platform`：主机/PC 平台词（如 `fc 27 coins ps5`、`fc 27 coins xbox`、`fc 27 coins pc`）——对应三平台独立供需与定价。
- `items-players`：球员卡与 SBC 高毛利品词（如 `buy fc 27 players`、`fc 27 sbc`、`fc 27 boosting`，仅 T1 国家配 2～3 词）——配合周更活动页（Weekly Scout / SBC Core / Player Trio）监控自然获客。

#### 4) 首批 FC27 T1 核心词示例清单（示范 2 国，其余按同结构本地化）
- **US (`en`) / GB (`en`)（各 12 词）**：
  - `coins-core`：`fc 27 coins`、`ea fc 27 coins`、`fut 27 coins`、`fut coins`
  - `coins-buy`：`buy fc 27 coins`、`buy fut 27 coins`（GB 可含 `buy fc 27 coins uk`）
  - `coins-cheap`：`cheap fc 27 coins`、`best place to buy fc 27 coins`
  - `coins-platform`：`fc 27 coins ps5`、`fc 27 coins pc`、`fc 27 coins xbox`
  - `items-players`：`buy fc 27 players`（或 `fc 27 sbc solutions`）
- **DE (`de`)（12 词）**：
  - `coins-core`：`fc 27 coins`、`fc 27 münzen`、`fut coins`
  - `coins-buy`：`fc 27 coins kaufen`、`fc 27 münzen kaufen`、`fut coins kaufen`
  - `coins-cheap`：`fc 27 coins günstig`、`fc 27 coins sicher kaufen`
  - `coins-platform`：`fc 27 coins ps5`、`fc 27 coins pc`、`fc 27 coins xbox`
  - `items-players`：`fc 27 spieler kaufen`
- **FR (`fr`)（12 词）**：`crédits fc 27`、`credits fut 27`、`acheter crédits fc 27`、`achat crédits fc 27`、`crédits fc 27 pas cher`、`crédits fc 27 fiable`、`crédits fc 27 ps5`、`crédits fc 27 pc`、`crédits fc 27 xbox`、`crédits fut`、`acheter joueurs fc 27`、`fc 27 coins`（本地玩家常用英语混搜词）。
- **选词铁律**：首批词表上线前，须先用 GSC 近 30 天实际有曝光/点击的 FC27 真实查询词校验一遍（去伪存真），避免盲目凭空造词导致像旧德/法 5 词那样长期返回空结果或反复失败。

### 2.3 同步频率、抓取深度与成本预算

| 参数 | 推荐方案（平衡态） | 省钱保守方案 | 依据与注意事项 |
|---|---|---|---|
| **同步频率** | **每日 1 次（03:00 CST）** | 每 2 天 1 次（03:00 CST） | 03:00 同步正好衔接 FS `fs-seo-daily.timer`（03:20 CST）；SEO 排名异常规则要求“连续 2 个有效日”才确认告警，日更可在 48 小时内发现断崖。 |
| **抓取深度 (`crawl_depth`)** | **20 条（Top20，推荐）** | 10 条（Top10，现状） | **核心理由**：当前 MMOEXP 多个主词刚掉出 Top10，深度=10 全显示 `0`（完全盲区），无法区分“第 11～15 名冲刺即可回首页”还是“掉到 50 名外被降权”。深度=20 刚好覆盖前两页黄金区，决策价值远超增量成本。 |
| **设备策略** | **默认双端（Desktop + Mobile）** | 同左 | 实测 `device:"desktop"` 会把 `mobile_state` 写脏为 `failed`；且移动端占 75% 流量、竞品最真实，不可关闭移动端。 |
| **全量月查询量**（按 146 词） | 146 × 2 设备 × 30 天 = **8,760 次/月** | 146 × 2 × 15 天 = 4,380 次/月 | 按 1 词双端 = 2 积分、depth=20 约 1.5x～2x 系数折算：若按 Reino 套餐价约 $70～$110/月；按内部 DataForSEO 直采成本（~$0.002–$0.0035/次）实际仅约 **$20～$35/月**，ROI 极高（挽回 1～2 单法国/英国自然订单即回本）。 |
| **批量耗时与防超时** | 146 词 × ~7s ≈ **17 分钟**（若串行） | — | **须提前向技术侧核实**：03:00 定时调度器是否按项目/国家分批调用 `serp-rank-check` 或支持自动续跑（`continueHint`），确保 150 词能在 03:20 前稳定跑完不撞 504 超时。 |

### 2.4 日常 / 每周 / 每月怎么看、谁看、触发什么动作

严格沿用 [knowledge/reporting/fc-project-owner.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/knowledge/reporting/fc-project-owner.md) 的分工原则（SEO 问题拆给 SEO 负责人、广告问题拆给 Ads 负责人、经营统筹与跨环节权衡由吴律拍板、数据取证与异常初筛由 FS 规则 + Hermes 自动完成）：

| 节奏 | 谁看 | 看什么（入口） | 触发条件（红线） | 标准动作（闭环） |
|---|---|---|---|---|
| **每日（早 9:30，2 分钟）** | SEO 负责人 + 吴律（仅看告警） | FS SEO 看板概览页「规则提醒」与「T1 国家 Mobile Top10 覆盖」 | ① 任一 T1 核心买词（`coins-buy/core`）连续 2 天掉出 Top3 或跌出 Top10；<br>② 连续 2 天排名暴跌 ≥3 名；<br>③ 命中 URL 突然从 `/Fc-27/Coins.html` 漂移至旧页/泛页 | 自动标红列入当日待查：SEO 负责人检查页面 HTTP/Canonical/JSON-LD/最近改版；如系刚上线主站改版，立即启动 `fc-growth-page-audit` 排查；若 Reino 当日失败率 >15%，仅报数据质量不误报掉榜。 |
| **每周（周一项目复盘会）** | 吴律 + SEO 负责人 + Ads 负责人 | FS「FC 项目经营看板」周复盘 + FS SEO「国家竞争矩阵 & 竞品 SOV」 | ① 某 T1 国 Mobile Top10 覆盖率周环比降 ≥15pp 且同期 GSC 点击跌 ≥20%；<br>② 某核心竞品（U7BUY / LootBar / IGGM / Eldorado）在主力国连续爬升进前 3 | **三方联动决策**：<br>1. 交 SEO 负责人核实具体国家+落地页+词，记录优化动作与复查日（7/14 天后验效）；<br>2. 若某主力国自然排名掉出首页且付费 ROAS 达标，通知 Ads 负责人临时加强该国核心买词防守；<br>3. 核对“自然跌是不是因为全市场搜索展示都在跌”（GSC Impressions 对照）。 |
| **每月（月初月报复盘）** | 吴律 + 经营团队 | FC27 月报（`fc27-monthly-report`）自然搜索专章 + FS SEO 30–90 天趋势 | ① 连续 30 天某语种/国家排名停滞在 11～20 名（第二页机会区）；<br>② 长期某国家排名靠前但 GA4 转化低；<br>③ 词库失真（季节换代、高频失败词） | **战略资源重排**：<br>1. 排出下月多语种 SEO 投入优先级（把“第 11～15 名 + 高毛利国”定为冲刺重点）；<br>2. 诊断“有排名无成交”国家的支付通道/本地价格竞争力；<br>3. 季度清洗词库（淘汰无效词、按 GSC 新热词补词）。 |

---

## 三、FS 接入与现有 SEO 板块改造升级方案

### 3.1 是否需要接入 FS？

**结论：明确需要接入，且应直接改造升级现有 `/dashboard/analytics/seo/` 板块，绝不新建第二套 SEO 入口。**

理由很现实：
1. **资产现成、改造成本极低**：现有 `mmoexp_google_data/seo/` 和 `ui-system/modules/seo/` 已经把最重的基础设施（FS 统一登录与权限复用、187 Nginx 路由与侧栏导航、03:20 独立 systemd timer、不可变 SQLite 快照、白天绝对冻结不回源、弹性资源与备份恢复、90+ 自动化测试）全部建好了，且至今每天仍在 187 正常运行。
2. **定位互补**：Reino 缺全局历史趋势、缺全局竞品聚合、缺 GSC/GA4/订单归因、无法被周/月报程序消费；FS 现有 SEO 看板正好反过来——壳子和经营底盘完备，唯一残废的就是 **SERP 排名源（Bright Data 88% 失效）** 和 **缺国家粒度 GSC**。两者一对接，立刻从“半废弃孤岛”变成“闭环经营武器”。

### 3.2 现有 FS SEO 板块现状诊断（精确到文件）

| 现有文件 / 组件 | 当前状态 | 保留还是改造 | 说明 |
|---|---|---|---|
| [runtime.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/runtime.py)、[daily.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/daily.py)、[snapshot.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/snapshot.py)、[store.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/store.py) | **健康运行中**（03:20 每日发布快照，零 AI 硬依赖，白天只读） | **保留底座，小幅扩展** | 保持不可变快照、CAS、资源保护与白天冻结铁律；在 `runtime.py` 支持 `serp.provider = "reino"`，并将 SERP 事实保留期从 35 天适当放宽至 **90 天**（支持月报/季度对比，体积增量极小，150 词×90 天仅几 MB）。 |
| [serp.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/serp.py)、[sources.20261105.json](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/sources.20261105.json) | **实质瘫痪**（Bright Data 69% `unresolved` + 19% `failed`，只抓桌面，且硬编码旧 7 竞品且漏了 `lootbar.com` 等） | **核心替换** | 新建 `reino_serp.py` 实现与 `SerpSource` 同构的只读拉取器，接管 `serp` 来源；保留旧 `BrightDataTransport` 代码开关便于过渡回退，7 日验收后彻底停用 Bright Data。 |
| [sources.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/sources.py) | 运行正常，但 **GSC/GA4 只采 `dimensions=['date']` 游戏总数**，无国家维度 | **增强升级** | 新增轻量 `gsc_country`（仅按 12 个监控国 × 日聚合 clicks/impressions/position），使排名变化能与同国真实搜索点击直接同屏对照。 |
| [rules.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/rules.py) | 仅 1 条规则（近 7 天 GSC 总点击跌 ≥20%） | **增强升级** | 补齐 4 条纯程序排名告警规则（核心词连续 2 日掉榜、双端割裂、命中 URL 漂移、上游失败率质量提示）。 |
| [api.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/api.py)、[web.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/web.py) | 正常常驻（8957 端口），已暴露 `markets`、`rankings` 等只读端点 | **平滑扩展** | 复用 `/api/seo/v1/snapshots/<id>/...` 合同，新增 `competitors`（竞品 SOV 聚合）与 `rank-trends`（按国家/分组/设备趋势）两个只读端点，并支持 CSV 导出含排名摘要。 |
| [app.mjs](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/ui-system/modules/seo/app.mjs)、[model.mjs](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/ui-system/modules/seo/model.mjs)、[index.html](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/ui-system/modules/seo/index.html)、[seo.css](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/ui-system/modules/seo/seo.css) | 已有三段总览 + 国家矩阵占位 + 日程 + 来源，但国家矩阵仍硬编码旧 7 品牌、无双端切换、无竞品 SOV、无排名趋势图 | **重点交互升级** | 沿用原生无框架轻量架构、FS 统一导航与深浅主题；全面升级国家竞争矩阵、补齐 Reino 缺失的「竞品格局」与「排名×流量联动趋势」，加外链直达 Reino 改词。 |
| [pages.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/pages.py)、[ai_bridge.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/mmoexp_google_data/seo/ai_bridge.py) | 未配置 / 未接线（半废弃感的主要来源之一） | **Phase 3 按需启用** | 不把 AI 接线作为上线前置，先交付纯确定性的排名+流量+竞品闭环；Phase 3 再用 Reino 桌面 `hit_url` 驱动 `pages.py` 做核心落地页健康巡检。 |

### 3.3 数据采集与存储技术架构

```mermaid
flowchart LR
    subgraph Reino["Reino 全球排名看板 (Supabase + DataForSEO)"]
        CFG["词库配置前台\n项目/国家/分组/关键词"] --> CRON["每日 03:00 CST\n自动同步 DataForSEO\n双端 Top20"]
        CRON --> DB["rank_observations\n桌面+移动+全量 serp_items"]
    end

    subgraph FS187["187 服务器 · fs-seo-daily.timer (每日 03:20 CST)"]
        direction TB
        PULL["reino_serp.py 只读拉取器\n(仅 GET /rest/v1/*, 绝不触发同步)"]
        GSC["GSC / GA4 / Admin / Orders\n(含新增国家粒度 GSC)"]
        CLEAN["清洗归一化层\n• 取 rankGroup 自然位次\n• 计算 effective_depth\n• 归一化竞品主域\n• 过滤伪 URL / 保留 failed"]
        CORE[("core.db\n工作库 90天排名+35天基础")]
        SNAP[("snapshots/seo-YYYY-MM-DD.sqlite\n不可变只读快照")]
        PULL --> CLEAN
        GSC --> CORE
        CLEAN --> CORE
        CORE --> SNAP
    end

    subgraph Consumers["白天统一只读消费（零回源）"]
        UI["FS SEO 监控台\n/dashboard/analytics/seo/"]
        WEEK["FC 项目周复盘\nfc-project-review"]
        MONTH["FC27 月报 & 改版审计\nfc27-monthly / growth-audit"]
        HERMES["Hermes 只读连接器\n(按需取证分析)"]
    end

    DB -. "HTTPS GET + 受控只读凭据" .-> PULL
    SNAP --> UI
    SNAP --> WEEK
    SNAP --> MONTH
    SNAP --> HERMES
```

**关键工程契约（严守 FS 安全与口径红线）**：
1. **严格单向只读，FS 绝不调用 `serp-rank-check`**：
   - FS 夜间批次只通过 `GET /rest/v1/*` 读取 Reino 已抓取好的观测结果，不消耗额外 DataForSEO 费用、不写回 Reino、不改变 Reino 配置。
   - **时间窗对齐**：Reino 在 03:00 CST 启动，150 词约需 15～20 分钟；建议 `fs-seo-daily.timer` 先执行 GSC/GA4/Admin/Orders（约 2～5 分钟），**最后再拉取 Reino**（约 03:25+ CST，或支持若 Reino `sync_last_run_at` 尚未到当日 03:00 则稍候至最多 03:45 再读，仍未完成则按实保留昨日观测并标 `stale/partial`，绝不阻塞基础快照发布）。
   - **日期契约对齐**：Reino 03:00 采到的是当日 `T` 的实时点观测（`report_date = T`）；与现行 [SPEC.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/docs/planning/seo-daily-four-games-20261104/SPEC.md) 的「昨日业务日 `D = T-1`」严格区分——快照内**明确标注 `observation_date = T`（今日 03:00 实时排名）与 `report_date = T-1`（昨日经营指标）**，不在界面混淆两个日期；同时支持回补拉取 Reino 近 30～60 天已有真实历史（过滤掉 `10-07/10-08` 种子数据，仅同步真实抓取日）。
2. **凭据隔离**：
   - 187 宿主机 `/etc/fs-seo/reino.env`（`root:root 0600`，不进仓库、不进备份归档、Web 进程不加载）保存 Reino 登录凭据及 Supabase Base URL / Publishable Key。
   - `reino_serp.py` 仅在夜间 worker 进程内存中使用短期 JWT，不打印至日志或回执。
3. **竞品域名归并字典与清洗规则**：
   - 解决实测发现的竞品多域名分裂问题，在 FS 配置表维护可维护的**竞品品牌映射字典**：
     - `LootBar` ← `lootbar.gg`, `lootbar.com`（实测法/英移动均出 `.com`！）
     - `U7BUY` ← `u7buy.com`, `u7buyut.com`（实测英国移动同页出现两个域名！）
     - `MMOGA` ← `mmoga.de`, `mmoga.fr`, `mmoga.com`, `mmoga.co.uk`
     - `IGGM` ← `iggm.com`｜`U4GM` ← `u4gm.com`｜`Eldorado` ← `eldorado.gg`｜`G2G` ← `g2g.com`｜`G2A` ← `g2a.com`｜`Kinguin` ← `kinguin.net`｜`Overgear` ← `overgear.com`｜`CoinLooting` ← `coinlooting.com`｜`SuperCoinsy` ← `supercoinsy.com`
   - 对未进白名单的新冒头高排名域名（如 `b22coins.com`、`futshopuk.com`、`ldshop.gg`），自动归入「其他新晋竞品 Top 榜」暴露出来，不悄悄丢弃！
   - 对桌面 `hit_url` 做清洗：含空格或明显面包屑文本标 `url_kind='breadcrumb'`（仅展示不自动抓取），标准路径标 `url_kind='exact'`；移动端固定标 `url_kind='root_only'`。

### 3.4 FS SEO 看板页面交互与信息架构设计（定向交互规格）

延续 `/dashboard/analytics/seo/` 现有的轻量原生架构与 [FS 界面规范](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/docs/agents/fs-ui.md)（支持深浅主题、390px 手机端无横向溢出、键盘可访问、涨红跌绿语义），将顶部主标签重组为 **4 个高价值视图**（保留旧 tab URL 兼容）：

1. **「经营全景」（默认首页）**：
   - **顶部控制条**：游戏切换（`FC27 / D4 / Aion2 / WowForever`）+ 设备切换胶囊（**默认 `Mobile（主流量）`** / `Desktop` / `双端对比`）+ 右侧轻量外链「前往 Reino 管理词库 ↗」+ 导出 CSV。
   - **第一屏 · 四段信号条**：在原有「需求（GSC 展示）→ 搜索（GSC 点击）→ 成交（GA4+Admin 预估/ES 实归因）」最前端增加 **「曝光位（Reino Top10 / Top3 覆盖率 + 较 7 日变化）」**，用 1 眼看穿整条链路断在哪里。
   - **第二屏 · 国家 × 词组热力矩阵**（彻底改造原静态八国占位卡）：
     - 行 = 国家（按 T1→T2→T3 排序），列 = `coins-core / coins-buy / coins-cheap / coins-platform / items-players` + 同期该国 GSC 点击（Phase 2 接入）。
     - 单元格展示 **Top10 命中数/有效词数 + 最佳名次（如 `#3`）+ 7 日位移徽标（上升红 `↑2` / 下降绿 `↓4`，失败标灰 `采败`）**；点击任意国家行直接展开该国逐词明细抽屉（含双端名次、前 3 竞品、桌面落地页 URL 及是否偏离主商品页标记）。
   - **第三屏 · 确定性规则告警中心**：展示程序算出的高优异常（带“影响国家 + 具体词 + 证据日期 + 建议找谁查”），一眼可复制到周会待办。
2. **「竞品格局（SOV）」**（全新视图，补齐 Reino 未启用的「竞品对比」）：
   - 筛选器：国家（全部 T1 / 单国）、词组、设备（Mobile / Desktop）、日期（今日 / 近 7 日均值）。
   - **品牌占位份额榜（Share of Voice）**：基于 Reino `serp_items` 计算各品牌在 Top3 / Top10 席位中的出现频次与加权可见度得分（#1 权重最高，#10 最低），把 MMOEXP 与 U7BUY / LootBar / IGGM / Eldorado / G2G / MMOGA 并排对照，并单列「新晋异动域名榜」。
   - **关键词级逐词竞品对阵表**：行 = 关键词，列 = MMOEXP + 当国 Top5 竞品真实名次，缺失标「未在前 N 名」，失败标灰。
3. **「趋势与归因」**（全新视图，补齐 Reino 未启用的「历史趋势」）：
   - 筛选器：国家 + 词组/单词 + 窗口（30 天 / 90 天）。
   - **上下联动双图**：上方为 Reino 排名走势（Top10 覆盖率或单词双端名次折线，Y 轴第 1 名在顶部，缺日断开不补零）；下方同步对齐时间轴展示同国家 GSC 点击/展示走势（标注太平洋源日差异）与重要游戏/运营事件节点（复用现有 `calendar`）。
   - 直观回答核心经营问题：**点击下跌到底是因为排名掉了，还是排名没掉但市场搜索盘子萎缩了？**
4. **「数据来源与明细」**（整合原「数据来源」「每日明细」「页面健康」「AI 开关」）：
   - 展示 Reino 上游状态（最近同步时间 `sync_last_run_at`、抓取深度 `crawl_depth`、当日有效率/失败词清单）+ GSC/GA4/Admin/Orders 覆盖日历 + 快照 `snapshot_id / facts_hash` 验真 + 完整分页下钻与 CSV 导出。

### 3.5 与周报 / 月报 / 增长审计的结合方式

避免改造完又变成“只有点进 SEO 页面才看得到”的孤岛，直接接入 3 条现有高频经营消费链路：

| 消费场景 | 现有入口文件 | 接入方式（只读消费 FS SEO 已发布快照） | 产出价值 |
|---|---|---|---|
| **FC 项目周复盘** | [releases/fs-dashboard/fc-project-review/traffic.py](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/fc-project-review/traffic.py) | 读取本周截止日 vs 上周同星期日的 FS SEO 快照 `serp` 聚合（T1 五国 Mobile/Desktop Top10 覆盖、最大掉榜 Top5 词、Top3 竞品 SOV 变化），并入 `traffic-evidence.json` | 周报不再只写“法国 GSC 点击掉了 93%”，而是直接写清**“法国移动核心词已被 U7BUY/Eldorado/LootBar/IGGM 占满前 4，MMOEXP 掉出 Top10”**，直接生成给 SEO 负责人的精确核查单。 |
| **FC27 月报** | [knowledge/reporting/fc27-monthly/DATA.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/knowledge/reporting/fc27-monthly/DATA.md) & [REPORT.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/knowledge/reporting/fc27-monthly/REPORT.md) | 月报自然搜索章节增加 Reino 30 天维度：各国 Top10 稳定率、第二页冲刺词池（#11～#20）、竞品月度份额位移，配合 GA4 购买信号排定下月多语种 SEO 优先级 | 让月报的“下月多语种投入取舍”有硬排名与竞品格局依据，而非仅凭单一页浏览量拍脑袋。 |
| **改版/SEO 增长审计 & Hermes 取数** | [.agents/skills/fc-growth-page-audit/SKILL.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/.agents/skills/fc-growth-page-audit/SKILL.md) & FS 统一只读连接器 | 注册只读数据源 `seo.rankings_snapshot`（按 `game / start / end / country / device` 返回脱敏聚合），供 Hermes 与审计脚本做改版前后 Pre14 vs Post14 固定词排名对照 | 消除 GSC 平均排名受长尾词增减漂移的假象，精确判断改版/发活动页/调 JSON-LD 到底伤没伤核心词排名。 |

### 3.6 分期实施路线与每期验收条件

遵循 FS 最小充分实现与先止血后扩张原则，分 3 期推进：

#### Phase 1：止血接通（预计 1 周内，最高优先级）
- **实施范围**：
  1. **Reino 词库与账号治理**：落实正式账号/工作区（或明确过渡方案），按 2.2 节在 Reino 配好首批 FC27 词表（98 词，清理/隔离旧 FC26 词），确认 03:00 自动同步跑通无超时。
  2. **FS 后端接入 `reino_serp.py`**：新增只读适配器取代 Bright Data 作为默认 `serp` 来源（保留配置切换开关）；实现 `rankGroup` 自然位次解析、真实 `effective_depth`、`failed` 隔离、竞品域名归并字典、以及 187 受控凭据读取；`core.db` 排名历史保留延长至 90 天。
  3. **FS 前端国家矩阵升级**：支持 Mobile（默认）/ Desktop 切换、按分组汇总、7 日涨跌徽标、逐词展开查看前 3 竞品与桌面落地页 URL，以及「前往 Reino 管理词库 ↗」入口。
- **验收条件**：
  - 单元测试 + 183 隔离环境回归通过（覆盖空结果、深度不足 5～9 条、移动端根域 URL、桌面伪面包屑 URL、`failed` 不计掉榜、无凭据冷启动不阻断基础快照）。
  - 187 连续 **3 个自然周期**（03:00 Reino → 03:20 FS）自动跑通并发布不可变快照：FC27 有效率 ≥90%（对比旧 Bright Data 仅 8% `found`），白天刷新/重启 0 外部回源请求。
  - 凭据核查：仓库、快照、CSV、日志中 0 明文密码/JWT/Cookie。

#### Phase 2：经营闭环与周/月报融合（预计第 2～3 周）
- **实施范围**：
  1. **补齐国家粒度 GSC**：在 `sources.py` 新增 12 国×日轻量 GSC 聚合，与 Reino 国家排名打通。
  2. **FS 前端上线「竞品格局（SOV）」与「趋势与归因」双视图**：补齐 Reino 缺失的两大核心分析模块；同步升级 `rules.py` 上线 4 条确定性排名异常提醒。
  3. **打通周报/月报/Hermes 消费**：`fc-project-review/traffic.py` 接入 FS SEO 快照排名摘要；更新 `fc27-monthly/DATA.md` 口径文档；暴露只读连接器方法供 Hermes 复盘直读。
  4. **下线清理**：确认 Reino 稳定满 7 个自然周期后，正式关闭旧 Bright Data SERP 配置。
- **验收条件**：
  - 真实生成 1 份包含「Reino 排名变化 + 竞品 SOV + GSC 国家点击对照 + SEO 负责人核查清单」的 FC27 周复盘报告，且数据可 100% 溯源回对应 `snapshot_id / facts_hash`。
  - 前端 390px 手机端无横向溢出、深浅主题可读、键盘导航正常、缺日曲线断开不补零。

#### Phase 3：多游戏扩展与技术协同深化（按需排期）
- **实施范围**：
  1. 在 Reino 补全 `D4`、`AION2`、`WOW_FOREVER` 主力国词库（各 12～16 词），FS 看板四游戏全面激活。
  2. 启用 `pages.py` 轻量页面探测：自动读取 Reino 桌面端 `url_kind='exact'` 的真实命中页 + FC27 核心商品页，每日检测 HTTP 状态码、Title/H1、Canonical 与站内互抢变化。
  3. 联动内部技术团队优化 Reino 底层能力（见第四部分待推进清单）。
- **验收条件**：四游戏在 FS SEO 看板均有真实双端排名与页面健康监测，无人工重复维护词表。

---

## 四、风险清单与待吴律拍板的问题

### 4.1 主要风险与缓解措施

| 风险类别 | 具体风险 | 严重度 | 缓解措施 |
|---|---|---|---|
| **账号与数据安全** | 继续使用登录页公开测试账号 `admin@ranker.app` 录入生产词库，随时可能被他人误删、篡改或被系统重置 | **高** | Phase 1 前即向技术团队申请正式工作区 + 个人正式账号（管理员/编辑）+ FS 专用 `viewer` 只读账号；FS 侧凭据仅放 187 `root 0600` 文件。 |
| **大词表超时与失败率** | 扩充到 150 词后，03:00 自动同步可能撞 Supabase Edge Function 墙钟超时导致后半段遗漏，或部分长尾词反复 `failed` | **高** | 上线前向技术侧核实定时任务是否支持分批续跑；首批词表严格用 GSC 真实有曝光词筛选；FS 看板监控当日失败率 >15% 单独报质量告警，不误判掉榜。 |
| **成本失控** | 管理员账号当前不扣积分，团队若无节制加词或把 `crawl_depth` 盲目调到 100，会导致技术侧 DataForSEO 账单飙升 | **中** | 制定词量红线（首批 ≤150 词，总上限 ≤250 词）与深度红线（`crawl_depth ≤ 20`）；每月在 FS「数据来源」页自动核算 `词数 × 2 × 同步天数` 预估查询量，与技术侧账单对账。 |
| **上游 Schema / URL 变动** | Reino 是内部自研工具，前端/表结构升级或 Supabase 字段变更可能导致 FS 拉取器报错 | **中** | `reino_serp.py` 做严格 Schema 校验与故障隔离——上游接口异常时仅把 `serp` 来源标 `failed/stale` 并保留上一有效日样本，**绝不阻塞 GSC/GA4/Admin/Orders 主快照发布**。 |
| **口径误读** | 移动端 `url` 被截断为根域、桌面端有伪面包屑 URL、`depth=10` 实返不足 10 条，容易引发错误归因 | **中** | 在 FS 清洗层强制区分 `rankGroup`（自然位次）、`effective_depth` 和 `url_kind`；所有图表与周报严格区分“桌面落地页”与“移动域名级排名”。 |

### 4.2 需要吴律拍板的 6 个决策项

为便于尽快进入协作施工，请吴律对以下 6 项给出最终选择（括号内为本方案推荐选项）：

1. **账号与工作区治理（推荐：向技术团队申请正式工作区 + FS 专用只读账号）**
   - 选项 A（推荐）：找技术团队开一个正式内部工作区，给吴律/SEO 负责人配编辑账号，另给 187 FS 服务配 1 个 `viewer` 只读账号（彻底停用公开测试账号 `admin@ranker.app` 录生产数据）。
   - 选项 B：先在现有工作区试跑 1 周验证效果，确认长期使用后再迁移正式账号（风险：公开测试账号可能被他人误操作）。
2. **抓取深度 `crawl_depth` 设置（推荐：调整为 `20`）**
   - 选项 A（推荐）：把 `crawl_depth` 从 10 调为 **20（前两页）**——当前 MMOEXP 大量核心词在 10 名以外，调到 20 才能看到“第 11～15 名冲刺机会区”和真实跌落幅度，成本增幅可控。
   - 选项 B：维持 **10（仅首页）**，最省 DataForSEO 成本，但未进前 10 一律显示未上榜，无法区分“差一点进首页”还是“彻底降权”。
3. **首批词库启动范围（推荐：Phase 1 先配 FC27 98 词跑通，Phase 3 扩四游戏）**
   - 选项 A（推荐）：Phase 1 聚焦 **FC27（12 国约 98 词）**，最快验证 03:00→03:20 链路、排名归因与周复盘价值，稳定后再补 D4/Aion2/WowForever。
   - 选项 B：Phase 1 一次性配齐 **四游戏（约 146 词）**，一步到位但前期需同步核对 4 款游戏的 GSC 词表。
4. **Reino 现有 FC 项目中 17 个 FC26 旧词的处理（推荐：单独归档或迁至 `FC26-Legacy`）**
   - 选项 A（推荐）：新建干净的 `FC27` 项目（或将旧 FC26 词移出/归档），避免旧代际词稀释 FC27 Top10 覆盖率与每日查询额度。
   - 选项 B：保留在同项目下、改归入 `fc26-legacy` 分组继续观察。
5. **FS 现有 Bright Data SERP 通道去留（推荐：Reino 稳定跑满 7 个自然周期后下线停用）**
   - 选项 A（推荐）：Reino 接入并稳定 7 天后关闭 Bright Data 配置，释放夜间任务耗时与维护负担。
   - 选项 B：保留 Bright Data 仅作极少量 US 桌面交叉校验（如每天 3 词）。
6. **需协调内部技术团队确认/配合的 3 件事（请授权是否由我们整理清单对接技术侧）**
   - ① 确认 03:00 自动定时任务在 150 词 + `depth=20` 下是否自动分批不超时，以及 DataForSEO 月预算上限；
   - ② 推动修复 2 个已知小 Bug：移动端 `serp_items[].url` 保留完整落地页 URL（不截断为根域）、以及传 `device:"desktop"` 时不要把 `mobile_state` 错写成 `failed`；
   - ③ 确认 Reino 未来是否计划启用侧栏「历史趋势/竞品对比」——若技术侧近期不排期，由 FS 侧全面承接这两块展示最为划算。
