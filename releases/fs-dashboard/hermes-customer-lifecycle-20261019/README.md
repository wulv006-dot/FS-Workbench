# 客户追踪池生命周期与手动全局报告

候选：2026-10-19。以用户最新要求为准，取代先前单人自动报告规划。

- Admin站点266匹配客户的全部游戏已付款订单，历史完整且付款时间有效时取最早付款。北京时间首次付款自然日为第1天；7/14/30为阶段标记。
- 历史不完整/未知付款时间不猜首付日，不用加入追踪日期替代。
- 不再加入即出报告，也不再自动生成单人7/14/30报告。未提交scheduled旧节点取消；历史完成/失败/未知结果保留。部署前须确保无活动/未知派发。
- 每日北京时间00:00–07:00更新活跃追踪客户，按自然日而非24小时轮转；失败保留旧快照和更新时间。非自动、用户主动读取可按现有规则刷新。
- 可手动停止追踪，保留历史，退出每日更新和后续全局分析池，不改变订单。
- “生成追踪报告”明确点击才调用现有Hermes持续对话服务。冻结全部活跃池的业务证据，单份HTML报告；原账号权限、模型及消费限制保留。
- 2026-11-09用户更正：在原FS管理员、private和对象权限内，模型可读取客户邮箱、UID、原订单号与业务明细，用于客户和订单查询；撤销先前强制匿名输出限制，匿名聚合仍可按需使用。凭据不返回，首次付款范围、分段时间、未知金额、退款/问题和陈旧数据均标注。此为本轮本地修改，生产生效须另有发布与读回。
- 同request_id幂等；已有生成任务时不再派另一份。未知派发先查原回执，不盲重跑。
- 如果完整池输入超过原对话大小边界，显式失败，不静默截掉客户。后续扩容应做分批证据工具，不假装已支持无限客户。

验证：python -m unittest discover -s tests -v；node --check frontend/page.js。
合成测试不能代替真实模型质量验收。本任务不主动点击生产生成按钮；真实生成由用户按需触发。

当前维护源在本目录source/与frontend/，不覆盖历史20261018候选包。精确活动映射、部署读回和回滚见后续验收记录。沿用既有冻结后端publisher及锁/CAS/隔离import/空闲检查/备份。

## 2026-11-10 Buyer ID 候选优化

用户已确认候选金额以 ES 原表订单美元金额为准；原严格门槛、商品、折扣和新老客配置不变。扫描先从完整 ES 归档筛候选，再按订单号小批量通过 Admin 精确核网站、游戏、付款和邮箱。同 Buyer ID 且邮箱一致的合格订单在日名单合并；Buyer ID 缺失保留原订单路径，邮箱冲突不自动追踪。页面按已核 Buyer ID 与邮箱在所选日期范围内再去重。首次付款历史、追踪池、人工报告与旧账本不改。

本轮源码、真实接口小范围计数验证、磁盘观察及上线状态见[改造记录](../../../docs/planning/customer-buyer-tracking-20261110/IMPLEMENTATION.md)；正式业务口径见[知识条目](../../../knowledge/customer-tracking/BUYER-ID-CANDIDATES.md)。

## 明确 ES 拒权后的原请求恢复

仅适用于原 `scan_jobs` 已失败且 `reason=es_export_permission_denied` 的同一天、当前配置版本。此项停止当日自动15分钟重排，旧 `retry_after=60` 也按不自动重试展示；其他失败、历史观察及以后日期保持原行为。目前尚无补权后的成功证据，以下是受控恢复操作合同，尚非真实补权成功验收。

1. **只读预览**：以 SQLite `mode=ro` 读取原 `scan_jobs` 全行、对应 `requests` 和当前 `config.version`，确认原 `day/config_version/request_id`，并用 `scan_job_sha256(dict(row))` 计算原任务 SHA。只保留状态、编号、版本和 SHA；不输出客户资料。原请求必须为该日的 `scan`，原任务必须明确拒权失败。当前配置已变、UNKNOWN 或仍在途均延期，不能换编号或清状态。
2. **先恢复原 ES 回执**：技术补权后，由操作者沿 ES 模块 `recheck_permission` 对同 query、同 durable root、原拒绝回执 SHA 受控验证一次；这一步可能生成导出，必须有相应授权，不用普通查询代替。成功后记录新 canonical index 的原始文件 SHA。使用 `recovered_es_receipt(day, new_es_receipt_sha, original_es_root)` 只读复核同日 ALL query、完整文件集合、原拒绝历史、无 current/legacy attempt、无 `last_attempt`。旧拒绝缺 stage 可以保留原样，不能补造历史事实；旧 good 带拒权 latch、pending/UNKNOWN 或不完整结果均不算恢复。
3. **进入原服务维护窗口**：沿既有 admission/quiescence 流程阻止新进入，确认没有活动或 UNKNOWN 的模型、报告、扫描及读取；不强停正在工作的 reader。仅停止承载 `CUSTOMER_TRACKING` 的 `fs-business-range.service` 并确认 `MainPID=0`；不停止 FC 协调器或 `fs-hermes-fc.service`。如无法证明空闲则延期，不借重启消除在途结果。保存停前服务状态及上述两份 SHA/原请求证据。
4. **Range 保持停止，沿原编号恢复**：使用现役 Range 的 Python 及相同安装模块路径，在一次性运维 Python 会话中导入 `/opt/fs-hermes-fc` 的 `tracking_controller`、`customer_tracking` 与原 `fc_daily.admin`，不导入/启动 `range_api`。创建下列无自动循环的 controller；不得以 `lambda: True` 替代原管理员校验。

   ```python
   from tracking_controller import TrackingController
   from fc_daily import admin
   controller = TrackingController('/var/lib/fs-hermes-fc/fs/customer-tracking', admin, auto_start=False)
   result = controller.resume_permission_scan(
       operator_user, original_day, original_config_version, original_request_id,
       expected_job_sha256=original_job_sha,
       es_receipt_sha256=new_successful_es_raw_sha,
       es_root=original_es_root)
   ```

   此时旧 daemon 已停止，旧 Future 不再存在；这是原持久任务的独占维护恢复，不是用新对象替换仍运行的 daemon。若调用进程本来就是持有原 controller 的进程，则该方法只移除原实例已完成、已观察、明确拒权的 Future；活动、UNKNOWN 或未观察 Future 一律拒绝。方法先校验原请求/CAS及 ES 证明，事务保留 `requests.result.permission_recovery.prior_failure` 后才接续原 `client.read → Store.finish_scan`，不新建 request ID，不运行 `_daily_loop`。
5. **有界观察和读回**：只观察上述同一任务/Future，每次 `_poll_scan(original_day)` 后读取原行；整次恢复沿原扫描850秒总预算，不加超时、不无限循环、不新建请求。到期仍 pending 时停止继续观察并报告未完成；不重放，不强杀仍在途的 reader，也不在其退出前启动 Range。待原 Future 终止并消费一次结果后，确认原编号/版本、最终状态及 `permission_recovery` 中原失败、操作者、两份 SHA 均保留。只有原完整扫描结果才可为 available；失败如实保留。关闭该临时 reader 的线程池并退出会话，确认没有遗留 reader 后，按停前状态启动原 `fs-business-range.service`，读回健康状态及同一请求。失败不清 UNKNOWN/原 ES attempt，不回滚成可重复导出状态。

该方法没有公开 HTTP 路由；重复 POST 原 `scan` 只读取幂等回执，不是恢复操作。无需新服务、定时器或队列。上线验证和真实补权恢复分别记录，不能把本地合成测试称作已恢复外部权限。

## 阶段维护发布

从 187 捕获现役目标和 SHA，使用 deploy/maintenance_release.py 生成申请发布和回退的增量。将原导航发布器绑定到本批目标后，在它的 CAS 写入之前调用 maintenance_release.bind_static_permissions(publisher)。静态目标逐文件安装时会确保新目录为 0755、文件为 0644，并用 nginx 用户验证可读，再切换路由。发布暂存和备份继续沿用原权限。完成原发布器的写后校验与 Nginx reload 后，检查该发布窗口的错误日志和真实入口。

### 人工触达和手动发券

- 在 187 用发布器的共享锁和 CAS 步骤将真实文案安装至 `/var/lib/fs-hermes-fc/maintenance-outreach-templates.json`，目录仅服务账号可访问，文件权限 0600 且服务账号可读。[示例配置](outreach-templates.example.json)用于离线测试。私有文件缺失时名单可读，文案显示「暂无文案」。
- 已运行二期的站点，按本目录 `deploy/maintenance_release.py` 的 `TARGETS` 核对现役应用和静态路径，从合并 SHA 与 187 捕获的当前 SHA 生成仅含本次改动的增量。原 `prepare()` 用于首次切换二期路由。现站增量沿原发布器的审批、锁、CAS、备份及服务维护窗口执行，保留现役路由、导航、IAM、连接器及定时任务。
- 增量包含 `/opt/fs-hermes-fc/maintenance_outreach.py` 和 `/opt/fs-hermes-fc/maintenance_contact_countries.json`。首次安装在基线记录两个目标不存在。验收检查运行时 IANA 时区及 Admin 8912、8911 备用路径的只读授权。国家拨号资料来自 [libphonenumber](https://github.com/google/libphonenumber/blob/master/resources/PhoneNumberMetadata.xml)，时区来自 [IANA tzdb](https://www.iana.org/time-zones)。
- 今日原券跟进用 `maintenance_whatsapp_daily` 按北京日期和客户锁定当日名额，复查订单和拒收后再导出。联系渠道和维护客户 ID 写入 `vip_events.payload`，手动请求关联写入 `maintenance_changes`，模板与操作者存在 `maintenance_entries.rule_body`，事件使用 `maintenance_events`。原发券及对账状态继续由同一账本记录。
- 验收使用已授权测试账号核对四档和沉默阶段名单、时区、号码状态、复制与 CSV、联系计数和 14 天去重；核对非管理员拒绝。手动发券经业务批准后用小样本验证原批次、券到账或待登记、账本与效果归因。保留原券回执和自然运行记录。
- 功能回退时先停止进入新的手动请求，沿发布器 CAS 恢复上一版页面及应用源码。保留 SQLite、额度占用、已提交批次和原对账工作；有原任务的条目继续对账，无任务的条目使用待人工核对。已提交的手动券无法靠回退收回。全模块退役使用二期合同的专用回退方案。

### 客户维护专区增量

- `deploy/customer_zone_delta.py` 从合并提交和上一版 Git 源构建页面及应用的最小增量。捕获目录含 `sha256.json` 和现役静态 `index.html`，其中索引保留现行导航缓存版本。用现有导航发布器执行 `inspect`、按清单 SHA 执行 `apply`，回滚使用原清单 SHA 和本次备份。应用进程为 `fs-business-range.service`。
- 历史周名单保留两个原 scope、周切换、已有回执和 CSV。新跟进在人工触达或客户详情登记。手机号仅进入私有列表和 CSV，WhatsApp 直达由浏览器构造。
- 联系效果由现有统计循环刷新，按北京时间周一分组，后台保留配置、样本、订单修订和覆盖信息。回购、用券和未联系同档参考按对应数据覆盖计算。人工核对、原发券账本和 `phase_effect` 规则效果继续可用。

### 券到账邮件

- 初始关闭。模拟及示例预览均生成 HTML 和纯文本。版式使用 12 组提供的模板。待注册版使用明确的注册提示。
- 发送沿现役 Mamba 通道，发信请求编号取原 `FCSM_` 批次，复用回调账本。Mamba 批量接口按单个 `content` 字段接收 HTML，双格式 MIME 需要通道支持。回调当前只区分一般退信，待分类退信与退订、投诉一起抑制。
- 熔断使用近 7 天已受理的自动邮件及相应的去重回执。退信至少 3 封且退信率达到 5%（12/09 吴律从 2% 调高），或投诉至少 1 封且投诉率达到 0.1%，即熔断。样本较小时，比率条件自然满足，等于累计退信 3 封或投诉 1 封即熔断；受理数从 49 涨到 50 时不会出现门槛骤降。自动邮件按私有配置的精确域名停发，近 7 天熔断的受理分母和回执分子排除同一组域名。完整报表保留原发送与退信。恢复启用后，在上海自然日配置的总上限内补发停发期间派出、剩余有效期至少 48 小时且未处理的券到账邮件。补发前按原发券批次检查 Admin 核销记录。核销来源不可用时暂停本轮补发。

### 停发域和 1:1 文案

- 停发域文件为 `/var/lib/fs-hermes-fc/maintenance-paused-domains.json`，属主 `root:root`、模式 `0600`。格式示例为 `{"paused_domains":["example.invalid"]}`。文件内的列表取代默认列表，`[]` 恢复所有域的自动发送资格。缺文件、不可读、JSON 或域名列表无效时，整份回退为 `icloud.com`、`me.com`、`mac.com`。域名忽略大小写和两端空白，只匹配本域。每次模拟、统计及自动发送前重新读取。逐邮箱退订、退信和原频控继续生效。
- 首次发布使用 `deploy/customer_zone_delta.py` 的 `customer-zone-mail-domains-20261209` scope，仅将 `source/maintenance_email.py`、`source/maintenance_outreach.py` 映射到 `/opt/fs-hermes-fc/` 同名文件。捕获当前 SHA，按已合并提交 prepare、inspect、apply，发布器做 CAS 备份并重启一次 `fs-business-range.service` 载入 Python。若窗口要求服务全程不重启，先安排私有文案过渡版，程序切换留待获准窗口。以后同目录写完整临时 JSON、核对属主和模式后原子替换即可热改。
- 人工文案先从已核对活动 SHA 的私有原件准备候选。先装保持 v1 声明、已清理标题和正文的过渡版，旧进程可立即读取。再发布两个 Python 文件，最后装 v2（删除旧占位符声明）。12 月 5 日的私有安装脚本只接受目标不存在。已有文案升级复用原导航发布器的 locks、no_target_link 和 atomic，在共享锁内校验改前 SHA、备份旧字节、按 0600 原子替换，再读回 SHA 和 root:root 权限。按 2 档 × 3 阶段 × 2 渠道 × 2 券状态用同版本 `load_templates`、`render` 核对 24 个键及出文，再从 `phase_outreach_template_preview` 读回两渠道。回退先恢复兼容 v1 过渡版，再用本次源码清单 SHA 和备份回滚 Python。停发域文件单独按改前 SHA/存在状态回退。
- 热读验收记录服务 `MainPID`、启动时间和原配置 SHA，先用 `phase_email_simulate` 取基线。按批准的域名调整原子替换配置，再用同一入口核对相应候选的抑制变化。用 `MambaOutbox.state` 读回同一时段的 `recent` 与 `circuit_recent`，确认停发域的分子和分母一起变动，复核 PID 与启动时间。没有匹配样本时记录缺口，可用同版本长驻离线进程和临时账本验证热读。
- 获准测试发信后，两个既有白名单邮箱各绑定并预记一个唯一的 `FCSM_` 加 32 位大写十六进制编号；用 `selected_message(..., 'issued', ...)` 渲染同一券到账示例，调用既有 `MambaOutbox.send(..., mode=TEST_MODE)` 各一次。按原 `sends.id` 查询状态、`provider_id`，按批次与收件人匹配 `events`；遇超时或 unknown 继续查原请求。分别核对 Mamba 受理、送达回执及收件箱折扣和到期时间。

## 整体效果和原券跟进

用 `customer-zone-overall-20261212` 增量发布。效果追踪首卡按人从首次维护累计，渠道独立统计。人工触达默认展示通知受理满 72 小时仍未下单的原券名单。每次提取重查订单、拒收及号码。拒收登记进入现有 FS 邮件和 Mamba 活动抑制账本，不能撤回已下载的 CSV 或已提交给供应商的任务。

## 阶段 5 mid 自动维护发布

范围与效果口径见 [客户维护合同](../../../docs/planning/users-cohort-maintenance-20261124/PHASE2-MAINTENANCE.md#阶段-5-mid-全自动维护)。

1. 合并后使用 `deploy/customer_zone_delta.py` 的 `customer-zone-retention-mid-20261207` scope。按 `MID_TARGETS` 逐文件捕获活动 SHA 和旧内容并生成 CAS 包。发布会重启 `fs-business-range.service`。旧版本文件应以实际活动源核对，包含已发布的 RPG 和待注册提醒修复。
2. 读回 mid 开关为关闭、自动邮件原上限与原开关。增量建表包括客户维护账本 `maintenance_mid_policy`、`maintenance_mid_enrollments`、`maintenance_mid_simulation`，邮件账本 `maintenance_mid_sends` 首次预留 mid 邮件时创建。保留既有规则、发券、回执、频控、活动和对账账本。
3. 在「设置 → 维护规则」分别配置 `mid-lost` 和 `mid-long-lost`，保存两张 Admin 券 ID、启用状态及规则额度。规则启用时核对 1567（6% off、7 天）和 1569（7% off、14 天）均无减免上限。仅移除上限时，同事务更新原版本未派发且仍待审核的快照。保留已派发券及原始回执。需要正式派发时核对已有派发 worker 开关和券到账通知开关。
4. 在「自动邮件」按拟上线日上限连续记录 7 个上海自然日。模拟默认使用 120 封，页面同时显示现行上限和模拟上限。预计入组按客户跨日去重，同日重跑更新当日记录。按现有 `test_coupon_email` 方式验收四种预览，测试收件人为 wulv006@gmail.com 和 wulyu006@gmail.com。经业务确认后由管理员把现行总日上限改到 120，再启用 mid。退信率低于 1%、投诉率低于 0.05% 的前一周结果用于人工决定是否升到 220、300。每次保存操作原因。
5. 读回派发和邮件原批次、实际领取及回执，核对高档优先和 mid 余量、两组入组与成本覆盖。效果页毛利只使用同单实际采购成本及 Admin 实收，退款沿用有效订单排除。Order 发货缓存或同单人民币收入缺失时单列缺成本笔数，暂停解读全组毛利差。
6. 暂停时在自动邮件设置关闭 mid，原入组、券、邮件、UNKNOWN 和对账状态继续保留。回退发布前在现行页面恢复发布前总日上限，再沿该 scope 的 CAS 备份回滚文件和重启服务。回退后确认高档和两类既有提醒按原配置运行，保留新增表、原批次和发送回执用于后续核对。
7. 只改客户邮件文案（券到账模板与 `coupon-copy.json`）时使用 `customer-zone-email-copy-20261207` scope。它只覆盖 12 个 granted 模板和 `coupon-copy.json`，没有新文件。发布会重启 `fs-business-range.service`，让服务重新加载文案。
- 发信和模拟同时检查 FS 回调账本和本地外部拉黑名单。若批次未登记且收件人近 15 分钟有在途 Mamba 发信请求，回调返回 503，等原发送回执落账后归入 FS 批次。Mamba 群发回调和联系人扫描发现的退订归入「Mamba 退订」。专区按来源或原因展示去重计数，并展示近 7 天回执和按北京时间归类的回调请求数。
- 两张品牌图片当前省略。取得公开 HTTPS 图片地址后可补新版 Logo 和 Max 素材。
- 触发自然日额度、邮箱频率上限或当地静默时段时延后券到账通知。再次满足发送条件时，按原批次重查有效期、登记和核销状态，按当前登记状态渲染模板。

### 每周自动邮件内容与 A/B 预览

mid 的 churn、long_churn 各有 issued 和 pending_register 两种首封，另外两种提醒为 `reminder-register`、`reminder-expiry`。这六个键均指向 FC 27 Coins 商品页，保留原 UTM，`utm_campaign` 结尾为 `_a` 或 `_b`。登记和登录在结账时完成，选券后才享受折扣。

同一 `customer_id` 取 SHA-256 首字节的奇偶固定分组（偶数 a，奇数 b）。缺少 ID 时改取去除首尾空格并 casefold 的邮箱。无客户身份的后台样张展示 A。发送结果可按消息的 `variant`、`template` 后缀或已有发送账本 `sends.fingerprint` 的 `a-` / `b-` 前缀识别版本，链接按 UTM 对应点击和下单。high/ultra 的普通首封沿用原文案和按钮。

每周一复制 [示例 JSON](maintenance-weekly-content.example.json)，填写当周 `week_of`（UTC 起始日期）和带时区的 `expires_at`（到点失效）。在本目录运行以下命令，Windows PowerShell 中的 `PYTHONPATH` 包含邮件和客户分层两个源码目录。

```powershell
$env:PYTHONPATH = "source;../customer-segments-20261124/source"
python -m maintenance_weekly_content validate maintenance-weekly-content.example.json
python -m maintenance_weekly_content preview maintenance-weekly-content.example.json --out weekly-previews
```

Linux 源码工作区使用 `PYTHONPATH=source:../customer-segments-20261124/source`，安装环境可从 `/opt/fs-hermes-fc` 运行相同模块。预览命令对一份校验后的内容快照输出十二个 `<键>-<a或b>.html` 文件，使用模拟券值和到期时间。

- `variants.a`、`variants.b` 按实际键逐字段覆盖，例如 `mid-long_churn-pending_register`。可覆盖 `subject`、`preheader`、`intro`、`cta`，仅支持 `{coupon_percent}` 和 `{expiry_utc}`。省略的字段取该版本的静态文案。
- `images.hero` 可放一张头图，`images.cards` 可放一至三张球员卡，两者可分别省略。每张使用与示例头图相同的 `url`、`alt`、整数 `width` 和 `height`，可加 `caption`。图片须来自 `mmoexp.com`、`www.mmoexp.com` 或 `assets.mmoexp.com` 的 HTTPS 地址。校验检查配置和地址格式，预览时核对远程图实际可见。
- 核对预览后，在现有数据目录内用临时文件原子替换 `/var/lib/fs-hermes-fc/maintenance-weekly-content.json`。每次渲染重新读取。文件缺失、未到起始日、已过期或任一字段无效时，六个键整份回退静态 A/B 文案，省略周图片区块。纯文本始终使用文本版。
- 首次程序发布 scope 为 `customer-zone-email-weekly-20261211`，包含两个发信入口、周内容模块、静态文案和六个 granted HTML 布局。周 JSON 由运营单独维护。程序回退沿原 scope 的 CAS 备份执行。

### 自动邮件提醒

- 待注册提醒从派券满 48 小时起、券仍有效时可发。到期提醒以 Admin 原券批次的实际到期时间为准，剩余 36–48 小时时可发，两端均包含。每种提醒默认关闭，以原券批次和提醒类型去重。模拟在后台计算候选与排除原因，按邮箱统计候选人数。发信前查询原批次与 Admin 核销，并按邮箱检查 MMOEXP 派券后的新单，含未支付单。实时证据缺失时暂缓。
- 当地 00:00–07:00 暂缓所有自动邮件。国家取原最近订单国家代码，美国、加拿大、澳大利亚、巴西、墨西哥和俄罗斯的主要时区须全部度过静默时段，国家未知时使用 UTC。自动邮件共用上海自然日发送额度。单邮箱 72 小时最多一封，30 天最多四封，含券到账、两类提醒和活动群发。结果待核或仍在提交的自动邮件占用频率额度。
- 发送回执按类型查看近 7 天；效果追踪沿用自动邮件观察窗，按邮件类型展示送达、打开、点击、转注册和原券批次用券付款。总漏斗和各类型各自按原券批次去重，同一张券可以进入多种邮件的观察窗。
- 发布沿用 `customer_zone_delta.py` 的 `customer-zone-retention-reminders-20261207` 范围。回退前关闭两类提醒，再按本批原清单及备份回退应用和页面，保留邮件回执、抑制记录和发券账本。

### Mamba 每周同步

- 以最近一个完整北京时间周结束日为观察日。用已核 Admin 邮箱匹配 Mamba 联系人，比较价值档、阶段、平台和国家标签。既有联系人仅在受管标签有变化时更新，缺少联系人记录时只新增已验证的上周 FC27 首购买家。价值档继续使用 `FC27-ultra`、`FC27-high` 和 `FC27-other`。
- 正式同步按周限 3,000 个提交。超出上限计入延后并触发既有去重告警。下周重查延后联系人的当前标签，先处理仍需更新的既有联系人和延后的新买家，再处理当周新买家。无 originId 和收到 412 的联系人进入管理员 CSV，内容仅含邮箱与目标标签。每次下载都复查最新回调及外部拉黑账本，账本不可用时拒绝下载。Events API 请求使用 `ignore_flow="Y"`，省略所有订阅字段并保留其它标签。
- 联系人分页固定截止时间，总量漂移小于 0.5% 时允许继续。正式模式与 dry-run 都在 FS 本地追加确认的退订记录。查询和提交共用现有的节流，写入结果未知时按原请求核对。
- 每周同步待导入 CSV 用于替换受管标签。管理员按邮箱进入 Mamba 联系人资料，移除 CSV 目标标签中没有的旧价值档、阶段、平台和国家标签，保留活动等其他标签，再覆盖导入并叠加目标标签，关闭「设置为订阅」。叠加后核对原受管标签已清理。[Mamba 联系人标签操作](https://support.mambasms.com/manual/detail/使用联系人标签)
- 「导入 Mamba 黑名单」接受含邮箱表头的 UTF-8 和 GB18030 CSV。

### 活动群发

- 管理员在一级标签「活动群发」按 FC27 累计实付、阶段、距离末购天数和最近一笔有效订单的平台及国家预览。平台和国家来自共享 ES 订单投影，缺字段的订单不进入相应筛选。默认选近 90 天在 FS 有打开或点击回执，或有 FC27 有效付款的人。新名单排除 FS 拉黑名单和近 7 天已受理自动邮件的地址，自动邮件含券到账和两类提醒；准备活动时重新核对名单。
- 预览、Events 导入和两种导出格式共用滚动频率上限。首次导出或 Events 原请求进入提交中时，按邮箱和活动记录触达时间。结果待核、重试、重下名单和回填实发保留该时间，明确拒绝时释放。历史实发缺少逐人时间时按实发时间和最终名单保守计入。运营确认在 Mamba 取消发送后，可在 FS 作废未发活动并释放额度。
- 活动账分别保存候选、已导入或导出和实发人数。Events API 提交前保存原请求，遇到中断或超时可核对同一联系人标签或重试原请求。待核时仍可下载已确认的名单，并用实际结果回填。下载时复查拉黑与近七天自动邮件记录，显示本次排除人数。
- 手工导入 Mamba 时下载 `<活动标签>-mamba.xlsx`。工作簿只有 `Sheet1`，按官方说明和表头输出，数据只填邮箱。Mamba 的「绑定标签」选择「活动」下的该活动标签，开启「覆盖导入」并选择「叠加标签」，关闭「设置为订阅」和「导入后同步生成用户分组」。Mamba 中原本没有的联系人会以「未订阅」创建，收不到群发。CSV 导出仍可从活动账下载。
- 发送时在 Mamba 后台同时选择活动标签和「近 90 天打开/点击」分组。FS 的打开、点击或有效付款近似口径用于预览候选。管理员回填实发时间和人数，可附活动 ID、活动券 ID 或批次、送达、打开、点击、退订和退信。未填的回执显示「未取得」。
- 实发回填后，待核请求仍可按原请求和 Mamba 联系人只读对账。确认标签已落地的联系人补进最终名单。下载按最新拉黑名单及自动邮件记录过滤，保留已有导入和导出历史。
- 七天复盘统计最终名单中未被拉黑的 FC27 有效订单与实付，单列待核人数与账本首次拉黑时间在实发后的名单人数。填写活动券 ID 或批次时，按核销记录与有效订单号匹配。未指定活动券时，展示名单内使用任意券的订单，该指标不可归因到本活动。订单投影没有 `utm_campaign`。
- [Mamba Open API 目录](https://mambasms.readme.io/reference/介绍)和[联系人导出文档](https://mambasms.readme.io/reference/联系人数据导出-api-文档)未列出黑名单或互动查询。Mamba 黑名单 CSV 走「Mamba 每周同步」模块的导入入口，来源记为 `mamba_blacklist`。CSV 需有 Email 或邮箱表头，有状态列时只收黑名单状态。FS 追加去重。
- 增量发布范围为 `customer-zone-retention-campaigns-20261207`。本批 `prepare --previous` 使用线上对应的 `4216b92a120cf3e33374c418411f61e9784501ac`，包含 #1480 的 Mamba 拒绝诊断、#1481 的入口版本和 #1482 的券邮件请求修复。准备时以现役文件哈希和 `index.html` 捕获校验该基线。回滚使用现有发布器，保留本地同步和活动账本。
- 预览超时修复使用 `customer-zone-campaign-preview-hotfix-20261207`，以线上阶段 3 的 `702feb5307fae368532b6709eaa7315314b428a3` 为 `prepare --previous`。范围为客户订单覆盖读取的 `maintenance_sources.py` 和 Range HTTP 响应的 `range_api.py`。预览继续读取 FS 订单及邮件账本。活动导入和每周 dry-run 由现有后台任务查询 Mamba。
- 活动预览、准备导入和复盘由 HTTP 排队，前端每 2 秒查回执。同一管理员的相同预览在计算完成后 60 秒内可复用。准备导入重算名单，发现变化时清理该预览。推荐、人工触达名单与导出、客户搜索和专区汇总也在后台取数。
- 异步修复发布范围为 `customer-zone-campaign-async-20261207`，以线上 `ef1041b78eb75c7b489aef06f16db789f0f6acfa` 为 `prepare --previous`。应用日志在慢路径记录缓存锁、投影读取、回执与筛选耗时。

### 维护健康状态与告警

- 总览展示自动邮件、Mamba 周同步和钉钉配置状态。同步异常或结果待核可进入原记录查看。
- 告警默认关闭。启用时，运维在 187 的 `/etc/fs-hermes-fc/customer-maintenance-dingtalk.json` 设置 `enabled` 为 `true`，将 `group` 写为「游戏运营组」，填入「FC经营决策中心」企业内部应用的 `app_key`、`app_secret`、`robot_code` 和群的 `open_conversation_id`。文件归 root 所有且权限为 0600。应用 token 在进程内缓存，提前 5 分钟刷新。中文告警使用固定文案。每个事件类型 6 小时内最多尝试一次，总览显示最近一次投递失败。
- 阶段 1 先用邮件通道 v3 发布器的 `email-channels-callback-20261206` 范围更新邮件回调，再用 `customer_zone_delta.py prepare --scope customer-zone-retention-20261206` 准备客户专区增量。两个发布使用各自的清单哈希和导航备份。专区回滚在恢复旧代码前关闭自动邮件并记录 `rollback_external_suppression`。恢复支持外部名单的专区代码后再按管理流程启用。两批都回滚时先恢复专区，再恢复回调，保留两边的 SQLite 账本。单独回滚回调文件时，自动邮件继续检查已落账的拉黑名单，Mamba 联系人扫描继续追加退订。
