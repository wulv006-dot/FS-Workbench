# MMOEXP 业务知识导航

用这页为一个业务问题选出处。Agent 从主题下的原文开始，Hermes 从本人本次任务可见的知识目录按所列 ID 取正文。引用实际读到的条目 ID 和修订。若用导航中的原文引述，注明导航版本和引述的原始段落；目录只列出、正文未能读取的来源，标明待核。涉及订单、报价或执行结果时，通过已授权的只读入口核对当时记录。

本人目录里的本页为 `mmoexp.knowledge.navigation`。管理者从已授权本地 SSH 通道调 FS 只读服务，成员用本人连接器，Hermes 查当前任务可用工具。来源未授权、返回部分结果或日期有缺口时，注明缺哪一段及对结论的影响。[按发起人选择入口](../docs/agents/backend-access.md#read-routing)

[定价](#fc-金币定价与经营复盘) · [球员与 SBC](#fc27-球员与-sbc-商品维护) · [周月报](#fc-周报月报与经营复盘) · [采购与履约](#采购与履约) · [客户与订单](#客户订单与商品) · [跨游戏看板与渠道](#跨游戏看板与渠道) · [归档与执行](#归档方法维护与项目执行)

要回答“现在怎么做”，在本人 Hermes 会话先用 `fs_get_knowledge_index` 取本轮目录，再按其中的 ID 与模块读取正文。问“当时怎么做”，先定操作或报告的日期，再显式查询历史，选定具体修订。若只查到待审材料，可指向本人有权使用的审核入口，并注明仍待决定。

重跑周报、月报时，从原报告入口按期间取已完成的报告和版本，保留原报告 ID。原报告能证明当时写了什么；核验当时采用的知识修订，还需读该任务的知识回执。复查报告引用的 FC 项目复盘数据时，可按同一游戏、期间和 revision 展开归档。[项目复盘数据的版本读取](../docs/planning/fc-project-review-20261119/connector.md#按版本展开与复查完整报告)

[FC 金币定价](#fc-金币定价与经营复盘) · [FC 周报、月报与经营复盘](#fc-周报月报与经营复盘)

## FC 金币定价与经营复盘

**先定位要解释的那一次。** 从计划修订或原操作查平台、写入协议及生效时间。同一平台可能经历多个版本。只有平台名称、双 20 旧链接、采集故障或一张报价截图时，可以查原计划；缺少定位条件时，向提问人要能定位该笔的操作号，或平台、日期和大致时间。[按计划选择合同](../docs/agents/fc-pricing.md#pricing-contracts)

协议相同也要按修订回放。早期 V6 留有 D−8 至 D−2 的优惠证明，市场锚也经历过影子期。涉及这些历史窗口时，查该轮冻结的优惠日期及市场锚启用记录。[优惠窗的版本变化](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#三日平均优惠与午夜归档) · [市场锚生效条件](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#市场定位锚与保险2026-11-17)

| 业务问题 | 去哪里查，如何使用 |
|---|---|
| 这笔使用哪份定价合同？ | 写入协议为 `fc27_curve_v6` 时，从 `fc.pricing.constraints` 与 `fc.pricing.v3` 读当时适用的 V6.1 修订。优惠窗按该修订的业务时区和完整日期取，具体天数以原条文为准。[V6.1 优惠窗口](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#三日平均优惠与午夜归档) |
| 复核一笔旧标量写价，或材料里写着“双 20”？ | 先确认原操作为旧标量，再查对应日期的规则。`fc.reporting.business` 说明新旧合同的适用范围。[旧标量合同](../docs/planning/fc-three-platform-20261110/CONTRACT.md) · [双 20 原文](../docs/planning/fc-pricing-v3-20261026/DUAL20-NO-BUDGET-CHANGE.md) |
| 怎样判断价格真的写成功？ | 核原操作与同商品的写后读回。V6.1 对照本次 Admin 成功回执与 MMOEXP 主站完整价表；旧标量对照本次 Order 成功回执与 Admin 同商品单位价。缺回执或读回不全时，说明还缺哪项。[两种协议的写入核验](../docs/agents/business-knowledge.md#implementation-and-verification) |
| 周报、月报怎样复盘跨版本的改价效果？ | 同一报告范围内分别核实每段的计划修订和写入协议，按实际生效点分段，用 `fc.reporting.business` 确定适用阶段，用 `fc.reporting.data` 核对实际价格窗口、同单采购毛利与成本覆盖。比较期间、平台、量段和已覆盖订单，列明未能归属或核实的部分。[定价效果判断](reporting/fc27-monthly/BUSINESS.md#定价效果判断) · [取数和计算](reporting/fc27-monthly/DATA.md#定价效果取数与计算) |

### 写入核验原文

> FC 改价按原协议确认。`fc27_curve_v6` 使用本次 Admin 成功回执与 MMOEXP 主站完整价表读回。旧标量使用本次 Order 成功回执与 Admin 同商品单位价读回。公开页和地区展示可按需独立验证。超时或没有明确成功回执时沿原 ID 核对，保留身份、原回执、CAS 和幂等保护。

[原文段落](../docs/agents/business-knowledge.md#implementation-and-verification)

旧案例可以说明当时如何排查。要判断本期采用什么规则，应回到目标操作的协议与修订；当期的成本、售价、订单量及效果从业务接口取。[报告与历史版本](reporting/fc27-monthly/README.md#事实有效期与冲突取舍)

### 现场复核常用条文

**优惠与毛利按用途取数。** 一次分析可能既要解释经营方向，又要判断候选价能否执行。先列出每个判断对应的输入、窗口和合同段落，再算各自的结果。需要判断某一真实计划时，先核该计划修订、平台、活动窗口和已冻结的优惠与成本。

| 要判断什么 | 适用的优惠与成本 |
|---|---|
| 活动期间是否调整经营价 | 先核该计划生效的 `margin_band.promotion_guard`、核销期与完整三日数据。优惠窗与核销期相交时，取同平台三日率与昨日率的较高者，再按计划基准和吸收上限算经营判断用优惠率。昨日缺有效金额时采用三日率。[活动经营判断](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#分时段目标利润率阶段-5) |
| 候选价是否通过逐档保本、主篮和近期篮的 18% 底线及保险 | 三项均取**该平台真实三日金额加权优惠率**与分段成本。两篮按各自的订单结构验证。三日率以北京业务日 D 的 D−3 至 D−1 同批原单金额计算，留存比例为一减三日率。[三日金额计算](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#三日平均优惠与午夜归档) · [零线与双篮](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#利润约束和成本) |
| 活动结束后经营效果怎样、下周是否调整目标 | 经营复盘看券后实收和实际成本。周阶梯另按适用合同统计策略毛利，保留原平台、付款周、量段和当周成本来源。[周阶梯评估](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#每周定位溢价修复2026-11-17) |

> 保本、18% 底线及保险仍用真实三日优惠与分段成本。

[活动经营判断与财务底线的原文](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#分时段目标利润率阶段-5)

> 零线、双篮 18% 和 15%/40% 保险用当期真实优惠；经营复盘用券后实收和实际成本，周阶梯按下文策略毛利评估，活动周建议交吴律判断。

[复盘与周阶梯的原文](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#分时段目标利润率阶段-5)

**分段成本。** 用 `fs.pricing.parameter-identity` 区分报价预测成本、同单实际采购和商品售价参数。同平台、同量段先用最近三小时的全部合格样本。窗内有七笔时，七笔都参与；只有样本不足才扩窗。比较不同日期的成本时先确认当时适用的成本合同。[参数与成本的用途](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#6-金币价格管理四个同名陷阱)

> 同平台按 1000K 分段，取近三小时有效单价的 K 加权中位数，不足六笔取最近六笔，不足三笔标明回退平台成本。

[V6.1 分段成本原文](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#财务竞品和地区)

**竞品与市场锚。** 对 Lootbar、U7Buy 分别取三轮中位数，分别套用本计划系数，再取两者较低值。一家报价变化就可能改变市场锚。最终售价还须核当轮财务底线、保护条件和实际写入。

> 三平台两段分别取新鲜 15 分钟、无条件、全客户、同平台同购买档报价的最近三个自然轮中位数，按普通售价定位：`min(Lootbar × (1+p), U7Buy × (1+u))`，原财务底线兜底，再编译、证明。

[市场定位锚原文](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#市场定位锚与保险2026-11-17)

**Admin 改模型或档位。** 重读当前 ALL 确认缺哪些档，沿原操作找到最近确认价作为恢复底稿。两段分别用自己的锚点。遇到超时，先核原操作是否已写入，避免重复提交。

> 以后在 Admin 改模型或档位后，由用户通知值班 Agent。Agent 按最近确认价补写，必要时恢复标准档位，清缓存后读回 ALL、17 个站点和主站核对。

[模型与档位恢复原文](../docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md#admin-model)

**跨价窗订单。** 付款期间用于统计销售。归属定价效果要另核订单发生时覆盖该平台和规格的确认事件。证据不足时，销售仍计入付款期间，策略归属保留待核，报告写明该笔金额与成本的覆盖情况。

> 缺确认事件或价格／规格不符时保留未归属及订单金额、成本和总体合计。

[价格窗口归属原文](reporting/fc27-monthly/DATA.md#定价效果取数与计算)

## FC27 球员与 SBC 商品维护

适用于 2026-12-12 已上线的 FC27 流程。先分清商品种类，再核游戏期次、Admin 模型、站点与平台商品。FS 的球员维护入口为 `/tools/fc27-players/`，SBC、Packs 和 Bundle 共用 `/dashboard/fc27-sbc/`。入口合并后原 Bundle 服务仍在运行。询问当前状态时写明北京时间和证据范围。这里的设置及验收案例仅说明对应版本，查询当日结果要读当日配置、原回执和实际商品。

### 球员维护与动态更新

**新卡录入后为什么找不到？** 先用 FUTBIN ID、卡片版本和游戏年度定位同一张卡，分开核对选中行、创建回执、Admin 模型 ID、各区商品 ID 及商城可购买状态。同名球员可以有多张卡。只读预览不会上传或上架。模型已建但部分平台未生效时沿原任务核对，避免重复建模。

**球员更新刷新后还能确认吗？** 在「球员更新」核对跟踪版本和 8001 数据站。手动检查完成且有差异时，审核窗口从完成起算 24 小时，同账号可重开。先看截止时间、计划归属、写入开关和冲突原因。缺失或重复的 FUTBIN ID、Version 不一致、已审核属性或后台模型发生冲突时跳过对应卡。单纯 PS、PC 行情变化不应使审核失效。每日自动更新（默认北京时间 03:00）与手动确认分开，实际执行看调度状态及当轮逐卡回执。

**保存提示“请选择游戏”或结果未知怎么办？** 查原模型与业务码，核对完整模型表单及游戏、类目、原生属性。写后对照标题、属性和图标，确认价格、系数、折扣、标签、推荐和在售状态未误改。`unknown` 先沿原任务和附件 ID 对账，不能用新任务重发。[球员维护说明](../fc27_players_cloud/README.md) · [动态更新核验](../fc27_players_cloud/player_web/dynamic_update_service.py)

### 球员图片与 SBC 奖励图

**新卡会自动补图吗？** 图片写入已开启、没有指定附件时，确认录入才取图并绑定。先复用原任务已核实的上传，再找 FUT.GG 同卡成品图。分开看球员页、图像下载与解码、Admin 上传和模型绑定。8001 能返回球员属性不代表肖像地址可用。代理已配置也可能收到 403，核对当轮通道与失败阶段，不把通道可用当成单卡成功。

**抓不到成品图怎么办？** 已有卡可用核实过的原图刷新评分、位置与六维。没有可用旧图时，以 FUTBIN ID 核对 EA 球员与物品身份，用 8001 同卡肖像、卡底和属性合图。缺卡底可用本地底板。缺肖像或关键属性时，新卡可先录入并列入待补图，动态更新跳过该卡并保留旧图。已有模型覆盖原图需明确选择。SBC 球员奖励还要核 Set ID、标题及奖励卡身份，无法唯一确认时保留原图源。

绑定成功并读回后移除本次动态卡图暂存文件。每日清理超过 14 天的旧快照、候选明细、已结束任务、过期计划与临时图，保留当前快照、未决任务及其引用。知识库不存图片、签名地址、凭据或生产日志。[新卡录入](../fc27_players_cloud/player_web/new_card_service.py) · [同卡合成](../fc27_players_cloud/player_web/card_composition.py) · [奖励图](../releases/fc-sbc/live-baseline-20261211/source/sbc_art.py)

### 普通 SBC 与换期下架

**价格变了或 Set ID 为空，怎么查？** 普通 SBC 由 FS 采集、上架、换期、到期下架和监控，Admin 脚本维护在售价。分开查新增初始价、后台后续改价、主站三平台实价。PS 与 Xbox 用主机挑战成本，PC 独立取值。缺资料单列。8001 主源采集会过滤无有效截止时间、已过期、缺 PS 成本及成本不高于采集门槛的项。普通版已有 Set ID 时按 UTC 截止时间判断到期，操作记录按北京时间核对。先核后台 `set_id` 和有效期次，不能从未采集或缺成本直接断言漏填。换期看 `sbc_set_id_receipts.json`。按同一轮对照 `auto_settings.json` 和 `sbc_overview.json`，区分扫描、符合条件、在售监控和缺资料的数量。补 ID 可能触发 Admin 跟价，须核唯一身份、授权、原回执、读回和下架保护。

**为什么 Marquee Matchups 可以恢复？** 核对唯一同名模型，旧期已截止、新期仍有效、Set ID 递增、两期名称及数据时效均符合换期条件才允许按规则恢复。手动停售保持关闭。保护名单按归一化标题匹配，去掉末尾重复及刷新规则后仍可命中。保护只影响自动下架。12 月 12 日核实 Intro to Upgrade SBCs、League & Nation Advanced、Gallery Milestone SBC 属人工停售。先查最新运营决定，勿套用 Marquee 的恢复逻辑。共享模型与单站商品影响范围不同，操作前查清关联站点。12 月 12 日的 78 → 253 是换期案例，不能拿 253 当永久期次。[采集与截止](../releases/fc-sbc/live-baseline-20261211/source/sbc_db.py) · [换期与去重](../releases/fc-sbc/live-baseline-20261211/source/sbc_models.py)

### SBC 金币组合与客单价

**为什么普通版停售、组合仍在售？** 主站 MMOEXP（266）按 PS 普通版未舍入的美元价判断。新组合按下表选档，已上架的同一期次锁定金币数量。自此版起停用三平台最高价判档。选 PS 依据用户以该平台为主的运营判断，实际占比需用当期订单复核。

| PS 普通版售价 | 新组合 | 普通版处理 |
|---|---|---|
| 低于 $1 | 200K | 核实三平台组合均在售后才关主站普通版 |
| $1 至不足 $2 | 200K | 允许单卖 |
| $2 至不足 $4 | 100K | 允许单卖 |
| $4 及以上 | 不新增组合 | 允许单卖 |

达到 $1 仅可恢复本流程有已确认停售记录的商品。换期还要核对原模型换期链和商品 ID。不得据此开启人工停售项或整站共享模型。组合用 `combo_issue` 和 `combo_until` 绑定期次与到期时间，不填普通 `set_id`。同一期不重复建模。未匹配时保留原价并核对原模型。

**实际跟价怎么算？** PS、Xbox、PC 各用同一期普通版的本平台服务价加同平台锁定数量的实时无赠币档价，合计四舍五入至美分。普通版停售时取 Admin 同期留存价。例如 PS 留存 $0.46368 加 200K 档 $8.58，得到 $9.04。不要把页面试算系数套入自动写价。按当时配置每小时跟价，默认每 4 小时在常规维护和已启用的下架步骤成功后发现新品。按开关核到期处理。查 `sbc-combo-期次.json` 和 `sbc-combo-prices.json`，逐平台比对商品身份、售价、单位价和实际在售状态。结果未知时先对账。旧描述与新模板不一致时，原模型续办可能被拒，保留原回执核验。

**怎样判断捆绑是否值得继续？** 组合前置、可单卖的普通版后置，目标是提高低价 SBC 的客单价。交付按确认的商品标题完成 SBC 并额外交付所标金币，客户保留额外金币。图上不印数量，标题和英文描述首行必须与锁量一致。比较同一期次、平台、流量来源的付款转化率、每单收入、同单金币成本、毛利和退款。分开看仅售组合与两版并售。展示节省金额前先核对同平台分开购买的实际合计与组合售价。没有随机分流时，展示顺序和用户自选会影响结论，不能把客单价上涨直接归因于捆绑。

12 月 12 日 14:30 自然轮曾核实 19 款、57 条主站平台商品，40 条改价确认，无新增。该轮只验证存量跟价，未验证新品写入。问“今天上新了吗”要按同一时段核 `pipeline`、`delist`、`combo`、创建回执和实际在售行，排除提前手动创建的商品。[主站规则](../releases/fc-sbc/live-baseline-20261211/README.md#mmoexp-主站组合上架) · [组价与上架](../releases/fc-sbc/live-baseline-20261211/source/sbc_trial.py) · [自动维护](../releases/fc-sbc/live-baseline-20261211/source/sbc_auto.py)

### Packs 与球员 Bundle

**为什么同在一个维护台却有不同系数？** 普通 Packs 从 FUTGenie 采集，根据金币数、本平台每金币价和 Pack 加成核价，保留原折扣。球员 Bundle 按绑定球员与平台报价独立汇总，售价系数 `bundle_sale_factor` 和原价除数 `bundle_orig_divisor` 读独立配置。它们都不适用于 SBC 金币组合。球员 Bundle 原服务按自己的周期（当时为每 4 小时）负责采集、试算、写价和历史回执。删除维护配置前确认所有绑定均已停售，保留 Admin 商品与历史记录。

**怎样排查重复改价和导航不一致？** 先对照 Bundle 绑定商品 ID 与普通 Packs 写入清单，两者交集应为空。若日志只有标题和平台，须唯一匹配商品并核对单位价。另查 Bundle 自动任务时间、是否试算、逐条写入结果和后台读回。侧栏入口消失时先到 SBC 的 Bundle 页检查，再比对工作区卡片、统一导航清单和两种页面脚本版本。[Packs 排除逻辑](../releases/fc-sbc/live-baseline-20261211/source/webapp.py) · [Bundle 后端](../fc27_pack_bundles_20261013/src/pack_bundles_server.py) · [导航同步](../ui-system/modules/navigation-experience/README.md)

**维护约定** 每次更改数据源、价格公式、判档边界、图片回退或自动化时，复核关联原文、知识修订及旧规则替代关系。记录生效日期、适用范围和验收证据。保留历史版本，实时价格、库存、数量及开关以本次授权查询为准。

## FC 周报、月报与经营复盘

周报看一周的变化是否持续，月报看整月的增长质量和下月资源安排。先选报告期与对照期，记下时区、网站、游戏、币种和数据截止。读 `fc.reporting.report` 选比较方式，读 `fc.reporting.data` 核数，再用 `fc.reporting.business` 核当期业务规则。[周报和月报的比较窗口](reporting/fc27-monthly/REPORT.md)

| 想回答的问题 | 从哪里取，按什么时间算 |
|---|---|
| 上周成交了多少？ | 以 Admin 付款时间统计同范围的销售和订单。退款按所用来源的规则单列。查看跨期发货时，保留该笔原付款期。[销售与采购毛利](reporting/fc27-monthly/DATA.md#销售采购毛利与优惠) |
| 看板上的人民币毛利为什么与这批付款订单的贡献不同？ | 看板按 Order 发货交易日取同一响应的人民币销售和采购。解释某批付款订单时，另按订单键匹配成本，报已覆盖的毛利、订单数和未核金额。[发货日看板](../docs/agents/dashboards.md#shipping-profit-current) · [付款群体与同单成本](reporting/fc27-monthly/DATA.md#定价效果取数与计算) |
| 查看管理台的美元利润或跨站目标完成度？ | 先核全站、同期间与币种，管理台美元利润标为预估。比较主站或单笔订单时另取对应范围。[全站管理台](../docs/agents/dashboards.md#management-scope) |
| 重跑一份周报或月报，怎样保证数字能复查？ | 保存报告期、筛选范围、取数截止与数据修订。已有归档按原 revision 续读。FC 同单视图每次最多查七个已结束的北京自然日；整月核覆盖与缺日，按金额合计重算比例。[归档复查](../docs/planning/fc-project-review-20261119/connector.md#按版本展开与复查完整报告) · [同单视图](../docs/planning/fc-project-review-20261119/connector.md#当前渠道口径的同单采购毛利) |

> 经营背景按完整付款日看单量、销售额、客单及同小时变化；价格效果按创建时点归单、实际生效窗口和有效观察小时比较。主毛利日报仍按上方Order发货统计的发货日口径，不能直接拿它替代同一价格组订单的逐单毛利。

[订单三个时点的原文](reporting/fc27-monthly/DATA.md#定价效果取数与计算)

> 管理台既有USD利润仍为全站销售额×Order同期间全站参考率，RS仅接受已核发货统计百分比，明确预估非实结。

[管理台预估利润原文](../docs/agents/dashboards.md#management-scope)

> 分游戏率用该行原值；全局率=总采购毛利÷总销售额，不平均游戏/日期百分比。

[汇总毛利率原文](reporting/fc27-monthly/DATA.md#销售采购毛利与优惠)

近期经营问题按原条目查询。邮件停发条件读 `fc.marketing.retention-email`，48 小时未开与首触归因读 `fc.marketing.attribution`；FC27 mid 对照和 D4、PoE2 跟进读 `fs.customer.lifecycle`；D4 已完成装备成交额读 `fs.product.identity`；影子价、PS/XBOX 部分写入和报告归因读 `fc.pricing.v3`、`fc.reporting.business`。[邮件回执](../releases/fs-dashboard/hermes-customer-lifecycle-20261019/README.md) · [维护实验](../docs/planning/users-cohort-maintenance-20261124/PHASE2-MAINTENANCE.md) · [RPG 客户](../releases/fs-dashboard/hermes-customer-lifecycle-20261019/RPG-CUSTOMERS.md) · [D4 装备金额](../releases/d4-build-console/reconcile.py) · [价格回放](../docs/planning/fc-price-perception-20261208/REPLAY.md) · [原操作读回](../releases/fc-coins/fc-pricing-v3-20261026/source/fc_pricing_v3/ledger.py)

## 采购与履约

**本周选标有没有买贵？** `fs.procurement.inputs` 指向 MMOEXP 整单均为 FC27 Coins 的 SCM 比价。按北京比价创建日查 `scm.comparisons`，持数值型比价 ID 查 `scm.candidates`。比较同单、同规格、同币种且有资格的报价，分列并列最低、资格缺失与未参报价。先读完当前数组的 `next_offset`，再沿业务 `next_page` 翻页；过滤后即使本页为空也查下一页。[比价与两层分页](scm-procurement.md#跟一张比价单)

**周日中标、下周才发，客户等了多久？** 按每个采购单号读 `scm.shipments`，按批次号核数量、调整、末批和实际发货时间。只回查本周创建的比价单会漏掉以前下单、本周发货的批次。核整周发货要对同周后台发货明细。正常单用 Order 来单至完成，问题单用首次可识别人工接手至末批发货，单列在途及接手时间缺失。[发货与等待的分母](scm-procurement.md#周报取数口径)

> 按批次 `ship_time` 归周，纳入以前创建、本周发货的单。

[批次归周原文](scm-procurement.md#周报取数口径)

**这批付款订单实际赚了多少采购毛利？** 读 `fs.finance.procurement` 和 `fs.data.sources`。沿同站母订单核收入一次，按交货记录 ID 去重、汇集实际发货。逐单人民币口径用同批已核的 Admin 人民币收入减 Order 实际采购，分别报完整覆盖单数、收入、成本和未核收入。报价和已读一批发货都不足以证明整单成本，未知费用、退款覆盖另列。[同单成本](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#采购毛利逐单核算更正v102026-10-22)

## 客户、订单与商品

| 业务问题 | 可读条目与核对办法 |
|---|---|
| 新客、游客和复购人数怎么数？ | 先读 `fs.customer.identity`。UID=0 的游客各自保留，按已核客户邮箱关联，订单的新老客看下单时 ES 标记，缺失或冲突单列。再读 `fs.customer.lifecycle`，主站 266 可选全部游戏、FC 系列（FC26、FC27）或单款。按覆盖期站内首单归批，同范围不同订单相隔至少 24 小时才计复购。各期列已成熟、观察中和覆盖缺口人数。复算沿同一 `snapshot_id` 读 `users.summary` 或 `analytics.user_section`。[订单身份](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#3-admin-全站订单下载优惠和客户) · [批次与成熟分母](customer-tracking/BUYER-ID-CANDIDATES.md#用户分析-v4) |
| 今天要跟进哪些客户？上次实际发给谁？ | FC27 单款的阶段维护按价值档、阶段、新老客在原管理员入口 `customer_tracking.stage_groups` 读组及名单，沿 `next_offset` 续查。推荐名单只回答本次建议，实际联系或派发回原案件时间线、发送记录和回执核对。未取得回执就保留待核。[阶段维护](customer-tracking/BUYER-ID-CANDIDATES.md#当前取数与维护) · [阶段与案件查询](../fs_mcp_connector/catalog.json) |
| 老客邮件发什么、何时停发？ | 读 `fc.marketing.retention-email` 核三类自动邮件、频控、熔断、停发域及 Mamba 大促群发授权。[老客邮件发送规则](customer-tracking/RETENTION-EMAIL.md) |
| 上月全部游戏订单覆盖多少邮箱？ | `fs.orders.email_export` 按原站点、付款时间及筛选查询。全部游戏单选 `gid=0`，选具体游戏时分别取各自区服。沿各窗口原游标读完，只取 `user_email`，去首尾空白、忽略大小写去重。实时分页要记录截止与完整性；完成全部窗口后页面才导出 XLSX。实际发送人数和营销同意要另查相应记录。[订单邮箱口径与导出](order-email-export.md#业务口径) |
| 两站同名商品能直接比价吗？客户付欧元时怎样算利润？ | `fs.product.identity` 按游戏、类目、模型、站点、平台和实际产品 ID 对齐；分别核实 Admin 与 Order 映射及数量规格。`fs.data.currency` 区分订单及优惠 USD、实付原币和 Order 发货人民币。算毛利先选同批收入、完整采购、同一币种；需要折算时要有对应时点汇率。[产品身份](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#8-产品身份和查询边界) · [金额与币种](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#3-admin-全站订单下载优惠和客户) |

> 只有时间已满且覆盖完整的客户进入分母，观察中和覆盖缺口分别列出。

[复购分母原文](customer-tracking/BUYER-ID-CANDIDATES.md#用户分析-v4)

> 仅提取user_email，不替换为支付邮箱

[订单邮箱字段原文](order-email-export.md#业务口径)

> 订单金额 USD；折扣/优惠金额 USD；实付金额保留实际支付币种，例如 GBP。

[币种原文](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#3-admin-全站订单下载优惠和客户)

## 跨游戏看板与渠道

**FC 和其他游戏能否放在同一张表？** 读 `fs.data.sources` 和 `fs.dashboard.shipping-profit`。先用本人可见的 `business.catalog` 核网站、游戏及可用日期，再用 `business.summary` 对齐期间、站点、币种、筛选和来源。看板主毛利取同范围 Order 发货交易日；当天注明截止，缺日留空。RS 当前积压另看当前状态。FC 专项 `business.fc_project_review` 只覆盖 FC26／FC27。[范围与刷新](../docs/planning/business-dashboard-refresh-20261025/CONTRACT.md#读取归档与刷新) · [RS 积压](../docs/planning/business-dashboard-refresh-20261025/CONTRACT.md#rs-筛选与当前积压) · [操作适用范围](../fs_mcp_connector/catalog.json)

| 深查哪款游戏 | 原业务入口与所需条件 |
|---|---|
| NBA | `nba.current` 读现价，`nba.competitors` 读竞品，保留原记录的商品和时间。 |
| Madden | `madden.quotes` 按原报价 ID 读已存报价。只有日期或商品时先定位那次报价，再按 Madden 合同解释。 |
| MLB | `mlb.stats` 读原统计，金币汇率看 `mlb.coins_rate`；核原单位和数据时点。 |
| D4 | `rpg.cost_status` 读已存成本及来源状态，某商品的历史决定用已注册商品键读 `rpg.history`。记录采集时点、缺源与实际覆盖。 |

以上是 Git 中已映射的读取入口。每款游戏的价格、采购和执行责任沿该游戏原合同。先核本人目录、原字段、数据时间和返回的完整性；只有汇总覆盖时，只回答汇总能支持的问题。[各游戏原服务及读取范围](../docs/planning/fs-data-connector-20261109/DATA-SOURCES.md#已有候选操作) · [分游戏操作与覆盖记录](../fs_mcp_connector/catalog.json) · [按本人范围发现数据](../docs/planning/fs-data-connector-20261109/DATA-METHODS.md#现有两工具)

**FC 排名改善，能归因多少成交？** 查 `fc.reporting.data` 的同国家、设备、词和页面排名快照，对照 GSC 曝光及点击、GA4 自然落地及购买。Ads 另核同期间的账户、系列、花费和归因窗口。订单侧用 `fc.marketing.attribution` 按归因渠道、订单来源、推广人及折扣码的顺序认主渠道，同站母订单收入只记一次，保留协助触点、冲突和未知。没有订单与会话连接时分别报告。SEO 负责人核页面和词，广告负责人核系列及投放，其余 FC 经营问题由吴律追踪。[自然搜索与购买](reporting/fc27-monthly/DATA.md#自然搜索与页面购买) · [订单主归因](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#主归因与协助维度2026-11-13) · [项目分工](reporting/fc-project-owner.md)

> 每单收入计一次，原字段和协助保留。

[渠道收入原文](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#主归因与协助维度2026-11-13)

## 归档、方法维护与项目执行

| 什么时候查 | 适用条目与证据 |
|---|---|
| 晚发货、退款更正后，怎样重现原报表？ | `fs.data.sources` 固定付款与发货的发布版本、来源、范围及覆盖；更正回原单和原价格时段。重看旧报告沿原 revision，当前汇总注明新截止与缺日，同范围历史最后成功值注明刷新状态。[同单与跨日](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#同单采购成本与跨日查询2026-11-19) · [看板归档](../docs/planning/business-dashboard-refresh-20261025/CONTRACT.md#读取归档与刷新) |
| 该保存一条方法、当期数字还是经验？ | `fs.learning.methods` 保存有来源、适用条件和反例的方法；价格、成本、开关及结果留在有时点的业务记录。FC 报告从 `fc.reporting.methods` 选分册，按 `fc.reporting.maintenance` 在交付后记录核查日期、原文、范围和替代关系。历史经验注明原时点，候选留待原负责人审核，获准使用的版本以原审核及实际读取为据。[学习方法](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#10-hermes-的学习和决策方法) · [报告入口](reporting/fc27-monthly/README.md#事实有效期与冲突取舍) · [方法维护](reporting/fc27-monthly/MAINTENANCE.md#每次交付的最小收尾) · [知识状态](GLOSSARY.md) |
| 从保存草稿到正式发布，谁执行，怎样确认？ | `fs.project.execution` 按本次授权和原模块负责人交付。活动编辑、周更保存草稿、三页正式发布分别查原操作；其他项目沿自己的发布器、锁与回执。结果未知先核原 ID、目标与实际状态。分别记代码、CI、合并、部署、实际入口及需要的自然周期。FS-Workbench 公开，凭据和业务私有原件留在原系统。[草稿与发布](../docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md#同单采购成本与跨日查询2026-11-19) · [项目执行合同](../docs/ops/HOTFIX.md) |

> 仓库为公开仓库。凭据、生产数据库、日志和缓存不入库。

[仓库与数据边界原文](../docs/ops/HOTFIX.md)
