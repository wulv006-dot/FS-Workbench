# 老客维护中枢与邮件营销升级方案（Gemini / Neon 第二方案）

> **任务定级**：S 级（跨模块架构、业务流程、交互与文案规格）｜**起草日期**：2026-12-06｜**起草角色**：Gemini（Neon）
> **事实基线**：以 [FACTS.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/docs/planning/customer-retention-upgrade-20261206/FACTS.md) 为共同基线，独立核对了老客维护专区源码、邮件通道源码、12 套现役邮件模板，并在 `ego-browser` 只读核实了吴律测试邮箱 12/05 实收测试邮件原始头及 Mamba 后台数据。未动任何代码、配置或线上开关。

---

## 一、一句话结论与现状诊断

### 一句话结论

**现在这套系统把“最难的防错底盘”打得很牢，但业务闭环断在最后三步，且邮件营销还停留在“只发一封通知 + 全库盲发”的初级阶段。** 升级的核心不是推倒重来，也不是在 FS 里重造群发工具，而是按顺序做四件事：**先拆掉隐性熔断雷并补齐退订黑名单 → 把自动邮件算进效果账 → 补上“未注册/快过期”两封高转化补刀信并管住 Mamba 群发洁净度 → 最后把腰部老客（$100–$499）和新客二单培育接上自动飞轮。**

### 附：本次只读核实的「待核」项结果

在正式诊断前，先把本次独立核实的结果摆在桌面上（未核实的标明“待核”，不瞎猜）：

| 核查项 | 核实结果 | 证据来源 |
|---|---|---|
| **API 邮件头有没有一键退订** | **已核实：有！** 同时带 `List-Unsubscribe`（含 `mailto:` 与 `https:` 退订地址）和 `List-Unsubscribe-Post: List-Unsubscribe=One-Click`（符合 Gmail/Yahoo 一键退订标准，收件箱顶栏直接显示“退订”按钮），且已纳入 DKIM 签名。 | 只读查看测试邮箱 12/05 收到的 FC 27 券测试信「显示原始邮件」 |
| **退信地址域名与 SPF/DKIM/DMARC** | **已核实：全部 PASS。** `Return-Path`（退信地址，收件方退回无法投递邮件的地址）域名为 `s.mambasms.com`；**SPF**（发件 IP 授权检查）PASS、**DKIM**（数字签名防篡改）PASS 且签名域 `d=mmoexp.com` 与发件人一致、**DMARC**（域名防伪总策略）PASS，且域名策略已收紧至最严的 `p=REJECT`。 | 同上（另查到点击追踪域名为品牌子域 `track.mmoexp.com`，加分；正文只有 `text/html`，没有纯文本段） |
| **自动邮件有没有计入「按联系追踪」的 `channel='email'`** | **已核实：没有！** 效果表只读取 `vip_events` 里人工点「记录已联系」写进去的记录，自动券邮件只写了通道库 `sends` 表，两边没接通。 | 核对 [maintenance_contact_effects.py:25-33](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_contact_effects.py#L25-L33) 与 [maintenance_email.py:144-185](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L144-L185) |
| **Mamba 后台能不能看联系人活跃度（多久没打开/没点击）** | **已核实：能！** 「用户 → 用户分组」支持按近 90 天打开或点击动态圈人，且 12/05 已建好分组 `近90天活跃用户（邮件打开或点击）`，人数 **54,100 人**，仅占 26.9 万总库的 **20.1%**。 | 只读查看 Mamba 主店后台「用户分组」「报告」「活动」 |
| **Mamba Open API 发信会不会自动跳过已退订/黑名单** | **待核**（Mamba 黑名单页只写明拦“活动邮件和自动化邮件”，未提 Open API；帮助中心无 Open API 文档）。 | Mamba 后台「黑名单」页（已有 **13,167 条**）及帮助中心 |
| **Mamba 对被 FS 拒收（503）的回调会重试几次、是否堆积** | **待核**（需向 Mamba 侧或 187 回调日志核实）。 | — |
| **`mmoexp.com` 是否已开通 Google Postmaster Tools** | **待核**（需域名/DNS 权限侧确认）。 | — |

---

### 现状诊断（上）：FS 作为老客维护中枢的 6 个真问题

老客维护专区的底盘其实写得非常克制、扎实——发券防重、30 天额度锁、原批次对账、CAS 防并发冲突、权限校验全都有。但从“业务中枢”的角度看，有 **6 个明显短板**：

1. **【高危暗雷】邮件熔断器在小样本下“1 封退信就永久停发”，且全专区零告警**
   - 什么叫熔断器？就是系统发现退信或投诉太高时自动拉闸停发、保护域名的保险丝。
   - **代码证据**：[maintenance_email.py:203](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L203) 把每天发信上限锁死在 `1–20` 封；而 [maintenance_email.py:221-224](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L221-L224) 的熔断条件是“近 24 小时已受理数 > 0，且退信率 ≥ 2% 或投诉率 ≥ 0.1%”。算一下账：**只要日发送量在 50 封以内（现在最高才 20 封），哪怕只有 1 封客户邮箱满了或写错导致退信，退信率直接飙到 ≥5%，系统当场拉闸把自动邮件永久关停**！
   - 更麻烦的是两件事：第一，专区现在没有任何钉钉/Webhook 告警，总览页也不显示邮件状态（[phase.js:1532-1546](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/frontend/phase.js#L1532-L1546)），停了都没人发现；第二，管理员后来手动重新打开开关时，[maintenance_email.py:213](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L213) 会把 `enabled_at` 重置成新时间，**熔断停机期间发出去的券会被 `candidates(now, since)` 永远跳过，不会补发通知**。

2. **【合规盲区】回调账本把 Mamba 群发的退订和投诉全拒收了，FS 抑制名单“半瞎”**
   - 什么叫回调账本和抑制名单？Mamba 把每封信“送达/打开/退信/退订/投诉”实时推回 FS 记账叫回调账本；把退订、投诉、退信地址拉黑不再发叫抑制名单。
   - **代码与实测证据**：[email_channels.py:268-269](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L268-L269) 只要发现收到的批次号不在 FS 自己的 `sends` 表里，直接抛错返回 HTTP 503 拒收。实测 Mamba 后台近 7 天就新增 **78 个邮件退订**、黑名单库躺着 **13,167 条**记录，FS 对这些一无所知。更可惜的是，[maintenance_mamba_sync.py:106](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_mamba_sync.py#L106) 每周扫全库 26.9 万联系人时明明读到了每个人的 `emailSubscribed` 字段，却顺手扔掉了。

3. **【数据断链】自动邮件不进效果表、前端回执表漏了“点击”，老板算不清账**
   - **代码证据**：如前核实，[maintenance_contact_effects.py:25-33](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_contact_effects.py#L25-L33) 只认人工登记；[phase.js:1678-1679](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/frontend/phase.js#L1678-L1679) 连“自动邮件 → Mamba 发送回执”表都把 `click`（点击）漏展示了（虽然底层数据库明明记了 `click`）。另外，[maintenance_effects.py:40](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_effects.py#L40) 的规则效果只看 `state == 'issued'`，没把 `pending_register`（待注册）到注册领券这一步拆出漏斗。结果现在看不到“自动邮件打开率 → 点击率 → 待注册转化率 → 用券付款金额”，也无法和 WhatsApp 人工触达同台比 ROI。

4. **【客群与标签断层】只管 ≥$500 头部客，腰部 $100–$499 空白；Mamba 标签只进不升级**
   - **代码证据**：维护池在 [maintenance_email.py:247](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L247) 和 [maintenance_service.py:455](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_service.py#L455) 锁死 FC27 累计 ≥$500。人工每天限联系 20 人，盯死头部很合理；但全自动发券 + 自动邮件边际成本极低，把 $100–$499 这批已经多次买单的腰部基本盘全放空，太浪费中枢能力了。
   - 同时，[maintenance_mamba_sync.py:129-150](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_mamba_sync.py#L129-L150) 每周同步**只抓上周首次买 FC27 的新客**。如果一位客户第一周买 $80 进了 `FC27-other`，后面复购到 $600 升成高价值，他在 Mamba 里的标签**永远停在 `FC27-other`**；而且 Mamba 里也没有客户当前是“活跃/沉默/流失”的动态标签。

5. **【三线互盲】FS 自动邮件、WhatsApp 人工、Mamba 后台手发/群发互相看不见**
   - **实测证据**：Mamba 后台「活动」列表显示，12/02～12/05 还有同事在 Mamba 手动建了 6 批“FC27老客维护”（每批 1～4 人）；同时 FS 的「人工触达」页面（[phase.js:1151](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/frontend/phase.js#L1151)）不显示“系统有没有给这个人发过自动邮件、他打没打开”。本来最黄金的协同动作应该是：**系统先发自动券邮件，48 小时没打开的高价值客户自动标红，推给 WhatsApp 人工补刀**——现在两边各干各的。

6. **【同步机制偏重】为了 78 个每周新客，每次翻页扫完 26.9 万全库且容易中途报错**
   - **代码证据**：[maintenance_mamba_sync.py:78-119](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_mamba_sync.py#L78-L119) 每次按 5,000 人一页翻完 ~54 页，且第 94 行强制要求翻页过程中总人数一丁点不能变（`count != total` 就整次报错 `mamba_audience_coverage`）。哪怕中间有同事清了几个无效邮箱，这周同步就会直接失败。

---

### 现状诊断（下）：邮件营销本身的 5 个优化空间

1. **【单发一封，转化丢一半】缺“券快过期提醒”和“待注册未领券提醒”**
   - 7 天有效期的定向券，海外玩家往往收到信时不在电脑/主机旁，想起来时券已经过期了；尤其是没注册账号的游客（`pending_register`），只有一封到账通知，忘了去注册就白发一张券。这两封“临门一脚提醒”是全行业邮件营销里投入产出比最高、投诉率最低的自动邮件。

2. **【模板被代码削平 + 英文渲染 Bug + 落地绕远】**
   - **文案削平**：源码目录里虽然准备了 12 套分层模板（`high/ultra × silent/churn/long_churn × granted/none`），但 [maintenance_email.py:63-82](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L63-L82) 在发送前用正则把 `subject`（主题行）、`preheader`（收件箱预览摘要）、正文首段和说明全替换成了同一段通用英文，6 套发券模板发出去几乎长得一模一样。
   - **英文病句 Bug**：HTML 模板第 264 行写的是 `Valid for: <strong ...>{coupon_valid_days} days</strong>`，而 [maintenance_email.py:83-85](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L83-L85) 只替换了 `Valid for:</span>`，没匹配到 `<strong>`，导致真发时把天数换成具体截止时间后，页面直接拼出 **`Valid for: 2026-12-12 11:18 UTC`**（正确应为 `Expires: 2026-12-12 11:18 UTC`）。
   - **落地绕远**：`pending_register` 客户走 `/events/fc27-coupon-signup.html` 注册完，主站会跳到 `/Ucenter.html` 个人中心，而不是券页或 FC 27 金币页；`issued` 客户主按钮去 `/Ucenter/coupon.html`（未登录先撞登录墙，看完还得自己去金币页下单）。

3. **【群发透支域名信誉】8.7 万全库盲发点击率只有 0.18%～0.34%，80% 死粉拖累全局**
   - **Mamba 后台实测数据**：11/24、11/28、11/30 一周内连续 3 次向 ~8.6～8.7 万人全量群发：
     - 「感恩节黑五活动第二封」：发 85,942 → 打开 31.08% → **点击 195（0.23%）**
     - 「mmoexp版本更新通知」：发 86,792 → 打开 16.11% → **点击 152（0.18%）**
     - 「网络星期一扭蛋提醒」：发 87,122 → 打开 20.49% → **点击 295（0.34%）**
     - 近期垂类群发同样偏低：D4 新赛季 22,593 人点击 **0.26%**、Madden 27 1,867 人点击 **0.11%**、CFB27 召回 987 人点击 **0.20%**。
   - 提醒一个关键常识：**现在打开率有水分**（Apple Mail 的 **MPP 隐私保护**会自动预加载邮件图片，制造假“已打开”），**点击率才是真互动**。Mamba 库里近 90 天有打开/点击的只有 5.41 万人（20.1%），剩下 21.5 万人长期零互动。反复给 80% 沉睡地址轰炸，在 Gmail 算法里会拉低整个 `mmoexp.com` 域名的发件人信誉，最后连带把高价值的 VIP 券邮件和订单邮件一起拖进 Promotions（促销箱）甚至垃圾箱。
   - 并且 Mamba 里因为没接主站订单，活动销售额全是 **$0**，用户分组堆了 **76 个一次性静态标签**（如“截止到 11.18”“截止到 11.30”），用完即弃。

4. **【自动化场景与游戏节奏脱节】缺新客首单后培育，也没踩 FC27 周末消费节拍**
   - FC 玩家消费有极强的周期性：**周四晚～周五**是周末联赛（Weekend League）和新活动卡池（Promo）前的备战补货高峰。现在发信只机械按“距末单满 14/30/60 天”，既没避开客户当地时间深夜，也没踩准周末前窗口；新客买完第一单后的黄金 7 天留存期更是完全空白。

5. **【纯 HTML 无纯文本段】**
   - 实测 12/05 发出的邮件 `Content-Type` 为 `text/html; charset="UTF-8"`，缺少 **multipart/alternative**（同一封邮件同时附 HTML 和纯文本双版本，反垃圾过滤器更偏好这种规范格式）。代码里其实已经渲染了 `.txt`，但 Mamba Open API 批量接口只接单个 `content` 字段。这项优先级不高，排进和 Mamba 对接的顺手清单即可。

---

## 二、升级项清单

下面拆成 **FS 仓库内可独立完成的 10 项（U1–U10）**，以及 **不在 FS 仓库内的技术侧/平台侧清单（T1–T4）**。

### A. FS 仓库内升级项（U1–U10）

| 编号 | 升级项 | 解决什么问题 & 预期收益 | 大致改动范围（模块/文件） | 风险 | 是否需吴律另行授权 |
|---|---|---|---|---|---|
| **U1** | **熔断器止血修复 + 钉钉实时告警 + 总览健康灯** | 消除“1 封退信永久熄火且没人知道”的最大隐患；修复重开后漏发停机期间券通知的 Bug；发信/同步/发券异常 1 分钟内钉钉推送。 | `source/maintenance_email.py`（增设最小样本门槛如近 7 天或 ≥30 封才按比率熔断，小样本按硬门槛如 ≥3 封退信/≥1 封投诉；日上限放宽至 1–100 可配；停机期间有效券可补发）；新增 `source/maintenance_alerts.py`（复用 Reino 钉钉 Webhook 模式）；`frontend/phase.js` 总览加健康灯。 | 低。需注意告警做去重冷却（同故障 6 小时只报 1 次），避免刷屏。 | **不需新发信授权**；需吴律指定告警钉钉群 Webhook。 |
| **U2** | **全局退订/投诉抑制表（修 503 拒收 + 同步 Mamba 退订）** | 堵死合规漏洞，不再给已在 Mamba 退订/投诉过的人发 FS 自动邮件；消除 Mamba 群发回调被 FS 抛 503 反复重试的噪音。 | `email-channels-20261103/source/email_channels.py`（回调分流：非 FS 批次的退订/投诉/退信写入 `global_suppressions` 表并返 200，非 FS 批次的打开/点击直接返 200 丢弃）；`source/maintenance_mamba_sync.py`（周扫时顺手把 `emailSubscribed=false` 单向落入本地抑制表）；`source/maintenance_email.py` 发信前查双表。 | 中低。改到 `email_channels.py` 需严格遵守串行发布与备份；严守“只加抑制、绝不反向改回订阅”。 | **不需**（纯风控与合规加固）。 |
| **U3** | **邮件效果全链路闭环 + 点击补齐 + 跨渠道联动** | 算清自动邮件的“送达→打开→点击→注册→用券付款”全漏斗和实付 USD，能和 WhatsApp 同台比效果；人工触达能一眼筛出“发了券但 48h 没开邮件”的高价值客精准补刀。 | `source/maintenance_contact_effects.py`（把自动邮件发信记录纳入 `channel='email_auto'`，关联 Mamba 事件漏斗）；`source/maintenance_effects.py`（拆出 `pending_register` 注册转化数）；`source/maintenance_service.py`（触达名单挂上自动邮件状态）；`frontend/phase.js`（回执表补 `click` 和比率、效果页与触达页升级）。 | 低。`email_auto` 与原人工 `email` 拆开展示，不污染历史人工统计口径。 | **不需**（纯内部统计与界面）。 |
| **U4** | **修复现役 12 套邮件 Bug + 恢复分层文案 + 加 UTM 参数** | 修掉 `Valid for: 2026-... UTC` 英文病句；让 `ultra/high` 和 `silent/churn/long_churn` 真正差异化；所有按钮链接带 **UTM 参数**（网址后缀追踪标签，给 GA4 认出流量来自哪封邮件）。 | `source/maintenance_email.py`（修 `Expires:` 替换逻辑、去掉粗暴全覆盖正则、注入 UTM）；`source/coupon-email-templates/*.html & .txt`（按第四部分规格精修文案）。 | 低。改完后发吴律测试邮箱验收，核对移动端深浅模式与链接可用。 | 不新增邮件类型；建议上线前让吴律过一眼测试信。 |
| **U5** | **新增 2 类高转化补刀邮件：「待注册 48h 提醒」&「券到期前 48h 提醒」** | 抓住最容易流失的两步——游客忘注册、老客忘用券。不花一分额外券成本，预计把现有定向券核销率再拉高 **30%–50%**。 | `source/maintenance_email.py`（新增两个独立任务队列与幂等批次后缀 `_REG48` / `_EXP48`，各自独立开关与模拟预览；发前实时重查 Admin 是否已注册/已用券/已下单）；新增 2 组英文模板；`frontend/phase.js`「自动邮件」页多场景卡片化。 | 中。防重和发前重查（已下单/已用券必须跳过）是生命线，必须先跑模拟模式 + 测试邮箱。 | **需要吴律另行明确授权**（新增 2 种自动外发邮件类型）。 |
| **U6** | **Mamba 同步升级：动态价值/阶段标签 + 翻页容错** | 让 Mamba 里的 FC27 联系人标签“活起来”：客户复购跨过门槛自动升档，同步打当前阶段标签（活跃/沉默/流失），结束同事每周手导一次性标签的乱象；消除翻页中途人数变动就失败的脆性。 | `source/maintenance_mamba_sync.py`（从“只同步上周新客”扩展为“上周新客 + 价值档/阶段发生变化的已有 FC27 买家”；改翻页容错；继续保留 `ignore_flow='Y'` 与不动订阅态）。 | 中。单周更新量会比 78 人变多，仍维持 ≥1.1 秒节流与幂等 `source_id`，首批先 dry-run 核对变动人数上限。 | **不需发信授权**（仅联系人标签同步，不触发邮件）。 |
| **U7** | **客群向下拓层：纳管 FC27 腰部老客（$100–$499）走纯自动通道 + 10% 随机对照** | 盘活 FC27 复购基盘最大的一批已验证买家；不占 WhatsApp 人工配额；通过 **10% Holdout 随机对照组**（随机抽 10% 同类客户不发券不发信作纯自然对照，注：≥$500 仍严守吴律“不设随机对照”规定），真正算出自动化维护的净毛利增量。 | `source/maintenance_stages.py`、`source/maintenance_service.py`、`source/maintenance_email.py`（新增 `mid` 档，独立规则与独立自动发信日限额；对 `mid` 档按客户 ID 哈希稳定切 10% holdout；人工触达默认排除 `mid`）。 | 中。发券面额须明显低于头部（建议 5%–6% 封顶 $10–$15，或先试无券召回），防侵蚀毛利和放量太猛伤域名。 | **需要吴律拍板与授权**（① 批准纳管 $100–$499 及小额券；② 授权该层级自动发信）。 |
| **U8** | **新增「首单新客第 7 天轻培育」自动邮件** | 填补新客首单后 7 天黄金留存空白，温和引导二单（不发大券，避免培养薅羊毛习惯，首期先限首单 ≥$50 新客试跑）。 | `source/maintenance_email.py`（新增首单后满 7 天且无二单、未退订触发器，独立开关与频控）；新增 1 套英文模板。 | 中。新客对邮件频率较敏感，严控只发 1 封、绝不硬推销，紧盯退订率与投诉率。 | **需要吴律另行明确授权**（新增自动外发邮件类型）。 |
| **U9** | **全局频控冷静期 + 客户时区黄金发送窗** | 防止多个自动化场景叠加骚扰同一客户（72 小时内最多 1 封、30 天内最多 4 封，刚下单立刻撤掉在途提醒）；非即时提醒避开客户当地时间深夜（00:00–07:00），优先在周四晚/周五下午（FC 周末联赛前）送达。 | `source/maintenance_email.py`（统一发前频控闸门，复用 `maintenance_contact_countries.json` 现成时区表，到账通知保持即时发，提醒类按时区排队）。 | 低。无时区记录的客户默认按 UTC 温和时段发送，不影响投递。 | **不需**（属于防骚扰保护）。 |
| **U10** | **专区核心界面交互瘦身与卡片化升级** | 解决老板和运营打开总览看不到通道健康、自动邮件页无法管多场景、效果页渠道混杂的问题（详见第四部分交互规格）。 | `frontend/index.html`、`frontend/page.css`、`frontend/phase.js`。 | 低。遵循 `fs-ui.md`，先出静态 HTML demo 给吴律确认后再落代码。 | 界面新设计需先让吴律看 demo 确认。 |

---

### B. 技术侧 / 平台侧清单（不在 FS 仓库内，需主站技术 / David / Mamba 协同）

这 4 项 FS 仓库改不了，但直接决定转化率和长期送达率，建议由吴律 12/07 转给 David 或主站技术同步排期：

| 编号 | 事项 | 归属方 | 解决什么问题 & 优先级 |
|---|---|---|---|
| **T1** | **修复待注册领券后的跳转落地页** | 主站技术 | **P0 最高收益**。目前游客从邮件点 `/events/fc27-coupon-signup.html` 注册完会跳回 `/Ucenter.html`，看不到券也找不到商品页。改为支持 `redirect` 参数：注册完直达 `/Ucenter/coupon.html`（或直接进 `/Fc-27/Coins.html` 并弹轻提示“你的 X% 券已到账，结账直接勾选”）。顺带优化已注册用户点 `/Ucenter/coupon.html` 遇登录墙后，登录完能自动跳回原页。 |
| **T2** | **为 `mmoexp.com` 开通 Google Postmaster Tools** | 域名/DNS 运维 | **P0 送达体检**。只需在域名 DNS 加一条验证 TXT 记录，零成本开通 Google 官方发件人健康面板，实时看到 Gmail 垃圾投诉率（红线 0.1%）、域名信誉（High/Medium/Low）和加密送达率，不再蒙眼发信。 |
| **T3** | **向 Mamba 官方/技术核实并推动 3 个平台问题** | David / Mamba 客服 | **P1 平台收口**：① 明确答复 Open API 批量发信是否自动跳过黑名单和已退订联系人；② 询问 API 发信退信域能否从 `s.mambasms.com` 切至 `rebound.mmoexp.com`（让 SPF 也和发件域对齐）；③ 排查「转换 API 连接」报错（恢复 Mamba 活动销售归因）及 Open API 是否支持传 `text` 纯文本段。 |
| **T4** | **规范 Mamba 后台同事群发操作（运营流程）** | 运营团队（吴律定口径） | **P1 立刻见效、零代码**：① 停止在 Mamba 后台手动发小批 FC27 老客维护信（全收口到 FS 自动邮件）；② 今后全站/游戏大促群发默认叠加「近 90 天活跃用户」动态分组，不再 8.7 万全库盲发；③ 大促群发前排除 FS 近期（如近 7 天）已发过定向券的 `FC27-high/ultra` 人群，防止撞车。 |

---

## 三、分阶段施工顺序与每阶段验收条件

遵循**“先止血防误伤、再把账算清、接着治理存量库、最后才开新外发邮件和扩人群”**的原则，分 5 个阶段交给 Codex 施工，每完成一阶段验收一次再进下一阶段。

```mermaid
flowchart LR
    P1["Phase 1（第1周）\n止血与合规打底\nU1 + U2 + U4a"] --> P2["Phase 2（第2周）\n效果闭环与界面升级\nU3 + U4b + U10"]
    P2 --> P3["Phase 3（第3周）\nMamba动态标签与群发洁净\nU6 + T4"]
    P3 --> P4["Phase 4（第4-5周）\n两封高ROI补刀邮件\nU9 + U5（需授权）"]
    P4 --> P5["Phase 5（第6周+）\n腰部拓层与新客培育\nU7 + U8（需授权）"]
```

### Phase 1（第 1 周）：止血、告警与退订合规打底
- **施工内容**：U1（修小样本误熔断 + 停机漏发回溯 + 钉钉告警 + 总览健康灯）、U2（回调分流返 200 不再拒收外部退订 + 全局抑制表 + 同步 Mamba 退订态）、U4a（修 `Valid for: UTC` 英文病句 Bug）、前端回执表补齐 `click` 列。
- **前置依赖**：吴律提供一个钉钉告警群 Webhook。**无需新增发信授权**。
- **独立验收条件**：
  1. **代码与隔离测试**：Codex 独立审查通过，CI 全绿；183 隔离环境回归通过（重点测：发 10 封退 1 封不再误熔断；达到新阈值触发熔断并推送钉钉；外部批次退订回调返回 HTTP 200 且写入全局抑制表）。
  2. **真实入口核验**：登录 187 真实入口 `/dashboard/customers/`，截浅色、深色、390px 手机端三张图，确认总览顶部健康灯、自动邮件页「点击」列与比率、以及抑制来源计数正常显示。
  3. **实测告警与模板**：在受控测试通道触发 1 次测试告警，钉钉群收到可读中文卡片；模拟预览券到账邮件确认不再出现 `Valid for: ... UTC`，已修正为 `Expires: ... UTC`。

### Phase 2（第 2 周）：效果追踪闭环 + 跨渠道联动 + 分层文案上线
- **施工内容**：U3（自动邮件自动写入 `channel='email_auto'`、效果追踪接入邮件 5 步漏斗、人工触达加「自动邮件状态」列与“未打开优先补刀”筛选）、U4b（恢复 6 套分层英文文案 + UTM 参数）、U10（总览与效果页交互落地，施工前先出静态 HTML demo 给吴律确认）。
- **前置依赖**：Phase 1 验收通过；吴律确认界面 demo。
- **独立验收条件**：
  1. **真实数据闭环**：打开 `/dashboard/customers/` →「效果追踪 → 按联系追踪」，能独立筛选 `自动邮件（FS）` 与 `WhatsApp`，且真实展示近 7/14/30 天送达、打开、点击、用券、用券付款及回购实付 USD（未满窗样本如实标“观察中”，不造假）。
  2. **人工协同可用**：打开「人工触达」，确认能看到客户自动邮件状态徽标，且可一键筛出「邮件已发 48h 未打开」客户。
  3. **测试邮箱实收验收**：向吴律测试邮箱真实发 2 封（1 封 `ultra-churn` 已到账 + 1 封 `high-silent` 待注册），在 Gmail 实测验证：① 主题行与正文体现档位/阶段差异、无 AI 腔；② 按钮带完整 UTM 且跳转正确；③ 手机端深色/浅色排版不乱；④ 打开与点击事件在 5 分钟内回写到 FS 回执表与效果统计。

### Phase 3（第 3 周）：Mamba 同步重构与存量群发治理
- **施工内容**：U6（Mamba 同步升级支持消费升档 + 阶段标签 + 翻页容错，同时单向同步 Mamba 已退订地址进 FS 全局抑制表）；同步推进业务侧 T4（停掉 Mamba 手发 FC27 老客维护、大促群发默认叠「近 90 天活跃」分组）并跟进技术侧 T1/T2/T3。
- **前置依赖**：Phase 1 完成（全局抑制表已就位）。
- **独立验收条件**：
  1. **Dry-run 核对**：在 FS「规则与设置 → Mamba 每周同步」执行 dry-run，核对新增、升档更新、阶段更新、跳过的精确人数及排除原因，确认无异常大批误改。
  2. **自然周真实同步**：正式开启跑完 1 个完整自然周，随机抽查 3 位已从 `FC27-other` 消费升档到 `high/ultra` 的老客，在 Mamba 后台读回确认标签已更新且订阅状态未被篡改；确认 FS 全局抑制表成功同步到 Mamba 侧已退订人数。
  3. **群发指标对照**：下一场 Mamba 常规活动群发启用「近 90 天活跃用户」过滤后，复盘点击率（目标从 0.2% 级拉升至 ≥0.8%）与退订率变化。

### Phase 4（第 4–5 周）：全局频控 + 两封高转化自动补刀邮件（需吴律授权）
- **施工内容**：U9（72h/30 天全局冷却锁 + 已下单自动撤回 + 按客户时区避开深夜发送）+ U5（上线「待注册 48h 提醒」与「券到期前 48h 提醒」两套自动邮件，以及「自动邮件」页多场景独立卡片）。
- **前置依赖**：Phase 1/2 验收通过；**吴律书面授权新增这 2 类外发邮件**（技术侧 T1 注册后跳转若能同步上线最佳，若未完成则按文案兜底方案先上）。
- **独立验收条件**：
  1. **模拟模式 + 边界防重核验**：模拟跑出两类候选人，人工抽查确认 100% 满足“未注册/未用券 + 发券后未下新单 + 未退订 + 未撞 72h 冷静期”；测试已下单或已用券客户能被实时跳过。
  2. **测试邮箱实收验收**：向吴律测试邮箱各真发 1 封待注册提醒与到期提醒，检查内容、按钮、一键退订头、认证全部正常。
  3. **7 天自然周期验收**：正式启用后连续跑满 7 天，核对零重复发信、退信率 <1%、投诉率 <0.05%，并给出首周两类提醒带来的额外注册数与额外用券数。

### Phase 5（第 6 周+）：腰部客群拓层（$100–$499）与新客二单培育（需吴律拍板）
- **施工内容**：U7（上线 `mid` 档 $100–$499 全自动维护池 + 10% 随机 Holdout 对照组）+ U8（上线「首单后第 7 天新客轻培育」邮件）。
- **前置依赖**：Phase 3/4 跑稳满 2 周且域名信誉健康；**吴律批准腰部门槛、小额券面额及两项发信授权**。
- **独立验收条件**：
  1. **隔离验证**：确认 `$100–$499` 客户不会混入人工 WhatsApp 名单；10% 对照组客户在 30 天内零发券、零发维护邮件。
  2. **30 天因果实验验效**：跑满 30 天成熟窗口后，在「效果追踪」直接输出“实验组 vs 10% 随机对照组”的复购率、客单价、券成本和净毛利对比；验证净增量跑正后才放开全量，跑不正则一键关停。

---

## 四、交互与文案规格（Neon 专项设计）

### 4.1 FS 客户维护专区交互规格

严格遵守 [fs-ui.md](file:///D:/codex/FC27/codegraph-sources/FS-Workbench/docs/agents/fs-ui.md)：一个单元只放一个主数字、不用 `·` 把属性拼成长串、每个分析模块只回答一个问题并配「这块怎么读」、深浅主题和 390px 手机端均无溢出。正式施工前先出静态可交互 HTML demo 给吴律确认。

#### 1. 「总览」页升级：3 秒看清“稳不稳、忙不忙、赚没赚”
- **用户路径**：管理者打开 `/dashboard/customers/` → 默认落「总览」→ 扫一眼顶部健康条确认没故障 → 看今日待办跳转处理，或看渠道效果卡点进「效果追踪」。
- **页面结构要点**：
  - **顶部「运行健康雷达条」**（新增，单行紧凑，不抢主视觉）：放 3 个状态徽章——① `自动邮件通道`（正常绿 / 熔断红，旁注近 24h 退信率与投诉率）；② `Mamba 周同步`（上次成功时间 / 需核对红标）；③ `钉钉告警`（已接入 / 未配置）。**全部正常时低调收成一行；任一项异常时顶部高亮提示条直接带“去处理”按钮。**
  - **中区「今日待办」+「本周转化漏斗卡」**：保留原有 3 张待办跳转卡，把原来的「本周发券」和「本周联系」升级为并排小卡，新增一张 **「自动邮件本周漏斗」小卡**（内联横向 SVG 漏斗条：已发 → 送达 → 打开 → 点击 → 用券付款，每个阶段单个主数字 + 转化率）。
  - **下区「客户分层与对应动作」**：保留原矩阵，未来进入 Phase 5 开启 `mid` 档后自然增加一行 `中腰部（$100–$499 · 纯自动）`，并标明“不占人工配额”。

#### 2. 「自动邮件」页重构：从“单一开关”升级为“邮件中枢”
- **用户路径**：点「自动邮件」Tab → 先看顶部全局护栏（总开关、日总上限、频控、抑制总数）→ 再在下方场景卡片里单独启用、模拟预览或查看某一种邮件的表现。
- **页面结构要点**：
  - **区块一 · 全局护栏卡**：展示总开关、每日总上限（1–100）、熔断规则说明（“近 7 天样本 ≥30 封时退信 ≥2% 或投诉 ≥0.1% 熔断；小样本硬退信 ≥3 或投诉 ≥1 熔断”）、全局冷静期（72h / 30 天上限），以及 **「全局抑制名单概览」**（主数字 = 当前总抑制邮箱数，拆成 4 个清晰标签：FS 退订 / Mamba 同步退订 / 投诉 / 退信，不展示明文客户邮箱列表）。
  - **区块二 · 邮件场景卡片网格（桌面 2 列、手机 1 列）**：
    - 卡 1：**券到账通知**（已上线，区分已到账 / 待注册）
    - 卡 2：**待注册 48h 提醒**（Phase 4，待授权）
    - 卡 3：**券到期前 48h 提醒**（Phase 4，待授权）
    - 卡 4：**新客首单第 7 天培育**（Phase 5，待授权）
    - 每张卡结构统一：标题 + 状态徽标（已启用 / 模拟中 / 未授权）+ 4 个单数字指标（近 7 天已发 / 打开率 / 点击率 / 关联用券）+ 底部两个按钮（`模拟预览` + `开关与模板`）。
  - **区块三 · Mamba 发送回执详表**：补齐漏掉的 **`点击`** 一行，每一行同时给出「累计」「近 24 小时」「比率（如送达率、打开率、点击率、退信率）」，去掉裸数让人自己心算的麻烦。

#### 3. 「人工触达」页增强：让自动邮件给 WhatsApp 人工“打配合”
- **用户路径**：运营点「人工触达」→ 一键点顶部快捷筛「优先补刀：券已发但邮件 48h 未开」→ 先打这批最需要人工捞一把的高价值 VIP → 联系完点「记录已联系」。
- **页面结构要点**：
  - 筛选栏增加快捷切换胶囊：`全部待联系` / `优先补刀（邮件未打开）` / `邮件已点击（可轻跟进）`。
  - 名单中新增「自动邮件动态」小徽标（如 `12/05 已发·未开`、`12/05 已点击`、`邮箱已退订`、`未发自动信`），点击展开可看最近一封自动邮件的发送时间和状态，避免“刚发自动邮件又人工复读”的尴尬。

#### 4. 「效果追踪」页升级：一条账看清“哪个渠道真赚钱”
- **用户路径**：老板点「效果追踪」→ 默认看「按联系追踪（14 天窗口）」→ 顶部一眼对比 `WhatsApp（人工）` vs `自动邮件（FS）` vs `人工邮件` 的回购率、用券率和实付美元 → 向下看自动邮件专属的 5 步转化漏斗和周趋势图。
- **页面结构要点**：
  - 顶部 4 张主 KPI 卡不变（回购率、用券率、用券并付款、回购实付 USD），下方新增 **「分渠道横比卡」**（内联 SVG 横向对比条，直观对比 WhatsApp、自动邮件、人工邮件三条线，标清成熟样本数与非随机参考基准；Phase 5 的 `mid` 档则标注 `10% 随机对照`）。
  - 选中 `自动邮件（FS）` 时，展开专属 **「邮件转化漏斗」**（内联 SVG：`已发 → 送达 → 打开 → 点击 → 待注册转注册 → 用券并付款`），配一句自动生成的白话结论（如：“近 14 天已满窗自动邮件 X 封，点击率 Y%，最终带动 Z 人用券付款 $W”）和「这块怎么读」折叠说明。

---

### 4.2 英文邮件文案规格（去 AI 腔、真人感、单一按钮）

#### 五条写作铁律（交 Codex 落模板与后续运营自查共用）
1. **彻底禁用 AI 套话**：禁止出现 `We are thrilled/delighted`、`Exclusive opportunity`、`Elevate your game/squad`、`Unlock your reward`、`Valued customer`、`Don't miss out!`、`Seamless experience` 这类一眼像群发机器人的词。
2. **极短，手机一屏看完**：正文严格控制在 **50–80 个英文单词**、2–3 句直奔主题。玩家看邮件只有 3 秒耐心。
3. **单一按钮原则（Single CTA）**：整封信只放 **1 个主按钮**，按钮文案是动词 + 结果（如 `Use My Coupon` / `Register & Claim Coupon`），不堆额外链接，不塞商品卡片墙。
4. **具体数字说话，时区写清楚**：明确写折扣百分比、封顶美元数、具体到期时间（`Expires: YYYY-MM-DD HH:MM UTC`，彻底修掉 `Valid for: UTC` 病句）。
5. **低压力老熟人口吻**：像靠谱客服顺口提醒熟客“账上有张券，刚好要补币的话顺手用掉”，全篇**最多 0–1 个感叹号**，不制造假焦虑。

---

#### 套组 1：券到账通知（优化现役模板，恢复分层差异）

> **说明**：修掉正则全覆盖，区分 `ultra`（熟客老朋友语气）与 `high`（干净利落语气），以及 `silent`（温和提醒）vs `churn / long_churn`（好久不见回归语气）。所有按钮链接加 UTM。

**示例 A：`ultra` + `churn` + `issued`（超高价值流失老客 · 券已到账）**
- **Subject**：`Your {coupon_percent}% FC 27 coupon is ready (up to ${coupon_cap_usd} off)`
- **Preheader**：`Added to your MMOEXP account. Valid until {expiry_utc} — no code needed.`
- **Body**：
  > Hi there,
  >
  > It's been a while since your last FC 27 order with us. We put a **{coupon_percent}% off coupon** (up to **${coupon_cap_usd} off**) directly into the MMOEXP account tied to this email.
  >
  > If you're building your squad this week, just sign in and pick it at checkout — no promo code needed.
- **Coupon Card**：`{coupon_percent}% OFF` ｜ `Max discount: ${coupon_cap_usd}` ｜ `Expires: {expiry_utc}`
- **Single CTA Button**：`Use My Coupon` → `https://www.mmoexp.com/Ucenter/coupon.html?utm_source=fs_email&utm_medium=retention&utm_campaign=coupon_issued_ultra_churn`（注：待主站支持带券页提示直达金币页后，可 A/B 测直达 `/Fc-27/Coins.html`）

**示例 B：`high` + `silent` + `issued`（高价值沉默老客 · 券已到账）**
- **Subject**：`{coupon_percent}% off your next FC 27 order — already in your account`
- **Preheader**：`Save up to ${coupon_cap_usd} before {expiry_utc}. Just select it at checkout.`
- **Body**：
  > Hi there,
  >
  > We added a **{coupon_percent}% off FC 27 coupon** (up to **${coupon_cap_usd} off**) directly to your MMOEXP account.
  >
  > Sign in with this email whenever you're ready for your next order and select it at checkout. No code required.
- **Single CTA Button**：`View My Coupon`

---

#### 套组 2：待注册 48h 未领券提醒（新类型 · 需吴律授权）

> **场景**：发券 48 小时后仍为 `pending_register`，未注册且未下新单。重点消除“怕麻烦”和“怕用错邮箱”两个顾虑。

- **Subject**：`Quick reminder: your {coupon_percent}% FC 27 coupon is still waiting`
- **Preheader**：`Takes 30 seconds — sign up with this email to unlock up to ${coupon_cap_usd} off.`
- **Body**：
  > Hi there,
  >
  > Just a quick heads-up: the **{coupon_percent}% off FC 27 coupon** (up to **${coupon_cap_usd} off**) we reserved for you hasn't been claimed yet.
  >
  > Because you checked out as a guest before, it just needs a quick signup using **this exact email address**. Once you register, the coupon loads into My Coupons automatically (valid until **{expiry_utc}**).
- **Coupon Card**：`{coupon_percent}% OFF · Reserved` ｜ `Up to ${coupon_cap_usd} off` ｜ `Expires: {expiry_utc}`
- **Single CTA Button**：`Register & Claim Coupon` → `https://www.mmoexp.com/events/fc27-coupon-signup.html?utm_source=fs_email&utm_medium=retention&utm_campaign=pending_register_48h`
- *(兜底小字，在 T1 主站跳转修好前保留)*：`After signing up, open My Coupons or go straight to FC 27 Coins — your discount applies at checkout.`

---

#### 套组 3：券到期前 48h 提醒（新类型 · 需吴律授权）

> **场景**：已注册到账（`issued`）、距到期剩 36–48 小时、经 Admin 核验未使用且无新单。短平快、像日历提醒，零压迫感。

- **Subject**：`2 days left on your {coupon_percent}% FC 27 coupon`
- **Preheader**：`Expires {expiry_utc}. Up to ${coupon_cap_usd} off your next FC 27 Coins order.`
- **Body**：
  > Hi there,
  >
  > Friendly reminder that your **{coupon_percent}% off FC 27 coupon** (up to **${coupon_cap_usd} off**) expires on **{expiry_utc}**.
  >
  > If you don't need coins right now, no worries at all — feel free to ignore this. If you're planning to restock before the weekend, it's already sitting in My Coupons ready to use at checkout.
- **Coupon Card**：`{coupon_percent}% OFF` ｜ `Expires: {expiry_utc}`
- **Single CTA Button**：`Go to My Coupons` → `https://www.mmoexp.com/Ucenter/coupon.html?utm_source=fs_email&utm_medium=retention&utm_campaign=coupon_expiring_48h`

*(注：“If you don't need coins right now, no worries at all”这种克制真诚的表达，在海外电商老客邮件里实测显著降低退订和垃圾投诉，同时反而提高好感度和点击率。)*

---

#### 套组 4：首单新客第 7 天轻培育（新类型 · Phase 5 需吴律授权）

> **场景**：首单消费 ≥$50、满 7 天未复购、未退订。**不发券**，核心是建立“靠谱、快、有问题随时找得到人”的信任感，顺手给周末补货入口。

- **Subject**：`How did your first FC 27 order go?`
- **Preheader**：`Thanks for trying MMOEXP — reply anytime if you need help with your next order.`
- **Body**：
  > Hi there,
  >
  > Thanks again for picking up your FC 27 Coins from MMOEXP last week. Just checking in to make sure everything arrived smoothly.
  >
  > If anything ever feels off or you have a question about delivery methods, just hit reply — our team reads these. Whenever you're ready to upgrade your squad for the next Weekend League, we're here 24/7.
- **Single CTA Button**：`Browse FC 27 Coins` → `https://www.mmoexp.com/Fc-27/Coins.html?utm_source=fs_email&utm_medium=lifecycle&utm_campaign=new_buyer_d7`

*(注：因为 `Reply-To` 已经修成 `business@mmoexp.com`，鼓励真实回复不仅能收售后反馈，还能帮邮箱拿到最强的正面互动信号——在 Gmail 眼里，收件人主动回复一封信是最高权重的“非垃圾邮件”加分项。)*

---

## 五、我不同意或不该做的事

做 S 级方案，想清楚“什么绝不能干”和“要干什么”一样重要。下面 5 件事我明确反对现在做：

1. **反对把 Mamba 后台的大促群发搬进 FS 自研一套群发系统**
   - **理由**：Mamba 已经把拖拽排版、8 万级群发队列、定时发送都做好了。在 FS 里花几周时间重造邮件编辑器、图片素材库和群发调度，不仅维护负担重，还会和 Mamba 抢活干。最省力高效的架构是**严格分工**：**FS 当大脑**（管客户数据、动态标签、1v1 触发式精准邮件、全局退订抑制、归因算账），**Mamba 当肌肉**（管通道送达 + 运营同事做大促视觉群发，但必须用 FS 同步过去的动态标签和活跃分组）。

2. **反对一口气铺开 5～8 种全生命周期自动邮件（弃购连环催、周报资讯、跨游戏推销、生日祝福全上）**
   - **理由**：自动邮件 12/05 刚开，退信域还没对齐，Google Postmaster 还没开，加上 Mamba 近期刚连发过三次 8.7 万全库盲发，域名信誉经不起瞎折腾。发太多低意图邮件只会把退订和投诉顶爆。**先把“券到账 → 待注册 48h → 到期前 48h”这三板斧跑透**，它们直连真金白银的券，转化确定性最高、打扰感最低。

3. **反对用大模型实时给每个老客“千人千面生成”英文邮件正文**
   - **理由**：看起来很炫，实操全是坑——容易编造券额或有效期、写出浓重 AI 腔、不小心暴露内部标签（比如对客户说“因为你流失了 30 天”），而且没法做严格的发送前审计。用**人工精修的有限套高质量英文模板 + 程序确定性变量替换**，稳、零幻觉、好复盘。

4. **反对用自动邮件替代 ≥$500 的 WhatsApp 人工维护，也反对把 $100–$499 塞进人工名单**
   - **理由**：≥$500 尤其是 ≥$1000 的大客单，毛利厚、关系重，WhatsApp 真人沟通的信任感是任何自动邮件替代不了的；每天 20 人的人工额度必须死守头部。反过来，$100–$499 人数多、单客毛利薄，必须走纯自动发券/邮件，不能稀释人工精力。两者应该打配合（邮件没开的头部推给 WhatsApp 补刀），而不是互相替代。

5. **反对拿那 21.5 万“近 90 天零互动”的死粉继续硬发大促邮件，更绝对禁止改回退订状态**
   - **理由**：改回退订状态既是合规红线也是自毁域名；至于 Mamba 库里占 80% 的长期沉睡地址，以为“多发几次总有人点”其实是最大的误区——每次发 8.7 万换来 0.2% 点击，都是在向 Gmail 证明“我们的邮件大多没人看”，最后反噬 VIP 维护邮件和正常订单邮件的进箱率。这批沉睡粉应该果断从日常大促群发里摘出来，以后最多低频做一次专门的“唤醒确认”，没反应就彻底移出活跃发送池。
