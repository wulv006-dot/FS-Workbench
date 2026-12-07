# FS四游戏SEO日更基础

维护源：本目录及 `ui-system/modules/seo/`。唯一技术方案：`docs/planning/seo-daily-four-games-20261104/SPEC.md`。当前现场、用户成交预估口径与真实验收状态见同目录BASELINE/PROGRESS。

基础不导入AI桥接、模型SDK，不等待Hermes。GSC/GA4直接复用原受控身份，Admin直接调用现有 `site_summary.collect` 的MMOEXP原生汇总。使用GA4 `ecommercePurchases` × 同日/游戏/主站Admin `customer_price`，标记预估；不是逐单核验金额，不重新计算客单价。缺来源留空，源日/时区不改名。

`runtime.py` 是唯一批次入口；四游戏按最新日期轮转，历史窗口30日、近期14日小汇总修订，失败/游标保留。白天调用在初始化凭据与工作库前返回，不回源。`snapshot.py` 在发布前生成指标和规则，只输出截止昨日合格日期的新SQLite包，之后只读。HTTP宿主在原FS数据分析前缀下复核FS Cookie，不采信身份头；开关独立控制库，校验原edit权限、同站Origin和revision。

## 相关检查

    python -X utf8 -m unittest discover -s mmoexp_google_data/seo/tests -v
    node ui-system/modules/seo/test_model.cjs
    node ui-system/modules/seo/test_ui.cjs

正式CI使用现有pr-fast的seo-daily组。隔离Linux验证优先183；不停止共享Hermes或RPG，不拿183现代SQLite通过冒充187旧SQLite已验。浏览器测试需要现有Playwright环境，数字是独立测试夹具。

## 配置和候选

config.example.json故意没有资源基线；不凭默认数值启动生产采集。config.187-calibrated.json采用本轮现场样本及余量，包含正常预警/运行/应急与宿主保留，已用于187基础安装；首夜实际峰值及后续观察边界见ACCEPTANCE-20261105.md。HTTP响应和临时制作空间有充分有限余量；没有200请求、5天/10分钟或240秒业务硬限。

候选构建输入为本次只读获取的baseline哈希、现役formal路由、navigation.json及校准配置。输出目录须不存在：

    python -m mmoexp_google_data.seo.prepare --baseline BASELINE.json --formal FORMAL.conf --navigation NAVIGATION.json --config mmoexp_google_data/seo/config.187-calibrated.json --output NEW_STAGE

构建只追加SEO路由与导航项，不替换旧壳或整个导航；沿用仓库原FS发布器SHA256 5548d9c8411eb5bb888672b0e58246bfd9043a5e519decb1f8407d2da9e71357 的锁、CAS、私有备份、原ID对账和回滚。新资产/代码独立不可变目录；SEO web 独立运行。北京时间 02:30 的 Reino 预同步、03:20 的四游戏日批、09:30 的只读快照通知各有独立 service/timer，三个 timer 均为 Persistent=false。新安装AI默认全关，已保存选择留在独立控制库，不随发布覆盖。

SEO 主导航为经营全景、竞品格局、趋势与归因、行动与来源。FC27 默认移动端，可切桌面或双端；其他游戏和旧快照保留经营数据。旧 `tab=timeline/sources/rankings/pages/orders/ai/history` 地址仍可用。所有分析卡、CSV、日程绑定同一已发布快照；无快照也可独立打开 AI 设置。看板不回源、补采、模拟名次或改写源日。

**行动台合同**：`GET/PATCH .../api/v1/actions` 只读写 FS 独立控制目录中的 `rank-actions.db`，不写 Reino 或快照。仅 FC27；编辑权限、Cookie、同站 Origin、JSON 校验沿用开关路径。PATCH 提交 `expected_revision` 与单个 `action`（日期、国家、词组/关键词二选一、页面、动作类型、负责人、备注）。登记日期默认当前北京业务日，不随正在查看的快照改变。写入后按 UUID 和该行 revision 双重读回；409 或结果未知先读回，不能盲重放。动作编号、验证的编辑者与登记时间持久化。备份/回滚应保留独立控制库。

**效果**：`snapshots/{id}/action-effects?game=FC27`。夜间取动作前 7 天和满 14／28 天前的最后 7 个完整源日，分设备配对同国同词，先算每词两个窗口的自然名次中位数之差，再取各组词变化的中位数。处理组为动作词或组；对照排除同国本次评估时已登记的所有动作词和组。失败不计，未上榜只知实际深度下界；中位数不能确定时不用于比较。每个可比词在两个窗口分别至少有 3 个有效源日。页面列处理组及对照组去重后的前 / 后有效天数。任一组无可比词则数据不足；两组都有可比词才判定：差 ≤ −2 有效、≥ +2 变差，其余无明显变化。同步附同国 GSC 点击总量之差，任一窗口缺日留空；成熟结论和已取得的点击证据沿快照保留，晚到的点击可在新快照补齐。单条不可计算的旧动作标为 unavailable，不妨碍其他动作。行动控制库不可读只令本次评估 unavailable，不影响其余来源。

只读授权不自动包含生产安装；已获本轮安装范围授权后，从本机既有入口暂存，核本批manifest和实际CAS，并顺序执行 `python release.py inspect`、`python release.py apply MANIFEST_SHA nav-YYYYMMDDTHHMMSSZ`。apply会启动SEO web及未来自然timer，不手动触发日报；执行前重新确认CAS、端口、资源、主业务服务和时区。部署异常沿原批journal/manifest核对后回滚，禁止换ID盲重放。回滚格式 `python release.py rollback BACKUP_DIR MANIFEST_SHA`，只还原本批代码/路由/SEO单元，不还原业务数据库或用户开关。

## 维护和恢复

Reino 排名事实保留 400 天；其他基础事实默认35天；当前和上一快照，两份验证备份。备份包括工作库、快照和已创建的 `rank-actions.db`（SQLite 在线备份，含未到期动作）。行动文件哈希和 revision 随备份登记；恢复到新目录的 `control/rank-actions.db`，用行动库读接口复核 revision，再按原恢复流程人工切换。备份复制到隔离目录重新打开并核hash，成功后才轮换。制作/恢复临时空间和过期候选计入占用。清理只作用SEO登记目录；AI关闭仍本地清理。记录逻辑删除及物理字节，不强删WAL，不重建主库，不全FS VACUUM或drop_caches。

`retention.restore_backup(backup, new_directory)`只允许不存在的目标目录，验证后返回可读工作库。正式恢复须沿本批维护授权先停SEO自身入口并保存现场，恢复到独立候选后读回，不能覆盖共享主库或凭据。

## FC27 Reino（候选版本）

基础源完成后才读 Reino；daily 认证使用 `/etc/fs-seo/reino.env`（root 0600），变量为 `REINO_SUPABASE_URL`、`REINO_PUBLISHABLE_KEY`、`REINO_EMAIL`、`REINO_PASSWORD`。只用获准的服务身份；不跟随重定向，不触发抓取、不写表。仅查询 FC27，首夜从 2026-10-30 回补，之后从完整日游标向前重读 3 天，若有更早的未完成日则从该日恢复。每页至多 1000 行，按日期和关键词排序；按词合并，部分重读不删除缺席词、不跳过待重读日。最晚等到 03:45，所有请求和等待还受夜间发布收尾线约束。Reino 遇到资源准入暂停时，每 30 秒重查，最长 10 分钟，并遵守本轮采集截止线。持续暂停记为 REINO_RESOURCE_DEFERRED。采样时间按北京时间与报告日期不一致时标为 `stale`、覆盖为 partial，不作当日排名告警。首发保留现场 Bright Data 配置，daily 同时可选加载两个 env 文件；连续 3 个自然夜间验收通过后才关闭 Bright Data。旧 `rankings/markets` 接口仍可读已保留的旧快照。

每天北京时间 02:30，独立的 `fs-seo-reino-sync.timer` 临时补齐 Reino 夜间同步。它使用同一份 `reino.env` 登录，只查配置项目及其国家，并逐国调用 `serp-rank-check`（双端、`force:false`）。仅当回执明确为 partial 或 remaining 大于零时，对同国最多再试 3 次。504、546 或请求超时会记入该国回执并继续；以北京时间配置的 deadline 为绝对截止，默认 03:15。每国计数取最后一次有效响应，耗时包含该国的全部尝试。通过 `journalctl -u fs-seo-reino-sync.service` 核对 JSON，另查 03:20 daily 的当天排名覆盖。daily 沿用当天 03:00 后的 Reino 全局同步时间作为就绪条件；若该标记未更新，即使预同步成功，当日覆盖也可能仍报陈旧。Reino 修复自身定时同步并核实 FC27 覆盖后，将 `sources.reino.presync.enabled` 设为 `false`；未配置时默认关闭，03:20 daily 独立运行。

- 原 GSC、GA4、Admin、订单继续用昨日口径；**仅 Reino** 可将当天已实测排名写入当天快照。GSC 分国家、设备，以及已监控查询词×国家；按 GSC 源日使用最终数据。所有来源的空缺均不填零。
- 排名是 `rankGroup`（自然名次），`rank_abs` 是绝对位置。没找到时只知道名次超过 `effective_depth`，不是第 21 名。失败不参与排名规则、权重和中位数。抓取不完整时只在中位名次能确定的情况下给出数字，否则返回 `null` 和可证明的下界。点击率曲线与同国该词近 28 天曝光用于能见度；无权重时用 1。竞品每词取品牌最佳自然位次，份额分母为包括 MMOEXP 的各品牌加权点击率之和。
- `/dashboard/analytics/seo/api/v1/snapshots/{snapshot_id}/` 下有 `rank-overview`、`rank-matrix`、`rank-keywords`、`rank-trends`、`competitors`、`alerts`、`reino-health`。沿用 `game=FC27`、`cursor`、`limit`（最多 100）和 `facts_hash`。趋势窗口 `window=30|90`，可筛 `country/group/device/keyword`；按源日对齐同国 GSC，无同国或无实际数据则 `null`。排名明细 CSV：`export.csv?game=FC27&view=rank-keywords`，不改变原经营 CSV。连接器先取 `seo.current`，再用同名 `seo.*` 操作（端点中的 `-` 换为 `_`）。
- 通知只由 notify unit 读取 `/etc/fs-seo/notify.json`（root 0600）。不存在、或 `enabled` 不是 true 时不发送。启用前由负责人确认群并在文件中配置 `group/webhook/secret`，不要写入基础配置。一次最多 15 条；控制库 `rank-notify.db` 记录成功、拒绝及未知，超时或崩溃按原日查回执，不盲目重发。白天不会回源。
- 升级以现场 config 为底，首发只合入 `sources.reino`，保留现场 `sources.serp`、订单、日程和资源预算；不要用示例配置覆盖现役配置。沿原 `prepare → inspect → apply`，并另按既有连接器发布流程登记读操作。审核 7 个 unit 的目标/beforeSha256；不在候选中分发任何凭据。主控连续 3 晚自然批次对账并验收通过后，才将 `sources.serp.enabled` 设为 `false`。
- 回滚沿原 manifest 与备份 CAS，用本批 `release.py rollback`；保留工作库、快照、通知去重库和私有配置。**回滚后旧清理器会按 35 天清除更早的 Reino 历史。** Reino 端保留全部历史；需要恢复时，先重新部署本版本，在批次未运行且工作库已备份的维护窗口，仅清除 `core.db` 中 `settings.key='reino_complete_through'` 与 `cursors` 中 `source='reino' AND game='FC27'` 的续读标记，勿删事实或其他来源游标。下一次自然夜间从 `history_start` 幂等回补，并按日期和词数读回验证。真实首夜回执与 3 晚对账不属于离线验收。

## 当前边界

四游戏Admin/GA4各30日、GSC各28日已真实发布；187旧SQLite、FS入口、部署、首夜自然批次、白天固定读取抽验和基础备份实际恢复有证据，完整白天持续/下一自然周期仍待观察。可选SERP/页面URL清单未配置，显示真实缺口。AI仅适配/隔离测试通过，未接现役Provider/费用账本/研究/主动问答，不会真实调用；不能据此宣布AI上线。SEO 独立行动登记与快照效果评估属候选功能，尚未生产验收，也不写入其他任务台。最新回执以同目录规划文档的ACCEPTANCE、NAVIGATION和UI-DEMO-ALIGNMENT记录为准。
