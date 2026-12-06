# 老客维护与邮件营销升级：共同事实（2026-12-06）

两份方案稿（Claude、Neon）都以本文件为准。来源已标注，标“待核”的是还没验证的推测。

## 吴律原话

1. 「你客观评审一下，现在这套FS作为中枢的老客维护系统，还有什么优化或者需要拓展的地方？邮件营销还有什么优化调整的空间吗？」
2. 「这套施工改造计划按照S级标准进行，你先跟Neon定好方案后综合对比，然后定好总体的改造施工的顺序，交给Codex进行施工。最后完成一个阶段验收一次，直到完成所有的升级」

定级：**S 级**（`docs/agents/large-proposals.md`）。Claude 主控验收；Gemini（Neon）出第二方案，并负责交互和文案规格；Codex 实现，另开 Codex 任务独立审查。

## 现有系统（截至 12/06）

代码：`releases/fs-dashboard/hermes-customer-lifecycle-20261019/`（以下简称“专区”）。

### 1. 名单与分层
- 维护池只覆盖 **FC27 历史消费 ≥$500** 的客户。
  - 分两档：high、ultra。
  - 分三个阶段：silent（沉默）、churn（流失）、long_churn（长期流失）。
  - 来源：`maintenance_stages.py`、`maintenance_sources.py`。
- 推荐池每档 5 人，人工复核后确认（`maintenance_review.py`）。
- 吴律已定：≥$500 不设随机对照组。
- 用户分析按 FC26+FC27 合并看，客户维护分层只看 FC27。

### 2. 发券
- 4 张定向券：ID 1539、1541、1543、1545。
  - 30 天额度，带防重。
  - 系统自动发券，人工也可以在 FS 里手动发（`maintenance_dispatch.py`）。
- 券直接发到邮箱。
  - 没注册的客户状态为 `pending_register`，用这个邮箱注册后券会自动入账。
  - 邮件里的注册按钮跳到 `/events/fc27-coupon-signup.html`，由它打开主站注册抽屉。
  - **主站注册完会跳到 /Ucenter.html，不是领券页**。改这一步需要主站改动，不在 FS 仓库。

### 3. 券到账邮件（12/05 19:18 正式开启）
- 发送路径：FS 调 Mamba Open API；Mamba 底层是 SparkPost。
  - 发件人：service@；Reply-To 已修正。
- 模板共 12 套：
  - 档位 2 × 阶段 3 × 已到账/待注册 2；
  - 每套都有 HTML 和纯文本两版；
  - 正文有退订链接 `{{{user_defined_unsubscribe_link}}}`。
- 发信保护（`maintenance_email.py`）：
  - **拉黑名单**：FS 回调账本里出现过 `spam_complaint`、`list_unsubscribe`、`link_unsubscribe`、`bounce` 的地址不再发。
  - **熔断**：近期退信 ≥2% 或投诉 ≥0.1% 时停发。
  - 支持模拟模式；请求 ID 统一用 `FCSM_` 前缀。
- **目前只有这一种自动邮件**。没有券过期提醒、待注册提醒、新客、复购、召回或活动类的自动邮件。

### 4. 回调账本（`releases/fs-dashboard/email-channels-20261103/source/email_channels.py:245`）
- 只记录 **FS 自己发出的批次**（`sends` 表里有的 batch_id + 收件人）。
- 其他批次的回调直接拒收，抛 `LookupError`，Mamba 会重试。
- 结论（已核源码）：**Mamba 后台群发产生的退订、投诉和退信，FS 都收不到**，所以 FS 的拉黑名单不包含这些人。
- 待核：
  - Mamba 通过 API 发信时，会不会自动跳过已在 Mamba 里退订的联系人？
  - Mamba 对被拒收的回调会重试多少次？会不会累积？

### 5. 邮件认证与送达
- DKIM 签名域 d=mmoexp.com，与发件域对齐，DMARC 通过。
- 退信域：
  - API 发信用 s.mambasms.com，参数改不了，需要 Mamba 服务端处理。用户已接受。
  - Mamba 后台群发用 rebound.mmoexp.com。
- 待核：
  - API 发出的邮件头里有没有 `List-Unsubscribe` 和 `List-Unsubscribe-Post`（一键退订）？可以在 Gmail「显示原始邮件」里查。
  - mmoexp.com 有没有开通 Google Postmaster Tools？

### 6. Mamba（主店 business@mmoexp.com）
- 规模：
  - 12/05 有 26.9 万联系人，今年的买家覆盖 96%；
  - 已清掉 4,902 个无效地址。
  - 活跃度分布（多久没打开、没点击）**没有统计过**。
- 每周同步新买家（`maintenance_mamba_sync.py` WeeklySync）：
  - 已开启，每周一约 04:25 运行；
  - 首次运行同步了 78 人；
  - 新联系人标为已订阅，已退订的保持原状；
  - 同时打价值档标签（FC27-high / FC27-other）。
- 420 名手动导入的老客已补好标签。
  - Mamba API 对没有 originId 的联系人返回 412，补标签走的是后台导入。
- Mamba 后台群发由同事操作，**FS 不知道发了什么、发给了谁**。
- 平台问题（「转换 API 连接」报错、退信域）由吴律 12/07 转给 David。

### 7. WhatsApp 和其他渠道
- WhatsApp 半自动（`maintenance_outreach.py`）：
  - FS 给出名单、文案和推荐策略，人工用公司商业号联系，每天不超过 20 人；
  - 支持记录已联系，以及 WhatsApp 直达链接。
- 广告名单：每周给 David 一份明文名单（`fs-fc-audience`，首期 12/07 06:00），广告投放不并进 FS。
- 手机号和邮箱：Admin 能看到的都是已同意营销的。没有手机号就等于没同意，只走邮件。

### 8. 效果追踪（已上线）
- **发券规则效果**（`maintenance_service.py` `effect_view`）：
  - 看 7、30、60 天窗口；
  - 统计触发人数、回购率和用券情况；
  - 对照组用“规则启用前”同类客户的历史回购率（`_baselines`）。
- **联系效果**（`maintenance_contact_effects.py`）：
  - 看 7、14、30 天窗口；
  - 可按渠道（whatsapp、email、other）、档位、周筛选；
  - 统计回购、金额、券可用、已用券、用券且已付款；
  - **对照组**：同一天、同档同阶段、观察期内没被联系的客户，标为 `method='non_random'`（非随机对照）。
- 回购只算 FC27（GID）的复购订单。
- 邮件打开和点击已经进了回调账本，**但还没进效果视图**。
- 待核：邮件渠道的样本是否计入 `channel='email'`，还是只有人工“记录已联系”才算？

### 9. 运维和监控
- 定时任务：
  - 每周一 07:30，Codex 只读检查 Mamba 同步；
  - 12/07 09:30 一次性提醒和核验。
- **专区没有任何钉钉或 Webhook 告警**（已核：源码里搜不到 dingtalk/webhook）。熔断触发、同步失败、发信报错，都要等人去看才会发现。
- 其他项目已有钉钉自定义机器人的先例（Reino 排名告警），但群还没定。

## 授权与边界（沿用）
- **外发邮件**：
  - 新增任何自动外发邮件类型都要吴律另行授权；
  - 测试收件人只能用 wulv006@gmail.com 和 wulyu006@gmail.com。
- **不要碰**：
  - 不要把退订的人改回订阅；
  - 不要删 Mamba 联系人、店铺或测试草稿；
  - 不要点「重置密钥」，不要改回调，不要提交「转换 API 连接」；
  - 不要在 Mamba 里购买或充值。
- **P0 不碰**：fs-order-session 和 FC 自动改价。
- **发布**：
  - 串行发布，走原发布器，带备份和回滚；
  - 正式 clone 只能 ff-only；
  - CI 绿且 Codex 审查完成后才合并。
- **敏感信息**：不打印、不提交 token、密钥、完整回调 URL、客户邮箱和手机号。
- **审查尺度**：极低概率的边界情况不必逐条防御（吴律偏好）。
