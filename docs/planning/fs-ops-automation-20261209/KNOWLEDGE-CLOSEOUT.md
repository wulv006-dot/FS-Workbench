# 知识库收口

## 结论

- 分 4 个 PR 施工：
  - PR-1：文档和知识条目，最大，先做；
  - PR-2：定价参数卡，放在 FS 连接器只读侧，不动 P0；
  - PR-3：pr-fast 易变参数检查；
  - PR-4：知识发布器的两处扩展。
- PR-1 和 PR-4 合并后，用同一个合并提交发一次知识索引：
  - 先用导航模式发吴律的管理者路由；
  - 再用新增的 `--refresh-member-routes` 发原生桌面和 6 条飞书同事路由。
- PR-2、PR-3 不改条目正文，不需要发知识索引。
- 一周内 PR-1 和 PR-4 合不了，就按总司令 12/09 的决定，先用当时的 main 单独发成员路由。

## 现状（12/09 只读核对）

- **老客邮件规则散在三处**：
  - `fs.customer.lifecycle`：mid 规则；
  - `fc.marketing.attribution`：熔断 5%、停发域、首触归因；
  - `docs/planning/customer-retention-upgrade-20261206/PLAN.md`：频控、提醒、拉黑、钉钉、Mamba 导入。PLAN.md 熔断仍写 2%。
- **定价参数写死在文档里**：
  - `docs/agents/fc-pricing.md` 第 39 行写 revision 10，三平台目标 31%；
  - `HERMES-V61-CONTRACT.md` 第 21、97 行也写 rev10。第 97 行位于 `fc.pricing.constraints` 的选中段落里；
  - 现场计划已到 rev13（12/08 14:47，PS 35%、XBOX 35%、PC 31%，大额 p 0.08/0.08/0.15）。
- **两个候选一直悬着**：
  - `fc.dashboard.category`：11/06 起一直是 candidate；
  - `fs.candidate.layering`：10/23 起一直是 pending。
- **8768 不用删**：`fs.data.sources` 选中段落（BUSINESS-BASELINE.md 第 72 行）写的“Order 沿原 8768 身份”，指的就是现役共享会话。
- **控制台乱码**：`tools/knowledge_directory.py` 在 Windows 控制台输出乱码，设了 PYTHONIOENCODING 也一样。
- **线上知识路由**：管理者路由已是最新；原生桌面路由停在 11/28 的 d0a2976f，6 条飞书同事路由停在 11/30 的 d037abc1。原因和差异见 12/09 给总司令的核对报告。

## 逐文件改动清单

类型：**文档**＝只改 Markdown；**条目**＝改 `knowledge/index.json`，要升修订、重算源哈希；**代码**＝改 Python 并加测试；**CI**＝改 pr-fast。

### PR-1：文档和知识条目

| # | 文件 | 类型 | 改动 |
|---|---|---|---|
| A1 | `knowledge/customer-tracking/RETENTION-EMAIL.md`（新） | 文档 | 新条目 `fc.marketing.retention-email` 的原文，内容见下方 A |
| A2 | `knowledge/index.json` | 条目 | 新增 `fc.marketing.retention-email@retention-email-20261209`（current/effective，modules FS、FC27、marketing）；`fc.marketing.attribution` 升修订，熔断和停发域两句改成一句指向新条目；`fs.customer.lifecycle` 升修订，邮件部分改成指向新条目 |
| A3 | `docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md` | 文档 | §7 删除熔断和停发域的整句，改成链接；§1 第 72 行把 8768 改写成“Order 只经 `fs-order-session` 共享会话（本机 8768），调用方用 `fs_order_client` / `order_http`” |
| A4 | `knowledge/customer-tracking/BUYER-ID-CANDIDATES.md` | 文档 | “当前取数与维护”里的邮件句改为链接 |
| A5 | `docs/planning/customer-retention-upgrade-20261206/PLAN.md` | 文档 | 顶部加一行：本文是 12/06–12/07 的施工记录，现行规则见 `fc.marketing.retention-email`；正文不改，保留历史 |
| B1 | `docs/agents/fc-pricing.md` | 文档 | 删掉“revision 10 … 均为 31%”这条，改成：“当前计划修订、各平台 t/p/u/p_low、决策小时和价感开关，从现行参数卡（见下方 [B](#b-card)）读取；t 由周阶梯每周自动调整，文档不写当期数值” |
| B2 | `docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md` | 文档 | 第 97 行的 rev10 数值挪到“2026-11-28 合同修订明细”（历史段，不在 constraints 选段内），选段内只留规则。`revision-10` 锚点保留 |
| B3 | `knowledge/index.json` | 条目 | `fc.pricing.constraints` 升修订（选段正文变了） |
| C1 | `knowledge/index.json`、`knowledge/CANDIDATES.md` | 条目 | 两个悬空候选按 C 处理 |
| E1 | `tools/knowledge_directory.py`、`tools/knowledge_closeout.py` | 代码（小） | 入口处 `sys.stdout.reconfigure(encoding='utf-8')`，stderr 同样处理；加一个测试：子进程用 cp936 环境跑 `--find`，输出能按 UTF-8 解码 |
| H1 | `knowledge/reporting/fc27-monthly/BUSINESS.md` | 文档 | 写入吴律 12/09 的毛利额目标口径（见下方 H，汇率待拍板） |
| H2 | `knowledge/index.json` | 条目 | `fc.reporting.business` 升修订 |
| — | `knowledge/CATALOG.md` | 生成 | `python tools/knowledge_directory.py --write` 重生成，再跑 `--check` |
| — | `releases/fs-dashboard/knowledge-layering-20261023/deploy/release.py` | 代码（小） | `NAVIGATION_REFERENCE_SOURCES` 和 `NAVIGATION_REFERENCE_SECTIONS` 加上 `fc.marketing.retention-email`，照 #1522 的做法 |
| — | `knowledge/navigation.md` | 文档 | 客户与订单表格加一行“老客邮件发什么、何时停发”，指向新条目；导航升修订，`source_references` 固定新条目修订 |

收尾：按 `docs/planning/knowledge-layering-20261023/CLOSEOUT.md` 跑 `python tools/knowledge_closeout.py plan`，用工具给出的受影响条目核对上表。

### PR-2：定价现行参数卡（FS 连接器只读侧，不动 P0）

总司令 12/09 决定：参数卡不改 P0 的 fc27-cloud-api（定价 v3 API 一行不改），在 FS 连接器只读侧实现，不走 P0 部署流程。

| # | 文件 | 类型 | 改动 |
|---|---|---|---|
| B4 | `fs_mcp_connector/catalog.json` | 代码 | 新增操作 `coins.pricing_parameters`，管理员范围、只读。计划参数直接复用定价 v3 已有的只读 GET `plans`（以及 `weekly-ladder/<plan>`），只加映射，不改上游 |
| B5 | FS 只读服务（fs-business-range，8931）新增一个只读路由 | 代码 | 只补 GET `plans` 里没有的两项：价感开关（只读 `/etc/fc27-cloud/v6-price-perception.json`，附 mtime）和周阶梯是否自动。若 `plans` 和 `weekly-ladder` 已经覆盖周阶梯状态，就只读开关文件。必须用到计划库时，只能以 SQLite 只读 URI（`mode=ro`）打开 `/var/lib/fc27-cloud/v3/control.sqlite3`，不加锁、不写 |
| B6 | 测试 | 代码 | 返回字段齐全；只读（不入队、不写库、不开写连接）；开关文件缺失返回 `unknown`，不能当 `off`；上游 `plans` 报错时如实返回错误，不补默认值 |
| B7 | `docs/agents/fc-pricing.md` 的参数卡链接 | 文档 | PR-1 先指向“FS 连接器 `coins.pricing_parameters`（施工中）”，PR-2 合并后改成正式链接 |

部署只发布 FS 只读侧（连接器目录和 8931 的只读路由），按该模块原发布器走，不动调度、worker、采集、Order 会话、Admin 通道。施工方开工时核对：8931 的发布单元会不会顺带重启共享服务，如果会，按原发布器的空闲准入窗口执行。

### PR-3：pr-fast 易变参数检查

| # | 文件 | 类型 | 改动 |
|---|---|---|---|
| F1 | `knowledge/volatile-params.json`（新） | CI 配置 | 登记易变参数：名称、代码位置（文件加正则）、对应的知识原文和条目 ID |
| F2 | `tools/pr_fast.py` | CI | 新检查 `volatile-knowledge-sync`，规则见下方 F |
| F3 | `tools/pr_fast_volatile_params_test.py`（新） | CI 测试 | 改了常量没改条目→失败；同时改了→通过；只改注释→通过 |

### PR-4：知识发布器两处扩展

| # | 文件 | 类型 | 改动 |
|---|---|---|---|
| G1 | `tools/prepare_order_email_knowledge.py` | 代码 | 新模式 `--refresh-member-routes`，规则见下方 G |
| G2 | 同上，加 `release.py` | 代码 | 导航模式允许“显式授权的新 ID”加进管理者路由的 `entry_ids`（这次只用于 `fc.marketing.retention-email`）。清单里加一个 `grantedEntryIds` 字段，inspect 时逐个列出 |
| G3 | `releases/fs-dashboard/knowledge-layering-20261023/tests/` | 测试 | 见下方 G 的测试清单 |

## A. 新条目 `fc.marketing.retention-email` 写什么

只写现行规则，每项一两句，数字旁边注明以代码或配置为准：

1. **三类自动邮件**：券到账；待注册提醒（发券 48 小时后仍待注册）；券到期提醒（已到账未用、离到期 36–48 小时）。每类有独立开关。
2. **频控**：同一人 72 小时最多 1 封、30 天最多 4 封；客户当地 00:00–07:00 不发。
3. **熔断**：近 7 天已受理的邮件里，退信 ≥ max(3, 5%) 或投诉 ≥ max(1, 0.1%) 就停发并告警；退信不算停发域。停发域以 `PAUSED_MAIL_DOMAINS` 配置为准（配置化正在另行施工，条目不抄名单）。
4. **全局拉黑**：Mamba 退订和 Mamba 黑名单收进 FS，只增不减，不回写 Mamba 订阅状态。
5. **告警**：钉钉“游戏运营组”，同一件事 6 小时内只报一次。
6. **日上限**：高和超高优先，至少留 30 封；mid 用剩余额度。当前上限读配置。
7. **大促群发**：FS 圈名单，打一次性标签 `CAMP-YYYYMMDD-xxx` 导入 Mamba。没有 originId 的联系人走后台“覆盖导入 + 叠加标签”，关掉“设置为订阅”。吴律回“发”才正式发送。
8. **文案约束（吴律 12/09）**：客户邮件和人工一对一触达模板都不写券的封顶金额。
9. **不在本条**：mid 入组和对照（见 `fs.customer.lifecycle`）；邮件效果归因（见 `fc.marketing.attribution`）。

<a name="b-card"></a>

## B. 现行参数卡

`coins.pricing_parameters` 返回（计划参数来自定价 v3 已有的 GET `plans`，开关来自开关文件）：

- `plan_id`、`revision`、`revised_at`、`revised_by`；
- 每个平台：`t`、两段的 `p`、`u`、`p_low`，`schedule_hours`，`promotion_guard`（窗口、`max_absorb`）；
- 周阶梯：是否自动、下次评估时间、上次动作；
- 价感开关：读 `/etc/fc27-cloud/v6-price-perception.json`，每平台 `off`/`shadow`/`live`，加上文件 mtime；
- `read_at`。

不做文档自动生成，原因是文档一生成就会落后。规则文档只说“去哪里读”，数值以接口为准。周报、方案和 Hermes 都引用接口返回的 `revision` 和 `read_at`。

<a name="c-candidates"></a>

## C. 悬空候选

| 条目 | 建议 | 理由和待核 |
|---|---|---|
| `fc.dashboard.category@fc-dashboard-category-v1-20261106` | 施工方先核现场验收状态：已验收就转 current，否则归档（总司令 12/09 定） | dashboards.md 说“代码存在不代表已部署”。施工前先读 `docs/planning/fc-dashboard-20261106/IMPLEMENTATION.md` 的验收状态，再加一次线上只读核对 |
| `fs.candidate.layering@proposal-1` | 直接归档，注明“未采纳，由 CLOSEOUT 流程取代”（总司令 12/09 定） | 10/23 的分层提议，五层结构已经按其他路径落地 |

<a name="wulv-1209"></a>

## H. 吴律 12/09 口径写进知识库

1. **12 月毛利额目标**：$235.6k，完成度按经营看板“Order 发货统计人民币毛利”（发货交易日、销售减采购，不是净利润）。范围默认 MMOEXP 全站的 FC27，这一点**待确认**。人民币折美元有三个选项，**需拍板**：

   | 选项 | 做法 | 好处 | 问题 |
   |---|---|---|---|
   | ① 定目标时的固定汇率（推荐） | 全月用一个汇率，比如财务预算汇率 | 进度稳定，不受汇率波动；和定目标时的口径一致 | 需要吴律给出当时用的汇率 |
   | ② 管理台现有方法 | 美元毛利 = Admin 美元销售 × (发货毛利 ÷ 发货销售)，不涉及汇率 | 管理台已经在用，不新增数据源 | 付款口径的销售乘发货口径的利润率，两种人群混在一起；和看板人民币数对不上 |
   | ③ 按日汇率 | 每天的发货毛利按当日汇率折算后累加 | 最贴近实际 | 要新接汇率来源，数字每天会小幅变化 |

   还要确认：日期按发货交易日（看板口径）还是付款日；12/01–12/31 是否都按北京时间。
2. **客户邮件不写封顶金额**：写进 A 第 8 条。
3. **rev13 的 35% 不是定值**：写进 B1，规则是“t 由周阶梯每周自动调整，任何时点以参数卡为准”。

<a name="f-check"></a>

## F. pr-fast 易变参数检查（轻量）

- 只看 PR 差异里**改动的行**是否命中 `volatile-params.json` 登记的正则。首批登记：
  - 熔断阈值：`bounce_limit`、投诉阈值；
  - `PAUSED_MAIL_DOMAINS`，配置化后改登记配置文件路径；
  - 频控 72 小时 / 30 天 / 4 封；
  - 日上限默认值；
  - mid 券模板 ID 和天数；
  - 定价 `margin_band` 的默认值和范围（28%–35%）。
- 命中时，PR 必须同时：
  - 改到对应的知识原文文件；
  - 在 `knowledge/index.json` 里给对应 ID 升修订。
  
  否则失败，并提示“改了 X，请同步 `<条目ID>` 的原文并升修订”。
- 豁免：提交信息里写 `volatile-sync: n/a <理由>`。豁免会打印出来供审查，不静默通过。
- 不做语义比对，不检查数值是否一致，避免误报。

<a name="g-refresh"></a>

## G. `--refresh-member-routes`

- **输入**：和导航模式一样的 187 快照（策略、各路由目录、受保护哈希）、合并提交 C。
- **只动**：`native.routes[*]` 和所有 owner 不是 wulv 的 `task_routes`。
- **每条路由**：
  - 保留原来的 ID 集合：有 `entry_ids` 的按 `entry_ids`，没有的按原目录里 current 条目的 ID 集合；
  - 每个 ID 换成 main 的 current/effective 修订；
  - 不加 ID，不删 ID；
  - main 里找不到某个 ID 的 current 修订时整体拒绝。
- **输出**：
  - 新不可变目录 `knowledge-releases/fc-v61-average-discount-20261113-r1-<C>/`，按选择集合分 `catalog-N`；
  - 策略文件只改这些路由的 `catalog` 和 `sha256`；
  - 管理者路由、business-baseline、读取器都进 `unchangedRequired`；
  - 不带任何服务动作。
- **测试**：
  - 管理者路由逐字节不变；
  - 每条成员路由的 ID 集合不变、修订等于 main；
  - 源哈希漂移时拒绝；
  - 输出目录已存在时拒绝；
  - 快照策略和现场 CAS 不符时拒绝；
  - 某条路由的 ID 在 main 没有 current 修订时拒绝。

## 发布衔接（和线上索引更新不打架）

1. PR-1、PR-4 合并，得到提交 C，CI 绿。
2. **导航发布**（管理者路由），按 `MMOEXP-NAVIGATION-PUBLISH.md`：
   - 公开源码包、187 私有阶段目录、`--mmoexp-navigation`；
   - 清单里 `grantedEntryIds=["fc.marketing.retention-email"]`；
   - inspect，然后 apply。
3. **成员路由发布**：同一个 C，新开阶段目录，重新抓快照（策略哈希已经变了），跑 `--refresh-member-routes`，inspect，然后 apply。
4. 两次发布串行进行，各用自己的 release ID。中间不跑其他知识发布，靠策略文件 CAS 兜底。
5. **读回**：
   - 8 条路由的目录哈希；
   - 每条路由用现役 `knowledge_catalog.select()` 只读选一次；
   - 在 FS 上吴律的 Hermes 新开一轮，用 `fs_get_knowledge_index` 看到 `fc.marketing.retention-email` 和新修订；
   - 关掉本次 journal 的 awaiting 状态，并补记 11/28、11/30、12/09 三次发布的验收。
6. **回退**：每次发布各自按原发布器 `rollback --backup /var/backups/fs-navigation-20261006/<RELEASE_ID>` 回退，先退成员路由，再退导航。

## 验收

- `python tools/knowledge_directory.py --check` 通过；pr-fast 全绿。
- `git grep -nE 'revision 10|均为 31%'`：命中只剩历史段落。
- `git grep -nE '2%'`：在现行条目原文里不再出现熔断 2%。
- PR-2 部署后：`coins.pricing_parameters` 返回的 `revision` 与现场计划一致，价感开关与 `/etc/fc27-cloud/v6-price-perception.json` 一致；fc27-cloud-api 和调度器的进程、哈希均未变化。
- PR-3：在一个演示分支上改 `bounce_limit` 不改条目，pr-fast 失败；同时改了，pr-fast 通过。
- 知识发布：8 条路由读回全部和 C 一致，管理者路由能读到新条目。

## 风险和回退

- **成员路由内容变多**：只升修订不加 ID，不扩权限。飞书同事会看到熔断、mid 规则，属于已授权的业务规则。
- **参数卡不碰 P0**：只在连接器和 8931 只读侧加东西，fc27-cloud-api、调度器和 writer 不变；回退就用原发布器撤回只读路由和目录映射。
- **易变参数检查误报**：可以用提交信息豁免，规则只看改动行。
- **新 ID 授权**：管理者路由加 ID 属于授权变更，范围只限吴律本人路由，已列在清单 `grantedEntryIds` 中供拍板。
