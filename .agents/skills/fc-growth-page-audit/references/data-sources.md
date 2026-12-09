# 四源取数与字段避坑手册

> 严守只读原则与零 PII：本文件只记录查询口径、接口路径、参数约定与已知字段坑，不存储任何密钥、Token、服务器密码或真实客户样本。凭据仅从本机当前授权环境变量/凭据文件按需动态获取，绝不落盘到仓库。

---

## 1. 187 后台订单库（`/admin/order.Order/index`）

### 常用定位参数
- 管理者经已授权 SSH 只读通道在服务端查询 `http://127.0.0.1:8912/admin/order.Order/index`，默认加 `site_id = 266`（主站 `www.mmoexp.com`）。成员从本人连接器目录选择可见的同口径操作；目录缺项时标明覆盖。
- 常用 `gid`：`1327`（FC 27）、`891`（Aion 2）；时间统一用 `Asia/Shanghai`。
- 若同时统计「已付 + 未付」并与 GA4 漏斗对齐下单日期，使用创建时间戳字段 `timestamp` 做 `RANGE`（`render=datetime`），而非仅看 `paytime`（未付单没有 `paytime`）。

### 必防字段坑（实测踩坑沉淀）
1. **筛未付订单必须传 `status=0`，不要传 `pay_status=0`**：实测 `search[field]=pay_status&val=0` 返回空列表；传 `status=0` 才正确返回全部未支付订单。
2. **商品大类按 `content` 拆分**：FC27 同在 `gid=1327` 下，计算纯净金币订单（`Coins`）时必须用 `content` 包含 `"coins"` 且排除 `sbc / player / pack / boost / evolution`，把被排除项合并作为**同游戏非金币对照组**。
3. **剔除异常测试脏金额**：大额分析（`≥$150`）核对美元面额时，先检查 `amount * rate` 异常超大值（如 `>= 50000`），仅计入尝试笔数、剔除出汇总金额，并在口径说明中披露。
4. **切分「真新客 / 老会员 / 游客」不要轻信 `isNew` 与 `uid_site_ordernum`**：
   - 实测 `isNew` 字段常全为 `0`，且 `uid_site_ordernum` 返回列表结构 `[uid, site, order_no]` 而非整数历史单数；
   - **正确切法**：`uid == 0` 归为**游客直购（Guest）**；利用 `uid` 单调递增特性，统计每周截点日前的历史最大 `uid` 作为水位线，区分**当周新注册（`uid > 上周最大uid`）**与**老注册会员（`0 < uid <= 上周最大uid`）**。
5. **区分支付通道日志的「明盒」与「黑盒」**：
   - **明盒通道（`payback=1` 为主，带 `remark` 原因）**：`CardPay`、`Apple Pay`、`Google Pay`、`PIX` 等；分析 CardPay 需把 `Cancelled by customer`、`(empty/no_callback)` 与真银行/风控拒付（`3-D Secure`、`Antifraud`、`Insufficient funds`）拆开，不能一锅端算作银行拒付。
   - **黑盒通道（`payback=0`，`remark` 全空）**：`Airwallex`、`Klarna`、`PayPal` 等——设计挽留或防重锁机制时必须把这些黑盒纳入边界条件。
6. **区分「可自救重试」与「彻底走失」**：把未付单与窗口内已付单按小写归一化邮箱做**内存单向 Hash**（不输出明文），匹配 `paid_ts >= unpaid_ts`，即可精确算出每条通道「换道自救去向（如改切 Apple Pay / PayPal）」与「彻底走失率」。
7. **折扣码与让利成本核算**：用 `discount_code` 统计 KOL 带货码（如 `MATTHD`、`FCCOINS`、`FUJI`、`R2S` 等）使用率变化；用 `(before_discount - amount) / before_discount` 分桶核对高让利订单（如净折 `≥10%`）占比变化。

---

## 2. GA4（Data API 只读）

### 核心切片维度与指标
- 必拉基础指标：`sessions`、`newUsers`、`engagedSessions`、`bounceRate`、`averageSessionDuration`、`addToCarts`、`checkouts`、`ecommercePurchases`。
- **核心转化断层链路**：拆解为三段转化率，精准定位问题发生在「首页/商品页吸引（`Sess→ATC`）」、「进购物车意愿（`ATC→Chk`）」还是「进二级页见真价/结账放弃（`Chk→Buy`）」。
- **必做四类交叉切片**：
  1. `date × sessionDefaultChannelGroup`（在改版日画垂直线做**单日断点检查**）；
  2. `newVsReturning × sessionDefaultChannelGroup`（专门检查「手机端/直访老客」心理落差与「SEO/桌面新客」转化变化）；
  3. `deviceCategory × newVsReturning`（Mobile vs Desktop 差异，核对 187 设备尝试占比 ~75% 是否被前端交互误伤）；
  4. `pagePath`（重点查 `/Cart.html` 的 `screenPageViews / sessions`：数值升高代表用户在购物车看到涨价或报错后反复回退核价）。
- **AI 搜索与推荐（GEO 流量侧）**：检查 `sessionSource` / `sessionMedium` 中 `chatgpt.com`、`perplexity.ai`、`copilot.microsoft.com`、`gemini.google.com` 等来源会话与转化，观察 LLM 引流变化。

---

## 3. Google Search Console（GSC）

FC27 先从 FS 的 `seo` 排名操作读两端采样和质量，确认哪些国家和词确实变了，再进入下列 GSC 对照。两者的排名不是同一个数，见[排名与份额口径](knowledge/reporting/fc27-monthly/DATA.md#自然搜索与页面购买)。

### 必查四层结构
1. **大盘与频道分层对比**：同时拉 `sc-domain:mmoexp.com` 全站日趋势、FC 相关查询/页面整体，以及精确目标 URL（如 `https://www.mmoexp.com/Fc-27/Coins.html`）与多语种路径（`/uk/` `/fr/` `/de/` `/es/`）。
2. **词级下钻排查混杂因素**：拉目标 URL 在「改版前（拆开高峰异常日与常规日）」vs「改版后 W1/W2」Top Query 的 `clicks / impressions / ctr / position`。
   - **必检陷阱**：如发现某词排第 20–30 名却打出 50%–70% 超高 CTR 且几天后骤停，说明存在异常刷点击脉冲，**不得把脉冲回落误判成改版掉量**；同时对照未改版的老页（如 `/fc-coins.html`、`/fut-coins.html`）排除站内权重迁移。
3. **GEO 国家维度**：拉取 `country` 维度的曝光、点击、CTR 与平均排名，对照 187 后台各国支付未付率矩阵。

---

## 4. Google Ads（Search 只读）

- 严格只读查询 FC 系列 Campaign 在 Pre vs Post 对称窗口的日粒度 `cost_micros`、`clicks`、`impressions`、`conversions`、`conversions_value`、`search_impression_share`。
- **关键剪刀差检验**：算 `CPC = cost / clicks`、`CVR = conversions / clicks`、`CPA = cost / conversions`、`ROAS = value / cost`。若 `Clicks` 持平甚至上升、`CPC` 下降，而 `CVR` 断崖下跌、`CPA` 反升，即铁证问题不在买量贵，而在**落地页 → 结账页接不住流量**。

---

## 5. 线上页面源码与 Figma 设计稿检查

- **线上源码直检（防只看设计稿误判）**：抓取目标页 HTML，同时检查：
  1. `<script type="application/ld+json">` 中的 `Product / AggregateOffer`（`lowPrice`、`highPrice`）与前端 JS 动态写价（如 `fc27ResolveOffer`、`display_promo_title`、`display_coupon_off`、`max_reduce`）口径是否一致；
  2. 多语种/地区参数（`_region_factor`）及游客默认提示文案（如设计稿写 `30%` 而线上配置实际为 `15%`）。
- **Figma 设计稿视觉核对**：优先使用已安装的 Figma 插件读取节点标注，或通过 `ego-browser` 打开节点 URL，隐藏侧边栏（`Ctrl+\`）并分区域放大截图，确保每一个小字提示、连线条件（例如“重试3次才切通道”）和灰色限制条都在视觉上读清再评审。
