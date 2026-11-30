# 施工规格：FS SEO 板块接入 Reino 排名（P1～P3）

业务方案与口径以 [PLAN.md](PLAN.md) 为准，工具事实见 [FACTS.md](FACTS.md)。本文件是给实现方（Codex）的施工合同，共分 3 个 PR，按顺序完成。所有改动在现有 `mmoexp_google_data/seo/` 与 `ui-system/modules/seo/` 内进行，沿用 [README](../../../mmoexp_google_data/seo/README.md) 中的夜间批次、不可变快照、权限、发布器、备份和回滚合同，不新建模块。

## 通用约束

- **Reino 只读**：FS 只调 `POST /auth/v1/token?grant_type=password`（登录）和 `GET /rest/v1/*`。**禁止**调用 `/functions/v1/*`，禁止对 Reino 表做 POST、PATCH 或 DELETE。
- **凭据**：从环境变量 `REINO_SUPABASE_URL`、`REINO_PUBLISHABLE_KEY`、`REINO_EMAIL`、`REINO_PASSWORD` 读取。187 上的文件是 `/etc/fs-seo/reino.env`（已存在，root 0600），**只给 daily unit 加载**，web unit 不加载。token 只存在于进程内存；凭据和 token 不得出现在日志、回执、快照、CSV 或仓库中。
- **故障隔离**：Reino 登录失败、超时、表结构变化或当日数据未就绪时，`reino` 源标为 partial 或 failed，并保留失败游标；GSC、GA4、Admin、订单的快照**照常发布**。沿用现有的 `admit()` 资源保护和夜间收尾时间。
- **范围**：只做 FC27，即 Reino 中名为 `FC27` 的项目；配置里可以列出多个项目名，但本期只配这一个。
- **技能**：实现时使用 `$mattpocock-skills:tdd`（先写失败测试），排查问题用 `$mattpocock-skills:diagnosing-bugs`，提交前用 `$mattpocock-skills:code-review` 自审。
- 测试：`python -X utf8 -m unittest discover -s mmoexp_google_data/seo/tests -v`、`node ui-system/modules/seo/test_*.cjs`，并接入 pr-fast 的 seo-daily 组。真实 Reino 数据只用于手工核对，测试一律用夹具。

## PR-A：后端接入、指标、告警与推送

### A1. `seo/reino.py`：Reino 来源
- 配置示例（`sources.reino`）：`{"enabled": true, "projects": ["FC27"], "game": "FC27", "history_start": "2026-10-30", "revisit_days": 3, "ready_deadline": "03:45", "brands": {...}}`。
- 流程：
  1. 登录。
  2. 读 `profiles.sync_last_run_at`：如果早于当天北京时间 03:00，就每 2 分钟重查一次，最多等到 `ready_deadline`；仍未完成，则本次只发布已有日期，当日标 partial。
  3. 按项目名查 `projects`。
  4. 读 `project_countries`、`keyword_groups`、`keywords`，**包括已归档的**，以便为历史数据保留标签。
  5. 按 `report_date >= 游标 - revisit_days` 分页（limit/offset，每页 1000）读取 `rank_observations`。首次运行从 `history_start` 开始回补；`history_start` 之前是种子演示数据，一律排除。
- 写入：facts 表，`source='reino'`、`game='FC27'`、`source_date=report_date`、`row_key=keyword_id`。payload 包含：

  ```json
  {"country": "de", "language": "de", "group": "coins-buy", "keyword": "fc27 coins kaufen", "keyword_archived": false,
   "sampled_at": "...",
   "desktop": {"state": "valid|failed|null", "rank": 2, "rank_abs": 2, "url": "...", "url_kind": "exact|breadcrumb|root_only|none",
               "effective_depth": 10, "competitors": [{"brand": "U7BUY", "domain": "u7buy.com", "rank": 1, "rank_abs": 1}]},
   "mobile": {}}
  ```

  `mobile` 的结构与 `desktop` 相同。
- 清洗规则：
  - **名次一律取 `rankGroup`**（自然名次）存为 `rank`，绝对位次另存为 `rank_abs`。
  - 判断 MMOEXP 是否命中，只看 `serp_items` 中域名是否等于 `mmoexp.com` 或其子域名，不依赖 `rank` 和 `hit_url` 字段。
  - 未命中时 `rank=null`，`effective_depth=len(items)`。
  - `state=failed` 原样保留，不能当作“未上榜”。
  - `url_kind`：含空格或非法路径的记为 `breadcrumb`；只有根路径的记为 `root_only`（移动端常见）；其余记为 `exact`。
- **竞品品牌归并表**放在配置中，初始内容：

  | 品牌 | 域名 |
  |---|---|
  | MMOEXP | mmoexp.com |
  | U7BUY | u7buy.com、u7buyut.com |
  | LootBar | lootbar.gg、lootbar.com |
  | G2G | g2g.com |
  | Eldorado | eldorado.gg |
  | IGGM | iggm.com |
  | U4GM | u4gm.com |
  | Overgear | overgear.com |
  | PlayerAuctions | playerauctions.com |
  | G2A | g2a.com |
  | Kinguin | kinguin.net |
  | MMOGA | mmoga.de、mmoga.fr、mmoga.com、mmoga.co.uk |
  | BuyFifaCoins | buyfifacoins.com |
  | FUTCoin | futcoin.net |
  | CoinLooting | coinlooting.com |
  | SuperCoinsy | supercoinsy.com |

  不在表中的域名按注册域原样保留，不能丢弃。
- 保留期：`reino` 事实保留 **400 天**，作为 `cleanup_owned_data` 的例外，其他来源仍按 35 天。备份体积要计入现有资源预算。

### A2. 停用 Bright Data
- `config.187-calibrated.json` 和部署配置中设 `serp.enabled=false`。`serp.py` 代码保留，历史 `serp` 事实保留只读。
- 新安装及发布配置去掉 daily unit 对 `brightdata.env` 的依赖，或保留为可选文件，二选一，以最小改动为准。

### A3. GSC 细粒度
在现有 GSC 来源旁新增三类汇总，范围与现有 FC27 页面口径一致，复用 `path_expression`，日期、时区和迟到修订规则沿用现行合同：
- `gsc_country`：国家 × 日，指标为点击、曝光、平均排名。
- `gsc_device`：设备 × 日。
- `gsc_query`：查询词 × 国家 × 日，**只保留与 Reino 已监控关键词标准化后相同的查询词**，并对 regex 长度分批处理。

### A4. 指标（在 `snapshot.py` 发布前计算并冻结）
按 日期 × 国家 × 分组 × 设备 计算：
- 已监控词数、有效数、失败数；前 3、前 10、前 20 的词数。
- **能见度**（0～100）= Σ ctr(rank) × w ÷ Σ w × 100。点击率曲线：1→0.28、2→0.15、3→0.11、4→0.08、5→0.06、6→0.05、7→0.04、8→0.03、9→0.025、10→0.02、11～20→0.01、排名之外→0。权重 w 取该词同国家近 28 天 GSC 曝光，没有数据时 w=1。失败的词不进分子也不进分母。
- **竞品份额**：用同一公式计算每个品牌的能见度占比。
- 每个词的 7 日中位名次，以及对比前 7 日中位的变化。

### A5. 规则（`rules.py`）
只在有效数据上判定，失败日不计入“连续”天数：
- R1：`coins-core` 或 `coins-buy` 组的词，近 7 天内曾进前十，最近连续 2 个有效日都不在前十。
- R2：7 日中位名次比前 7 日恶化 3 名及以上，且当前在前二十以内或刚掉出。
- R3：MMOEXP 桌面端 `exact` 命中网址的路径，连续 2 天与此前 7 天的主要路径不同。
- R4：当日 Reino 失败率超过 15%（数据质量提醒，不算掉排）。
- R5：发布时 Reino 当日数据缺失（陈旧）。

每条告警包含：规则、国家、分组、词、设备、证据日期、前后数值、建议找谁查（SEO 负责人）。

### A6. 钉钉推送（`seo/notify.py`，以及新的 `fs-seo-notify.timer`，每天北京时间 09:30）
- 读取当天已发布快照中的告警，汇总成**一条** markdown 消息：最多 15 条，按 R1→R5 排序，末尾附 FS 页面链接。推送失败不影响任何快照。
- 配置文件 `/etc/fs-seo/notify.json`（root 0600），字段为 `{"enabled": false, "group": "...", "webhook": "https://oapi.dingtalk.com/robot/send?access_token=...", "secret": "..."}`。**`enabled` 默认 false，文件不存在时视为关闭**；加签算法参考 `ops/hooks/hooks_notifier.py`，但不要复用它的群名限制。
- 去重：在控制库记录已发送的（日期、规则、词、设备），同一条只发一次；同一天重跑不重复发送。
- 白天只读已发布的快照，不回源采集。只在 notify unit 中加载 `notify.json`。

### A7. 只读 API（沿用现有快照接口前缀、权限和分页约定）
新增端点：
- `rank-overview`：各国能见度、前 3/10/20 词数、周环比，按设备区分。
- `rank-matrix`：国家 × 分组。
- `rank-keywords`：逐词明细，支持分页和按国家、分组、设备、关键字筛选。
- `competitors`：竞品份额，以及“新冒头”域名。
- `rank-trends`：按国家、分组或词，窗口 30 或 90 天，同时返回同国 GSC 点击和曝光；缺失的日期返回 null。
- `alerts`、`reino-health`：上次同步时间、深度、有效率、失败词。

CSV 导出包含排名明细。另外在 FS 数据连接器（`fs_query_data` 的目录，`seo` 模块）中登记对应的只读操作，供周报和月报的 AI 直接取数，并标注口径：名次为自然名次，深度和设备注明。

### A8. 发布
- 沿用 `prepare.py`、`release.py` 和原发布器。daily unit 加 `EnvironmentFile=-/etc/fs-seo/reino.env`；新增 notify service 和 timer。
- PR 描述中写清部署步骤和回滚方法；部署由主控执行。

### PR-A 验收
- 单元测试覆盖：
  - 深度不足（5～10 条）
  - 移动端只有根域名
  - 桌面端面包屑网址
  - `failed` 不算掉排
  - 种子日期被排除
  - Reino 登录 401 或超时后，其他快照照常发布
  - 无凭据冷启动
  - 当日未就绪时等待到截止时间，仍未就绪标 partial
  - 回补游标与 3 天重读
  - 品牌归并
  - 能见度与份额计算
  - R1～R5 各至少一个正例和一个反例
  - 推送去重和关闭状态
  - 凭据不出现在任何输出中
- pr-fast 通过。

## PR-B：页面与行动台

页面放在 `ui-system/modules/seo/`，旧页签地址保持可用。设计遵循 FS 卡片式：每张卡一句结论加一行“怎么读”；支持深浅主题；390px 手机宽度下没有横向滚动；可用键盘操作。
1. **经营全景**（默认）：
   - 设备切换，**默认移动端**；
   - 一条链：排名（能见度、前十覆盖）→ GSC 曝光和点击 → 自然搜索会话和购买 → 预估成交；
   - 国家 × 分组热力图，每格显示前十词数、最佳名次、7 日涨跌，失败显示为灰；点开可看逐词明细（两端名次、前 3 名竞品、桌面落地页、是否偏离主商品页）；
   - 告警中心；
   - “去 Reino 改词”外链：`https://rank.reino.gg/projects/<FC27 项目 id>/board`。
2. **竞品格局**：品牌份额榜（前 3 / 前 10）、新冒头竞品榜、逐词对阵表（MMOEXP 对当国前 5 名）。
3. **趋势与归因**：上下两张图共用时间轴，上图是排名走势，下图是同国 GSC 点击和曝光，并标出现有游戏日程。缺失的日期断开，不补 0。
4. **行动与来源**：
   - **行动台**：登记 SEO 动作，字段为日期、国家、分组或词、页面、动作类型、备注、负责人。写入独立控制库，沿用现有的编辑权限、同站 Origin 和 revision 校验。
   - 效果评估：动作满 14 天和 28 天时，快照中自动计算“处理组”（动作涉及的词）与“对照组”（同国家未被任何动作涉及的词）的 7 日中位名次变化之差，以及同期同国 GSC 点击变化。结论分三档：有效（差值 ≤ -2 名）、无明显变化、变差（差值 ≥ +2 名）。
   - Reino 同步健康、各来源覆盖、快照校验、CSV 导出。

### PR-B 验收
- Node 测试和浏览器测试（参见本机 playwright shim 的约定）。
- 深浅主题、390px 宽度读回。
- 行动台写入后，刷新页面仍在；无编辑权限时被拒。

## PR-C：复盘接入

- `releases/fs-dashboard/fc-project-review/` 周复盘的流量证据里，加入排名摘要：各国能见度周环比、掉出或新进前十的词、竞品份额变化前 3 名。
- 更新 `.agents/skills/fc-growth-page-audit`、`knowledge/reporting/fc27-monthly/DATA.md` 及相关报告技能：自然搜索部分先读 FS 排名数据（数据连接器的 `seo` 排名操作），再下钻 GSC；写明口径（自然名次、深度 20、桌面和移动、失败不算掉排）。改完运行 `python tools/sync_agent_skills.py --apply`。
- 验收：用真实快照生成一段周报 SEO 小节样例，放在 PR 描述里。
