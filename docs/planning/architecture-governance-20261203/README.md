# FS-Workbench 架构地图与治理进度

基线 `7e32ad7d30d904c8250b95df7f7a329515f83084`。本轮按仓库源码、调用方、构建脚本和离线用例取证。任务负责人为 Codex，按本次授权在隔离分支提交并由独立评审复核。生产修订、客户数据与线上操作回执各有原入口。

## 改动前先找到哪一层

| 要改的概念 | 权威实现或入口 | 状态所有者与使用方 | 独立部署或兼容约束 |
| --- | --- | --- | --- |
| 身份、模块权限、注册 | [身份与权限](../../../docs/agents/backend-access.md)、`opt/auth-portal`、`opt/fs-access-policy`、`releases/registration` | 原门户判定用户可见范围。连接器的 AuthStore 管自己的授权记录，Catalog 和 Portal 在成员请求上检查准入 | 管理者和成员有各自取数路径，前端菜单不能授予权限 |
| Order 登录与读数 | [共享会话源码](../../../order_global_session_20261021)、[访问合同](../../../docs/agents/backend-access.md) | service 持有会话，client/order_http 给订单、报表和采购消费者提供读取 | 187 单会话，客户端失败保留原错误。Admin 与 Order 是不同系统 |
| FC27 价格、采购成本、改价 | [协议入口](../../../docs/agents/fc-pricing.md)、[现役开发包](../../../releases/fc-coins/fc-pricing-v3-20261026) | 计划修订及分段财务规则决定报价；执行器持有原操作 ID、写入回执与读回 | V6.1 和旧标量均有调用契约，归档和当前同名文件须按来源匹配；P0 自然轮按原调度与限额运行 |
| 订单、履约、客户与经营指标 | [经营看板合同](../../../docs/agents/dashboards.md)、[历史增量](../../../shared_backend_session/history_db.py)、[客户分析](../../../releases/fs-dashboard/user-analytics-20261022/source)、[范围和刷新](../../../releases/fs-dashboard/dashboard-refresh-20261025/source) | 上游订单/发货为事实，增量库持有同步水位，客户分析持有自己的快照版本，页面展示对应范围的派生缓存 | 修订、水位、退款覆盖和同单口径须随数据传递；冻结回放使用相应版本算法 |
| FC 活动配置、经营指标、页面 | [活动包](../../../releases/fs-dashboard/campaign-analytics-20261023)、[活动接线入口](../../../.agents/skills/fc-activity-wiring/SKILL.md) | 浏览器发筛选条件；Node HTTP 入口读后台订单、活动券和外部统计桥；定时刷新另行保存统计快照。日期窗口和活动身份参与缓存键 | 订单营收与活动券分别校验完整性，各持有缓存和在途请求；增量发布读指定提交和 manifest |
| 搜索排名、SEO 工作台 | [采集与快照](../../../mmoexp_google_data/seo)、[界面](../../../ui-system/modules/seo) | 来源读取器取 GSC、排名、订单等事实；存储层发布快照，界面按快照 ID 与事实哈希续页。策略编辑提交 expected_revision | 计划任务是否跑完、人工补录和自然结果分别取证 |
| 工作台主题、导航和游戏监控 | [设计系统](../../../ui-system/README.md)、[导航](../../../ui-system/modules/navigation-experience/README.md)、[情报页](../../../ui-system/modules/game-monitor) | CSS 令牌和组件定义主题；导航构建器读正式清单，门户判权限；游戏筛选属 URL，关注与主题属浏览器，采集状态属 feed | 静态/动态页面有不同首屏入口；活动和历史产物可携带独立样式副本 |
| 成员只读接口与数据目录 | [连接器](../../../fs_mcp_connector)、[容器构建](../fs-data-connector-20261109/deploy/connector/Dockerfile) | Catalog 定义可见操作和参数，Backend 执行受限读取，project 选择业务字段，redaction 处理返回文本 | 完整镜像和部分单文件覆盖均有消费者；包入口改动必须核两个部署路径 |
| 知识目录与 Hermes | [业务知识入口](../../../knowledge/navigation.md)、[系统 ADR](../../adr/0001-business-knowledge-navigation.md)、[发布包](../../../releases/fs-dashboard/knowledge-layering-20261023) | Markdown 保存出处与条件，index 记录修订，发布器核哈希，Hermes 在授权范围内读指定修订 | 当前、历史、候选和 owner 私聊各有边界，`knowledge/reviewed` 含冻结证据 |
| 多游戏运营、执行器 | [归属表](../../collaboration/OWNERS.json)、[来源映射](../../collaboration/SOURCE-MAP.json)、[运行服务](../../../opt)、[发布目录](../../../releases) | 各游戏拥有自己的商品、执行器和业务状态。共用主机或桥接程序时仍使用原身份、限额与操作账本 | 吴律负责 FC/NBA/MLB，陈超负责 D4/PoE2/Aion2。其余按归属表及模块合同核实，未列明的人不自动取得权限 |
| 配置、发布、观测与测试 | [执行规则](../../ops/HOTFIX.md)、[开发入口](../../DEVELOPMENT.md)、[CI 分派](../../../tools/pr_fast.py)、[PR 工作流](../../../.github/workflows/pr-fast.yml) | 运行环境提供私有配置，仓库保留 schema/示例；发布器拥有版本、锁、CAS、备份和回执；各模块上报自己的失败与健康数据 | 定价写入、会话重取、只读报告刷新有不同重试语义；Linux 工具、浏览器及 POSIX 权限有独立环境要求 |

```mermaid
flowchart LR
    Staff[成员入口] --> Portal[门户认证与授权]
    Portal --> Catalog[连接器数据目录]
    Catalog --> Read[受限读取与业务投影]
    Manager[管理者授权入口] --> RO[管理端只读服务]
    RO --> Facts[订单、发货与业务快照]
    Read --> Facts
    Session[Order 共享会话] --> Ingest[订单与采购读取]
    Ingest --> Facts
    Facts --> Dashboard[经营看板与活动报告]
    Rules[版本化定价计划] --> Engine[价格决策]
    Ingest --> Engine
    Engine --> Writer[Admin 写入与原操作读回]
    Sources[业务文档与原始依据] --> Index[目录与修订核验]
    Index --> Hermes[按身份读取的 Hermes]
    Theme[UI 令牌与导航清单] --> Dashboard
```

图中箭头表示业务读取或处理流向。离线明细的导入边使用相反的阅读习惯，从引用者指向被引用者。

## 全仓盘点与技术方案

对固定提交的 7,748 个 Git 路径、40 个顶层分组、355 个目录切片建立清单。3,215 个 Python 文件和 860 个 JavaScript 文件均解析成功。其余 3,673 项保留文件级记录，其中包含 HTML、CSS、JSON、shell、systemd、配置、文档、数据及资产。版本化发布资料占 5,129 个路径；其中也包含实际维护的源码。

- 依赖扫描记录 40,038 条导入记录，解析出 3,565 条仓内文件边。识别为顶层的 2,456 条边可拓扑排序；包含局部、条件和可静态识别的动态导入时有 31 个强连通组。最大组涉及 FC 定价区的 36 个文件，需要用运行与发布边界解释。
- 1,665 个动态位置、56 条歧义引用、661 条未解析相对引用单列。外部依赖和静态无法解析的其余导入同样有行号。HTTP、SQL、systemd、浏览器全局对象与发布复制关系通过上表和原合同补充。
- 得到 408 组字节相同的代码或配置、2,006 组 Python 函数 AST 相同、671 组 JS 函数文本相同。函数比较门槛为八行。三种结果有重叠，同一形状可以表达冻结回放、产物镜像或两个不同协议。
- 完整逐文件表、带行号的依赖、重复及环成员、技术栈、最近 100 个主线提交的改动频率和重跑程序随本地盘点交付。入口为 `outputs/architecture-governance-20261203/scan-coverage.md`（FC27 工作目录）。仓内仅维护可指导下一批工作的结论。

## 进度

| 提交 | 已迁移的调用方 | 基线、验证和独立复审 |
| --- | --- | --- |
| `246fce6b` | G2G、Evolutions、sales 三个公开投影复用包内递归脱敏，保留各自字段筛选 | 三个公开 project 的嵌套文本及业务标识测试，迁移前后各 16 项通过 |
| `c9559b43` | pr-fast 的 123 个整包规则统一到目录映射，更细路径及附加检查保留优先级 | 8,526 条路径与原提交结果逐条一致，独立复核 11,415 条无差异；既有 selfcheck 及 15 项测试通过 |
| `02be1d39` | 券使用和活动码营收复用单在途请求与成功缓存，各保留独立实例、验证与错误响应 | 八组读取测试 66 项通过，发布器 14 项通过。新旧提交的两个入口四次本地生成候选包，验证新增依赖只随新读取器打包 |
| `c69aa756` | 四个业务投影直接使用包级 BackendError，Backend 保留原公开导入，旧镜像单文件读取器保持兼容 | 四条直接反向依赖在原版触发回归，在新版消除；Windows Python 3.12 的 208 项中 207 通过，POSIX 文件权限 1 项按原条件跳过 |
| `64390bdf` | 两个活动读接口及统计刷新改用现有 canonicalActivity，三个页面 ID 与聚合报告 ID 的语义分别保留 | 旧代码上的特征测试 33 项通过；迁移后覆盖 10 个文件的 82 项通过 |
| `bfda1dd5` | 游戏监控的首次加载、页内导航和历史前进/后退共用六项 URL 状态解析，选中项和进行中的刷新仍属页面实例 | 合成输入构建原版和新版，Chrome 各通过 66 项，页面错误均为 0。另有 37 项 Python 回归与来源模型检查 |
| `df3fc55b` | 采购目录持有可选操作的声明，SCM 保留原公共导入。连接器 21 个包顶层模块间的可静态识别导入已无环，检测进入既有 CI | 三种身份/配置情形的六份目录结果与原版一致，19 套连接器测试全部映射；Windows 全套 209 项中 208 通过、1 项 POSIX 跳过 |
| `e6a88f86` | 父订单指标归入 SEO metrics，采集和快照分别消费同一计算，迁移两处旧 helper 调用 | 4,902 组新旧结果/异常相同，覆盖金额缺失、不同归因、重复及冲突；SEO 全套 160 项通过 |
| `3154ab5a` | 普通连接器和 Players 读取使用相同结构化凭据字段检查；独立投影及拒绝响应保留 | 700 个嵌套样例与原函数一致，Windows 全套 209 项中 208 通过、同一 POSIX 条件跳过 |
| `7adca4ab` | 上一个快照的版本核对和读取由 snapshot 持有，行动效果模块在原 savepoint 中按需调用 | 覆盖无配置和损坏的上期指针、原行回填；SEO 全套 160 项通过 |
| `c631d0e7` | Hermes 活动测试分别从同一夹具模块构造输入，三个测试模块可独立导入，CI 聚合直接运行公开来源用例 | 原组合运行 397 次，含 367 个唯一用例；新组合 371 次全部唯一，保留原 367 项并补入 4 项。新旧夹具在 12 组参数下的 JSON 内容和顺序一致 |

基线的每个循环组另有逐行审计，见本地交付目录的 `scc-review.md` 和 `scc-import-evidence.csv`。它们保留 31 组原始成员、636 条组内引用、发布证据和可运行的测试入口。按[任务池](BACKLOG.md)跟进后续。

当前提交限于本地分支；本轮无生产发布。本机 Windows 可跑选择器自检、离线单测与 Chrome。Linux 专属权限用例及 GitHub 的 Ubuntu 隔离流程须在对应环境确认。生产部署、业务入口与自然轮分别取同一版本的回执。
