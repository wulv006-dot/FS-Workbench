# MMOEXP 业务知识总目录

查今天的业务问题，先找下面四个主题中的 `current/effective` 条目，按游戏、模块、协议和时点核对原文。查某次决定、经验、候选或旧操作，按对应状态或完整 `ID@修订` 搜索。查已审技能与记忆，到[审核历史与冻结包](CATALOG-REVIEWED.md)按方法或原请求查。

在仓库运行 `python tools/knowledge_directory.py --find "fc.pricing.constraints"`，可将关键词换成题名、业务问题、修订、方法名或审核编号。多个词用空格隔开。依次显示五层索引修订、无独立 ID 资料、审核历史和根外原件。

[五层索引](index.json)登记 **34 个修订**（current 22、decision 3、experience 4、candidate 0、archive 5），指向 24 份原文，其中 10 份位于知识目录之外。另收录 12 份无独立 ID 的资料，以及 27 条审核历史。

**盘点范围。** `knowledge/` 和 `FC知识库/` 共有 182 个 Git 源文件（含索引和审核附件，生成目录另计）。五层索引另直接引用 10 份根外原文。查 Aion2、D4、PoE2、NBA、MLB、Madden、WOW 等游戏方法、公开技能和历史资料，见[各游戏与共用业务资料](CATALOG-EXTERNAL.md)。

**Git 与生产各看什么。** Git 索引发布状态为 `candidate`，索引版本为 `fc-v61-average-discount-20261113-r1`。在获授权的 Hermes 会话先用 `fs_get_knowledge_index` 查本人可见条目，再用 `fs_read_knowledge` 按模块和 ID 读固定版本的正文。历史回放还须核本人可见的历史修订。目录缺项或正文被拒时记为待核。实际问答采用情况须查同一身份的新会话、读取的正文版本、回答及其出处。业务写入另按原任务授权和操作回执核验。

下表的原文链接指向文件或所选段落。逐条的选段起止、来源哈希、决定出处和替代关系见五层索引。

## 金币定价与采购履约

| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |
| --- | --- | --- | --- | --- |
| V6.1 如何确定市场定位、分段目标和调价阶段？ | `current/effective` | `fc.pricing.v3@fc_v61_manual_execution_attribution_20261212` | FC27 | [每周定位溢价修复（2026-11-17）](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#每周定位溢价修复2026-11-17) |
| 同单采购毛利怎样算，缺成本怎样处理？ | `current/effective` | `fs.finance.procurement@fs-fc-admin-es-shared-20261113-r1` | FS、FC27 | [采购毛利逐单核算更正](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#采购毛利逐单核算更正v102026-10-22) |
| 同名价格参数和成本分别用于哪一步？ | `current/effective` | `fs.pricing.parameter-identity@fc_v61_cost_roles_receipts_20261202` | FS、FC27 | [6. 金币价格管理：四个同名陷阱](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#6-金币价格管理四个同名陷阱) |
| 这笔金币操作适用哪一版财务和竞品约束？ | `current/effective` | `fc.pricing.constraints@fc_v61_recent_admin_refunds_20261210` | FC27 | [财务、竞品和地区](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#财务竞品和地区) |
| 采购成本、供应商报价和发货从哪里核？ | `current/effective` | `fs.procurement.inputs@fc27-procurement-cost-20261202` | FS、FC27 | [4. 履约采购、供应商与成本](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#4-履约采购供应商与成本) |

## 订单、商品与客户

| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |
| --- | --- | --- | --- | --- |
| Admin、Order 与其他数据源分别回答什么？ | `current/effective` | `fs.data.sources@fs-report-order-session-20261209` | FS、FC27 | [1. 取数原则与来源分工](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#1-取数原则与来源分工) |
| 怎样查复购、生命周期和客户维护名单？ | `current/effective` | `fs.customer.lifecycle@fc27-maintenance-email-identity-20261212` | FS、FC27 | [当前取数与维护](customer-tracking/BUYER-ID-CANDIDATES.md#当前取数与维护) |
| 怎样确认游戏、商品、平台和查询范围？ | `current/effective` | `fs.product.identity@d4-matched-gear-20261209` | FS、FC27 | [8. 产品身份和查询边界](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#8-产品身份和查询边界) |
| 怎样筛选跨月、多游戏订单并导出邮箱？ | `current/effective` | `fs.orders.email_export@order-email-all-games-20261118` | FS、marketing | [order-email-export.md](order-email-export.md) |
| 游客、注册用户和去重买家怎样区分？ | `current/effective` | `fs.customer.identity@fs-fc-admin-es-shared-20261113-r1` | FS、FC27 | [UID=0 是正常游客](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#3-admin-全站订单下载优惠和客户) |
| 老客邮件发什么、何时停发？ | `current/effective` | `fc.marketing.retention-email@retention-email-limit-20261212` | FS、FC27、marketing | [RETENTION-EMAIL.md](customer-tracking/RETENTION-EMAIL.md) |
| 订单收入、成本和数量用什么单位？ | `current/effective` | `fs.data.currency@fc-v3-20261026` | FS、FC27 | [订单金额 USD；](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#3-admin-全站订单下载优惠和客户) |

## 经营看板、渠道与报告

| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |
| --- | --- | --- | --- | --- |
| FC 日报、周报和月报从哪一份方法开始？ | `current/effective` | `fc.reporting.methods@20261113-v61-reporting-entry` | FC27、reporting | [README.md](reporting/fc27-monthly/README.md) |
| 周月报从哪里取数，怎样计算和比较？ | `current/effective` | `fc.reporting.data@fc27-coin-profit-metrics-20261211` | FC27、reporting | [DATA.md](reporting/fc27-monthly/DATA.md) |
| 复盘商品、客户、活动和定价要核哪些业务事实？ | `current/effective` | `fc.reporting.business@fc27-coin-profit-metrics-20261211` | FC27、reporting | [BUSINESS.md](reporting/fc27-monthly/BUSINESS.md) |
| 怎样用图表呈现经营判断和行动？ | `current/effective` | `fc.reporting.report@fc27-coin-profit-metrics-20261211` | FC27、reporting | [REPORT.md](reporting/fc27-monthly/REPORT.md) |
| 折扣码、订单来源和流量归因怎样核？ | `current/effective` | `fc.marketing.attribution@fc27-mail-effects-20261209` | FC27 | [7. 折扣码、订单来源与流量归因](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#7-折扣码订单来源与流量归因) |
| 报告方法怎样维护、审核和记录采用情况？ | `current/effective` | `fc.reporting.maintenance@20261107-time-attribution` | FC27、reporting | [MAINTENANCE.md](reporting/fc27-monthly/MAINTENANCE.md) |
| 看板按什么期间统计发货和人民币毛利？ | `current/effective` | `fs.dashboard.shipping-profit@native-summary-shipping-period-repeat-20261124` | FS、FC27、reporting | [首页与主展示](../docs/planning/business-dashboard-refresh-20261025/CONTRACT.md#首页与主展示) |

## 知识维护、权限与交付

| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |
| --- | --- | --- | --- | --- |
| Hermes 如何学习并复核业务判断？ | `current/effective` | `fs.learning.methods@fs-learning-protocols-20261202` | FS、FC27 | [10. Hermes 的学习和决策方法](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#10-hermes-的学习和决策方法) |
| 任务、授权、发布和真实验收按什么约定执行？ | `current/effective` | `fs.project.execution@fs-public-project-20261202` | FS、FC27 | [HOTFIX.md](../docs/ops/HOTFIX.md) |
| 按业务问题怎样选合同和证据？怎样核对 FC27 球员更新、补图、SBC 金币组合、Packs 与 Bundle？ | `current/effective` | `mmoexp.knowledge.navigation@mmoexp-navigation-fc27-products-20261212` | FS（按需读取） | [navigation.md](navigation.md) |

## 已确认决定 · 按决定时点解释

| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |
| --- | --- | --- | --- | --- |
| Aion2 优惠码何时更正为分销分类？ | `decision/confirmed` | `fs.decision.aion2-distribution-20261023@2026-10-23` | FS、FC27 | [aion2-distribution-20261023.md](decisions/aion2-distribution-20261023.md) |
| PMax 渠道归因当时依据什么决定？ | `decision/confirmed` | `fs.decision.pmax-authority-20261023@2026-10-23` | FC27 | [pmax-authority-20261023.md](decisions/pmax-authority-20261023.md) |
| 旧标量为何按三平台、100K 实交解释？ | `decision/confirmed` | `fc.pricing.decision.three-platform-100k@20261110-1` | FC27 | [CONTRACT.md](../docs/planning/fc-three-platform-20261110/CONTRACT.md) |

## 已验证经验 · 核对适用条件和反例

| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |
| --- | --- | --- | --- | --- |
| Evolutions 等商品切换时怎样核现场状态？ | `experience/verified` | `fc.evolutions.experience.current-state-cutover@20261111-1` | FC27、FS | [fc27-live-cutover-20261111.md](experience/fc27-live-cutover-20261111.md) |
| 如何复查 Lootbar 报价源可用性？ | `experience/verified` | `fc.pricing.experience.lootbar-source-availability@20261111-3` | FC27 | [fc27-lootbar-source-availability-20261111.md](experience/fc27-lootbar-source-availability-20261111.md) |
| 怎样复查日报归档周期的验证范围？ | `experience/verified` | `fs.experience.archive-cycle@2026-10-22` | FS | [DELIVERY.md](../docs/planning/fs-daily-archive-20261021/DELIVERY.md) |
| 旧标量案例怎样核平台和折扣？ | `experience/verified` | `fc.pricing.experience.platform-discount@20261110-1` | FC27 | [EXPERIENCE.md](../docs/planning/fc-three-platform-20261110/EXPERIENCE.md) |

## 归档 · 仅供指定版本回放

| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |
| --- | --- | --- | --- | --- |
| FC 看板商品分类与订单利润候选为何归档？ | `archive/archived` | `fc.dashboard.category@fc-dashboard-category-v1-20261106` | FC27、reporting | [FC 经营看板商品分类与订单利润规则](../docs/planning/fc-dashboard-category-20261106/CONTRACT.md#fc-经营看板商品分类与订单利润规则) |
| 十条旧 PR 的原始回执、退役方案与回归测试存在哪里？ | `archive/archived` | `fs.history.old-prs-20261210@2026-12-10` | FS | [README.md](../docs/archive/old-prs-20261210/README.md) |
| 原知识分层提议如何归档？ | `archive/archived` | `fs.candidate.layering@proposal-1` | FS | [原知识分层提议](CANDIDATES.md#原知识分层提议) |
| 早期定价的 18:21 自然轮验证了什么？ | `archive/archived` | `fc.history.natural-1821@2026-10-22` | FC27 | [NATURAL-1821-REPORT.md](../docs/planning/fc-pricing-v2-20261022/NATURAL-1821-REPORT.md) |
| 这笔金币操作适用哪一版财务和竞品约束？ | `archive/archived` | `fc.pricing.constraints@legacy-market-replay-20261128` | FC27 | [历史回放：三站与试价](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#legacy-market) |

## 人工入口、方法与交付说明

| 业务问题 | 资料性质 | 怎样使用 | 原文 SHA-256 前 12 位（LF） | 原文 |
| --- | --- | --- | --- | --- |
| 知识维护、权限与交付 · 现行、经验、候选分别是什么意思？ | 术语 | 解释目录用语 | `0771bbc4ca37` | [GLOSSARY.md](GLOSSARY.md) |
| 知识维护、权限与交付 · 知识读取、发布与消费从哪里开始？ | 导航 | 按任务和身份查索引 | `220e6e754051` | [README.md](README.md) |
| 知识维护、权限与交付 · 首批知识发布交付了哪些范围？ | 历史发布记录 | 只核原发布时点和范围 | `a983c36674df` | [RELEASED.json](RELEASED.json) |
| 知识维护、权限与交付 · 改哪些代码参数要同步知识原文和修订？ | CI 配置 | 核对 pr-fast 登记的参数与目标条目 | `4454198bcf72` | [volatile-params.json](volatile-params.json) |
| 经营看板、渠道与报告 · FC 报告与知识维护有哪些人工入口？ | 导航 | 转到对应方法或正式条目 | `5095c71840ec` | [README.md](../FC知识库/README.md) |
| 经营看板、渠道与报告 · 经营复盘中的 SEO、广告和其他事项交给谁？ | 协作说明 | 核项目负责人和本次任务范围 | `bf822a9b4ebf` | [fc-project-owner.md](reporting/fc-project-owner.md) |
| 经营看板、渠道与报告 · 各版报告方法如何交付，哪些入口曾实测？ | 历史交付记录 | 按记录日期和入口查验收 | `982b8b610fb5` | [DELIVERY.md](reporting/fc27-monthly/DELIVERY.md) |
| 经营看板、渠道与报告 · data-storytelling 的报告方法如何撰写和审核？ | 技能方法稿 | 实际加载另核技能版本 | `f83017343069` | [SKILL.md](reporting/operator-report-core-20261025/data-storytelling/SKILL.md) |
| 经营看板、渠道与报告 · data-storytelling 有哪些报告判断和审核例解？ | 方法参考 | 结合适用范围查阅 | `ad908982f5a4` | [operator-report-core-20261025.md](reporting/operator-report-core-20261025/data-storytelling/references/operator-report-core-20261025.md) |
| 经营看板、渠道与报告 · report-html-authoring 的报告方法如何撰写和审核？ | 技能方法稿 | 实际加载另核技能版本 | `b5bbcd0bbe41` | [SKILL.md](reporting/operator-report-core-20261025/report-html-authoring/SKILL.md) |
| 经营看板、渠道与报告 · report-html-authoring 有哪些报告判断和审核例解？ | 方法参考 | 结合适用范围查阅 | `ad908982f5a4` | [operator-report-core-20261025.md](reporting/operator-report-core-20261025/report-html-authoring/references/operator-report-core-20261025.md) |
| 金币定价与采购履约 · 如何查落选报价、供应资格和分批发货？ | 取数说明 | 先核本人可见操作与采购条目 | `231bd5638493` | [scm-procurement.md](scm-procurement.md) |

**审核记录。** [审核历史与冻结包](CATALOG-REVIEWED.md)收录 27 条脱敏记录、18 个包清单、127 个包内文件及 1 份独立方法附件。按原记录核历史，不进入普通业务规则。

维护时运行 `python tools/knowledge_directory.py --write` 生成目录，运行 `python tools/knowledge_directory.py --check` 核对覆盖、状态、原文和附件。
