# 状态与配置所有权

业务状态由能验证并提交变更的模块持有。查找入口时，先确认进程、数据库文件和提交协议。UI、本地缓存和历史回放可以持有同名字段，实际可执行的操作由各自合同决定。

| 状态 | 验证与持久化位置 | 调用方及兼容边界 |
| --- | --- | --- |
| 连接器客户注册与授权 | [AuthStore](../../../fs_mcp_connector/auth.py) 持有数据库，创建并读写 `clients`，运行配置提供数据库位置 | [连接器](../../../fs_mcp_connector) 在请求中使用授权结果；权限检查还要经过对应目录和投影 |
| SEO 每日指标与快照 | [snapshot](../../../mmoexp_google_data/seo/snapshot.py) 创建并填充 `daily_metrics`，按快照版本发布；行动效果以原事务边界读取上一版 | [工作台](../../../ui-system/modules/seo) 按选择的版本读取，同一版本参与导出和续页 |
| 客户成员索引 | [user_member_index](../../../releases/fs-dashboard/user-analytics-20261022/source/user_member_index.py) 创建、写入并查询 `member_projection_bodies` | 客户分析按索引版本读取；原始订单及同步水位有独立所有者 |
| Hermes 活动周更授权 | [campaign_weekly](../../../releases/fs-dashboard/hermes-v2-core-20261020/source/campaign_weekly.py) 持有 `campaign_weekly_grant` 的提交与读取 | 推荐入口还会校验委派对象与输入；跨包调整要核已有增量发布器 |
| 社区试点领取与正式发券 | [试点](../../../opt/mmoexp-fc-community/black_friday_pilot.py) 使用 `claims.sqlite3` 及三字段 [ClaimStore](../../../opt/mmoexp-fc-community/black_friday.py)。[正式活动](../../../opt/mmoexp-fc-community/black_friday_claims.py) 使用独立账本、邮箱摘要、可空会员、投递槽位与回执 | 两边均有名为 `claims` 的表。试点重放返回档位与是否首次，正式入口须能继续待注册或未完成的投递操作 |
| 定价采集作业及浏览器进度 | [定价页](../../../releases/fc-coins/fc-pricing-v3-20261026/source/fc-pricing-v3.js) 将 `fc-v3-collect-job` 放在会话存储中；服务端执行状态和写入回执由[定价执行合同](../../agents/fc-pricing.md)定位 | 刷新页面可恢复展示。判断真实写入结果需查原操作 |
| 游戏雷达与历史情报 | [构建器](../../../ui-system/modules/game-monitor/build.py)使用发布环境提供的雷达地址。雷达维护方更新页面里的游戏数据 | 工作台菜单和旧书签均打开雷达。FS 旧情报已停采，SEO、Hermes 和成员入口按原权限和时间读取历史快照 |
| MMOEXP 主站新闻 | [新闻任务](../../../ui-system/modules/game-monitor/backend/discovery.py)发布官网文章快照及最近一次采集状态 | Hermes 按 FC27 查询，获准成员通过原接口读取。失败或没有可用文章时保留上一份正文和原有效期 |
| 活动报告缓存 | [活动包](../../../releases/fs-dashboard/campaign-analytics-20261023) 的券使用和优惠码营收分别持有请求中的窗口、成功值与过期时间 | 请求按活动与时间窗口去重，各读取器分别处理完整性与上游错误 |
| Order 会话与业务读取 | [会话服务](../../../order_global_session_20261021) 持有登录状态，客户端向共享服务借用已授权读取 | 业务模块各自持有查询输入和业务结果；详见[读数路径](../../agents/backend-access.md) |

## 固定基线的逐行索引

对 `7e32ad7d` 的 4,564 个 Python、JavaScript、HTML 和 SQL 文件扫描字面量，得到 6,741 条去重的标识与访问记录，覆盖 1,062 个文件、5,977 个不同的文件行。其中 SQL 名称 5,773 条、环境变量 555 条、浏览器 localStorage 209 条、sessionStorage 204 条。多行 SQL 以执行调用起始行定位。按名称去重后分别为 280、233、18、20。1,399 项按名称、载体和目录分组。CSV 只记录标识、角色、文件和行号。

Python 识别直接使用 `os` 的环境调用和执行字符串字面量的 SQL 接口。508 个非字面量 SQL 调用和 20 个动态 Python 环境变量位置单列。浏览器与 JS 使用词法匹配，可能包括测试或注释。SQL 名称可以指表、视图或查询别名，同名也可能属于不同数据库。HTTP、文件系统、动态生成的存储键和模板需要沿上表的实际入口查证。

本地证据包中的 `state-baseline/state-sites.csv` 可按键、文件、读、写或定义筛选，`state-by-slice.csv` 可按目录认领，`state-summary.json` 给出覆盖。模块全景及交付边界见[架构地图](README.md)，待决取舍见[任务池](BACKLOG.md)。
