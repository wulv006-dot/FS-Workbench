# FS 数据连接器

通过远程 MCP 提供 FS 只读数据。每位用户在原 FS 登录后独立授权；查询复用原网关及权限，不把管理员身份、FS Cookie 或后台凭据交给 AI 客户端。

当前业务操作、范围与覆盖缺项以本人 `fs_list_data_sources` 返回为准。目录不接入Hermes会话、代理和历史生成报告；客户追踪业务明细、活动统计及获准FS知识文本保留。当前AI获得数据和方法后自主分析，不要求固定报告模板。数量不证明所有数据已完整接通；部署、真实入口与客户端证据分别见 [验收记录](../docs/planning/fs-data-connector-20261109/ACCEPTANCE.md) 和 [真实验收](../docs/planning/fs-data-connector-20261109/LIVE-ACCEPTANCE.md)。本轮目录调整须单独发布后才生效。

<a id="coins-pricing-parameters"></a>

## FC27 Coins 现行参数卡

用本人 FS 管理员会话在 `fs_list_data_sources` 选 `coins`，再调用 `fs_query_data`。

```json
{"operation":"coins.pricing_parameters","arguments":{}}
```

周报、方案和 Hermes 引用 `revision` 与 `read_at`。每个平台的 `small`、`large` 分别为低于 1000K、1000K 及以上。参数卡返回生效计划的 `t`、两段 `p/u/p_low`、北京时间决策小时、活动让利窗口和上限。修订回执缺少可核时间时，`revised_at` 为 `null`。周阶梯的 `next_evaluation_at` 是预计自然轮到期时间，实际评估还需该轮完成且昨日 ES 就绪。`last_action` 保留最近同一时刻的各平台动作，尚无记录时为空数组。

价感开关附文件修改时间。缺文件或缺平台时对应值为 `unknown`，文件格式错误或计划库不可读时查询报错。发布与运维读回见下方步骤。

### 发布单元与只读核验

187 的 `fs-business-range.service` 以现有 root 身份运行 `/opt/python39/bin/python3 -B /opt/fs-exact-range-20261001/range_api.py`，监听 8931，并在同一进程承载 8940。该身份已有权限读取计划库和开关文件。现有 Nginx GET `/dashboard/fs-home/range.json` 经 FS 登录核验，将受信的用户名传给 8931 的 `/range`。本次新增查询模式和管理员校验复用该路径。

共享进程还处理经营范围、Hermes 会话、客户跟踪及报告。2026-12-09 只读检查中，原发布器的 `inflight` 十一项计数均为零。实际发布时须在原准入锁内重新核实。准入、备份、CAS、启动读回和失败处理沿用[现役发布器的 8931 单元适配方式](../docs/planning/fc27-weekly-console-20261109/deploy/cardinality-fix/release.py)。

#### 获得发布授权后执行

1. 以已合并提交准备本次增量和新 release ID。现场重新取 8931 的 `range_api.py`、连接器在用镜像 ID、unit、镜像内 `/app/fs_mcp_connector/{catalog.json,backend.py}` 的 SHA256。记录 `fc27-cloud-api.service`、`fc-pricing-v3.service` 的 MainPID、启动时间、执行文件和在用定价代码哈希，供前后核对。
2. 8931 阶段只安装同目录的 `coins_pricing_parameters.py`，并在现役 `range_api.py` 的 `fc-project-review` 分支前叠加本次 GET 分支。源码树的整份历史 handler 与现场版本不同，按发布当时的现场基线生成候选并核对唯一插入点。连接器基于在用镜像生成增量，只叠加本次 catalog 和 backend 的差异，核对其他现役操作仍在。两个产物分别固定变更前后哈希。
3. 先发布 8931。在原发布器内为本次目标准备独立阶段清单及空闲窗口，执行 `inflight`、`inspect`，核对作用域及哈希，再 `apply <manifest_sha> <release_id>`。共用模型或任务在途时等待原窗口。发布器在持有原有准入保护期间重启共享的 `fs-business-range.service`，等 `/health` 和新查询就绪。仅使用本次目标清单，历史发布目录有各自固定的文件集合。
4. 连接器使用[原镜像更新器](../docs/planning/fs-data-connector-20261109/deploy/connector/update_connector_image_187.py)，在独立阶段按现役基线绑定前镜像、unit 哈希及合并提交，先检查镜像，随后 `--image-id <id> --apply`。它只切换 `fs-data-connector.service` 镜像；沿用 OAuth 卷、既有共享卷和登录权限。
5. 管理员经真实 `fs_list_data_sources` 和 `fs_query_data` 调用[正式操作](#coins-pricing-parameters)。同一修订核对三个平台的计划归属、两段参数、周阶梯控制与提案，按文件内容和 mtime 核价感开关。保存 `revision`、`read_at` 及返回状态。普通成员核目录不可见、直接调用被拒绝。记录 8931、8940 共享进程就绪及 P0 两个服务的进程、启动时间和代码哈希前后对照。
6. 未知结果先沿原 ID 查 journal、unit 和在用镜像。需要回退时先用本次连接器更新器 `--rollback`，再以本次 8931 的备份和 manifest 哈希走原 `rollback`，核验两边原入口。回退范围为本次文件及连接器镜像。

#### 数据来源

主线及 187 的定价 v3 `api.read('plans')` 先构造 `runtime.ledger()`，其 `Ledger.__init__` 打开普通可写连接、建表并检查迁移。缺索引时迁移会回填。`weekly-ladder/<plan>` 只有 POST 操作。按 12 月 9 日施工裁定，8931 使用 SQLite URI `mode=ro`，在同一个读事务内读取原库的归属、计划、修订回执和阶梯记录。该路径不加载定价 Ledger。回执未记载修订时刻时保留空值，自然轮快照时间与修订时间分别解释。

## 本地验证

在仓库根目录，使用独立 Python 3.12 环境：

```text
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r fs_mcp_connector/requirements.txt
.venv/Scripts/python.exe -m unittest discover -s fs_mcp_connector/tests -v
```

Linux 将 Python 路径替换为 `.venv/bin/python`。测试使用临时数据库、模拟上游和本机 HTTP，不读取生产业务数据。

## SCM 采购与发货

Agent 从 [FC27 采购与履约查询手册](../knowledge/scm-procurement.md) 开始。手册包含一周查询示例、候选及批次连接键、分页和 Order 对账口径。

在目录查 `scm-procurement`。用 `scm.comparisons` 按创建日期遍历报价，传入 `start`、`end`（含首尾，最多 31 天）、`page`。上游按租户分页，过滤后的空页仍以 `next_page` 决定是否续页。用比价 ID 查 `scm.candidates`，用采购单号查 `scm.shipments`。发货按 `ship_time` 归期，区分业务类型、币种和终批状态。跨周发货需要追踪之前创建的采购单。订单限 MMOEXP 全单均为 FC 27 Coins 的记录。

沿用连接器私有卷，在 OAuth 数据库同目录提供 `scm-private.json`，仅服务账户可读（0600），包括 `app_key`、`app_secret`、可读 FS 用户名数组 `subjects`。配置缺省时 SCM 操作不注册。目录与查询同时校验用户清单和原 FC 云端监控权限。只签名采购商比价和订单的列表及详情 GET。

## 用户分析和客户维护

用户分析按 `users.catalog` 的范围和截止发起 v4 查询，FC 系列用 `game=series:FC`。按同一 `snapshot_id` 查汇总、分节或获准名单。管理员查 FC27 维护分组用 `customer_tracking.stage_groups`，同传 `tier`、`stage`、`customer_type`，按 `next_offset` 继续。版本和详细口径见[数据方法](../docs/planning/fs-data-connector-20261109/DATA-METHODS.md)。

## 启动配置

通过服务环境设置下列变量，再从仓库根运行 `python -m fs_mcp_connector`。这里是运行契约，不是已经生效的生产配置。

| 变量 | 用途 |
| --- | --- |
| `FS_CONNECTOR_ISSUER` | 已验证的公共 HTTPS 授权服务地址，例如 `https://fs.example/connector`；示例域名不能用于生产 |
| `FS_CONNECTOR_ORIGIN` | 原 FS HTTPS 站点根地址，不能包含路径或凭据 |
| `FS_CONNECTOR_DATABASE` | 服务独占、限制访问的 SQLite 文件绝对路径；不得入库或放入公开目录 |
| `FS_CONNECTOR_PORT` | 已核实未占用的独立端口；进程只绑定 `127.0.0.1` |
| `FS_CONNECTOR_PORTAL` | 原 FS 认证服务的本机 HTTP 地址，默认 `http://127.0.0.1:8895` |
| `FS_CONNECTOR_KNOWLEDGE_ROOT` | 已发布知识根目录；现役为 `/var/lib/fs-hermes-fc/fs`，必须由真实用户匹配原FS/data路由；不配置时知识查询明确不可用 |

MCP 地址为 `FS_CONNECTOR_ISSUER + /mcp`。浏览器授权需要同站原 FS 登录 Cookie；对外反向代理应转发连接器路由及其 discovery 路由，并保留原 FS 登录入口。部署前必须核对现役登录、Cookie 范围、HTTPS 证书、端口及反向代理，不能仅启动进程即宣布可用。

数据库保存哈希后的令牌及授权状态，也保存服务端代持的 FS 会话，因此应按凭据文件保护和备份。原 FS 会话过期后需要用户重新登录授权；刷新令牌不会延长或绕过原 FS 登录有效期。授权页复用原FS主题；登录用短续接ID，完整OAuth参数留在服务器，适配原512字符返回地址上限。Players子会话仅服务器持有，复用原共享认证流程，不向模型返回CSRF或SID。部署需同时包含原UI三项共享资产、知识选择器及`tools/export_fs_space.py`，不可仅复制连接器目录。

## 客户端接入契约

- ChatGPT：添加远程 MCP 地址，选择 OAuth，实际回调地址以该账号或工作区的管理入口为准。个人账号与团队工作区分别验收可用入口和管理员分发；团队分发不代替成员自己的 FS 授权。
- Codex：登记同一远程 MCP 地址并完成 OAuth 登录。主机与副机各自保存授权，不能复制另一位成员的凭据。
- DeepSeek Harness：已查阅开源主分支支持 Streamable HTTP 和 stdio；副机实际安装版本待核对。若其版本没有 OAuth 登录流程，需验证标准 OAuth 本地桥接后再提供可安装配置；不能把手工复制短期 token 当作交付。

以上是接入契约；各真实客户端当前通过与未验项目以真实验收记录为准。

## 查询与扩展

`fs_list_data_sources` 返回当前用户可见的操作、参数、覆盖缺项与 `data_methods` 方法口径；方法中的操作引用同步按原权限过滤。月报等问题可按需发现原范围、选择汇总与补查详情，由当前AI自行分析归因，不触发Hermes任务或报告生成。`data_methods` 是可选方法导航，不强制全量拉取或固定报告结构；其中来源哈希为仓库方法版本，不是现网数据完整性证明。详见 [数据与方法](../docs/planning/fs-data-connector-20261109/DATA-METHODS.md)。`fs_query_data` 接受 `operation` 和 `arguments`。操作必须已在当前目录注册，不接受任意 URL、SQL 或身份覆盖。新增映射前核对当前源码、调用参数、现役路由、权限和是否触发写入，并补对应合同测试。

上游分页、206、部分覆盖及错误保留；连接器不将缺失补零，不将第一页当全量。实时订单的 20 条分页、28 天单窗口及 365 天边界只应用于该接口。查询单个已知客户邮箱使用 `orders.customer`。按条件筛出买家邮箱时，在 `data-analysis-tools` 模块先读 `orders.email_options`，再用 `orders.email_page` 遍历每个查询窗口的游标。邮箱筛选沿用原受限 POST 和 private 权限，邮箱不进入 URL 或日志。

按2026-11-09用户修订，原权限范围内的邮箱、UID、原订单号和业务明细直接保留给模型继续查询；不强制匿名汇总。字段投影与文本处理只移除凭据和未核后台原始载荷，不把客户业务标识当作凭据。

官方参考：[OpenAI MCP 认证](https://developers.openai.com/plugins/build/auth)、[DeepSeek MCP 客户端](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.md)。
