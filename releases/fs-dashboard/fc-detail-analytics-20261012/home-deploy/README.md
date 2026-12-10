# 187 FC27 首页后台快照

## 读写路径和时间

登录首页、切换期间及手动重试都从现有已鉴权的 range 路由读取已发布版本。今天四卡继续读取已发布的 `today.json`，目标配置也继续使用当前账号的管理台 GET。今天与本月含北京当天，近七天只含昨天及以前七个完整自然日。旧首页壳的昨日经营检查读取同一后台的昨日汇总。

`fs-home-precompute.timer` 是本功能唯一的新调度，触发一个串行 oneshot。每天的已付款及发货输入保存到 `/var/lib/fs-business-ranges/fc-home/inputs.sqlite3`，成熟的日期和今天的新增时段共用现役 FC 原生聚合。毛利率按匹配分母重算，按日拼接时支付或发货标识冲突、发货归属版本冲突会在当轮剩余预算内按原完整区间复核。源没有变更游标，当前日每 6 小时及封日时全读，闭合日超过 24 小时后每个有余量的时段重读一个最早核验日。迟到、删除和已见记录修订分别计数。每个输入块保留真实范围和读取时间。长期满载可能推迟回看，不能承诺每个闭合日每日都已复查。

汇总按完整原生区间采集。主站四卡沿用 MMOEXP 的 Admin 渠道和 Order 参考率。FC27 目标环使用全部网站付款销售额和同期间 Order 利润率，按管理台 `project_summary` 最终金额的美分精度显示。四个平台投影（全站、PS、Xbox、PC）一同写入 `published.sqlite3` 的同一笔事务。键包含授权范围、首页及来源 profile、日历起止、指标、粒度、平台、筛选和已安装来源版本。原始行仅在私有工作目录中，前端接收汇总与覆盖信息。

读取端以 SQLite `mode=ro` 打开文件。未就绪会立即返回状态。采集失败保留同键有效版本并标过期，拒权返回 403。当前文档损坏可读取同键上版。今天小时走势的源截止严格超过 90 分钟时提示“数据较旧，正在更新”，恰好 90 分钟仍正常显示。页面持续打开时也会更新提示并在北京午夜切换期间；当天首份还未发布时显示等待说明。其他开放区间的发布年龄或来源截止年龄达到 75 分钟即标过期，闭合周明细为 48 小时，闭合汇总为 13 小时。页面分别显示北京截止、距截止时间及发布年龄。自然日或月份变化后，新的区间独立等待首版。按 11:26 的源截止举例，12:14 查看时已距截止 48 分钟，即使发布更晚。缺失金额显示未知，原生部分覆盖及其平台小计合同随投影保留。

## 错峰依据与容量

2026-12-10 在 187 只读核对 V3 控制账本、systemd 配置和运行中采集器源码。观察的 24 个小时自然改价周期从每小时 :15 开始，耗时约 30–222 秒，最晚至 :18:42。写后结果或对账另有 :00–:05、:21 及一次 :29–:32 的记录。交易采集器定时按 120 分钟周期使用共享 Order。这些数值仅描述观察窗口。

- 每小时北京时间 :26 启动，:50 起停止接纳新的源请求。systemd 219 上采用本机时区、`AccuracySec=1s`、`Persistent=false`、`Restart=no`，批准发布时复核宿主时区。默认单实例、单请求串行。作业启动上限 28 分钟，超时由 systemd 终止本作业。已提交给共享来源的请求以原通道实际回执为准。
- 进入数据源前检查 V3 运行中的任务、未来 3 分钟到期的排队任务和资源租约，仅用只读 SQLite。每次 FC Admin 调用及 Order 每页之间再次检查。已有交易采集锁和缓存维护锁继续有效。遇到占用立即让出，下一自然时段从已持久化日期继续，错过时段不补发，浏览器重试没有排队能力。首轮冷月需要多久由实际日期、请求耗时和让出次数决定。
- `journalctl -u fs-home-precompute.service` 通过 `home_cycle` 输出 queue / admin / order_pages / native_summary / attribution 秒数，`order_page` 记录页序和单页秒数，`input_timing` 记录一个区间的分段耗时，`published` 关联本轮启动、来源截止及该部分发布时间。完成总时长还含本地投影、SQLite 和未计入单个上游阶段的时间。日志仅保留时刻、区间、序号、状态、计数和耗时。
- 后续游戏容量盘点（本阶段只读）：187 的 `profit-history` 按 profile、日期、站点、Order gid、类别和过滤维度保存已闭合日，单批最多四日，共用单个 Order 汇总池和同一 collector.lock。12 月 10 日盘点全部网站、全部类别的 12/1–12/9 磁盘日缓存，MMOEXP 有 9/9，FC27 有 8/9，D4、POE2、WOW_FOREVER、AION2 各为 0/9。FC 首页小时/日走势使用 fc-detail，不能拿 FC 的 profit-days 补今天。D4 的既有 `source_read_failed` 只有通用错误，缺缓存的其余游戏不能据此归为同一故障。
- 接入后续游戏前，以 FC 自然轮实际剩余时间为准。4 个冷 profile 共缺 36 个闭合日，从空缓存各需至少 3 批，按现役每批最长 210 秒排预算可达 42 分钟，超过一个 24 分钟可接纳窗口。后续应让 FC 优先、同一时段串行分批，预热达到 HTTP 200 后逐项核可用日数、实际值、截止和币种；符合热读 ≤2 秒、首次请求窗口 ≤60 秒与首页首读 1–3 秒分别计时。当前定时器只跑 FC 首页，后续阶段由协调方另行安排。
- 全站进度可沿用 `/dashboard/management/daily-v2.json` 的现有鉴权 facts。187 的 12/10 自然产物 00:35 生成，含 22 个项目的月值、预计、目标、截止和版本，经营时间止于 12/9。对有目标权限且接受截至昨日的管理者，一个既有 GET 可替代逐游戏 5–22 次读取。它与当天时点的 FC 估算及普通成员可见范围有差别。采用前应按真实角色回读并保证目标编辑版本一致。本版沿用现行权限及截止，不增加批量接口。

## 已完成的预发布核验

187 原生 FC 数据的同输入只读重放，今天 12/10 截至 11:32 共 12 个小时点，近七完整日 12/3–12/9 共 7 点，本月 12/1–12/10 截至 11:16 共 10 点。三个期间的全站及三个平台，其毛利合计和每个时点均与现役聚合一致。归档完整区间中，FC27 12/1–12/9 的目标环与管理台同输入核至美分，MMOEXP 12/3–12/9 和 12/1–12/9 的四卡分别 4/4 一致。原始行及金额留在 187。12/10 当月首次约 983 秒、今日小时样本约 157 秒来自前序测量，不能据此认定与 #1540 同因。

本地 Chromium 通过已渲染的完整首页测试，登录与网络上游使用 fixture，快照读取使用真实 SQLite。每个区间 5 次，起点为导航或点击，终点为目标金额、四卡、走势截止与平台状态全部匹配。开放期间来源距离读取时点 15 分钟，发布时间距读取 8 分钟。当前样本中今天 0.058–0.149 秒、近七日 0.030–0.108 秒、本月 0.032–0.149 秒。187 真实网络首读及完整冷生成以发布后的自然记录为准。

## 构建、发布与回滚

1. 由授权发布会话从合并的 main 提交构建。先核对 187、HEAD、上次发布回执，再分别取 `/var/www/dashboard/fs-home/index.html` 和 `prepare_home_motion.py` 指定的已加载壳文件到私有 capture 目录，命名为 `active-home.html`、`active-shell.js`。后台与首页两个独立 stage 放到新目录，保留各自清单 SHA、阶段 ID 及回执。
2. 仓库根目录运行下列构建及本地浏览器验收。三处占位目录分别指向本次实际目录。

   ```sh
   python releases/fs-dashboard/fc-detail-analytics-20261012/home-deploy/home_release.py prepare "$BACKEND_STAGE"
   python ui-system/prepare_home_motion.py --capture "$CAPTURE" --output "$UI_STAGE"
   python ui-system/tests/home_source_recovery.py "$UI_STAGE/candidate/index.html"
   ```

3. 按既有 187 stage 上传方式放置两个目录，只读运行 `/opt/python39/bin/python3 -B "$BACKEND_STAGE/home_release.py" inspect`、`/opt/python39/bin/python3 -B "$UI_STAGE/release_ui.py" inspect`。任一 CAS 漂移应重新核对对应源文件。两次检查都须通过，保留 shell 和经营看板的保护摘要。
4. 错开改价和在途 range 任务，执行 `home_release.py apply --approved-manifest-sha "$BACKEND_SHA" --release-id "$BACKEND_ID"`。使用同一 Python 3.9；ID 格式为 `nav-YYYYMMDDTHHMMSSZ`。此文件发布器只换文件。待共享 range 空闲后重启 `fs-business-range.service`，以 `127.0.0.1:8931/health` 的 `ok=true` 和服务状态读回。执行 `systemctl daemon-reload`，依次 `systemctl enable fs-home-precompute.timer`、`systemctl start fs-home-precompute.timer`，核 `systemctl list-timers --all` 的下次 :26。187 使用 systemd 219，分开 enable 与 start。保留首次自然轮全过程。
5. 使用已批准的 UI manifest SHA 和独立 ID，执行 `release_ui.py apply "$UI_SHA" "$UI_ID"`。核验正式首页内容摘要、已登录页面和匿名拒绝。首次自然发布前可验证“尚未生成”。每段首次有效版本就绪后通过地址栏及正常期间控件读回，验证下列观测。
6. 回滚顺序为首页、timer、后台。以各自原 journal 的 backup 和原 manifest SHA 调用 `release_ui.py rollback "$UI_BACKUP" "$UI_SHA"`。停止并禁用本次的 `fs-home-precompute.timer`，等待本功能正在运行的 oneshot 结束，执行 `home_release.py rollback --backup "$BACKEND_BACKUP" --approved-manifest-sha "$BACKEND_SHA"`。重新 `systemctl daemon-reload`，在共享 range 空闲时重启该服务，核对原 SHA、正式首页、health、已存在的调度及 Order 状态。保留数据目录和发布 journal 以便复核。发布或回滚回执不明时沿原 ID 读 journal 和落盘 SHA。

## 自然上线验收记录

- 第一次自然 :26 的启动、跳过原因、重新进入时刻、每个期间和部分的首次 `published` 时刻；记录跨多轮的首份墙钟等待和实际作业耗时。保留至少一个有首尾页的分段日志样例。
- 首页按今天、近七完整日、本月分别记录至少 5 次，从地址栏导航或点击开始，到四卡、目标、走势和平台就绪结束。另记首页首次走势可读秒数；列出各次耗时、样本数、生成时间、来源截止、距截止的分钟数和发布年龄及目标 1–3 秒是否达到。无版本、错峰让出及过期要记录页面实际所见。并发读取或重试前后比对上游作业数。
- 核对同 profile、北京起止、源截止、币种和同源版本的管理台 `project_summary` 美分、`fsMainSite` 四卡、FC 全站及平台的每个原生时间点。记录分母、缺失点和逐项差异，不用两个不同截止的独立查询证明相等。
- 观察此功能上线后连续两个自然改价周期，关联每轮原 operation ID、调度/采集起止、已成功的写回执和对应价格或单位价实际读回。每一阶段区分无更改决策、写入、未知和读回；无可证写价时继续等待合格自然样本。与可比的部署前自然轮并排记录耗时、成功写价笔数/应写数、失败或跳过原因、资源重叠。无应写时成功率列为不适用，按实测对照判断有无退化。改价占用期间核查看到退让，无人为触发改价。上线首轮、187 浏览器时延与改价结果由授权发布会话填入验收记录。
