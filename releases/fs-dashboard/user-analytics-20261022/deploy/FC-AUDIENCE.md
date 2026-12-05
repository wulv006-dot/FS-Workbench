# FC 广告周名单部署交接

从用户分析页进入 `/dashboard/users/fc-audience/`。同一 FS 门户会话可 `GET /dashboard/users/fc-audience/latest.csv` 下载最新一期，或带 `date=YYYY-MM-DD` 调用 `download.csv` 下载保留期内指定截止日。接口返回 `text/csv`、UTF-8 BOM、`Content-Disposition: attachment`、`Cache-Control: no-store`。首期发布前页面显示等待，下载返回 404。

## 口径

- 只取 MMOEXP 主站 266 的 FC26（833）与 FC27（1327）有效订单。每期读用户分析日更发布回执中的 `data_version`，从历史起点到周一上海 00:00，截止日为周日。身份沿用 `exact-primary-email-v1`。
- `high_value_seed` 调当前共享配置的 FC27 `tier()`，纳入高价值及超高价值。`fc27_lapsed` 用 FC27 上海末购日期差，包含第 14 天和第 90 天。`fc26_not_fc27` 按该版完整覆盖内已购 FC26 且从未购 FC27。`exclude_recent_buyers` 取截至周日的七个自然日，覆盖 FC26 和 FC27。
- `last_paid_date`、国家和手机号取范围内最新有效 FC 订单。同一上海付款时刻按订单键稳定排序。最新这笔未提供号码时保留邮箱，手机号留空。电话无法解析或号码无效时留空，未知国家留空。各分类分别去重，有手机号人数跨分类去重。FC27 累计消费已知金额取整，FC27 有购买但所有金额未知时留空。
- CSV 原样存明文 E.164。Excel 用「从文本/CSV」载入时把 `phone_e164` 设成文本以保留 `+`。以公式起始字符开头的少数邮箱前加单引号，脚本如需还原精确地址，只对这一形式去掉一层导出转义。

## 发布清单与配置

1. 用 [release_fc_audience.py](release_fc_audience.py) 生成已合并提交的候选。适配器复用 FS 现有导航 publisher 的 SHA、发布锁、CAS、备份、回退和 Range 健康检查。准备私有 `--capture` 目录，`sha256.json` 键为脚本 `TARGETS` 与 `PROTECTED` 的绝对路径，值为现有文件 SHA-256，新目标填 `null`，`navigation.conf` 放当前 Nginx include 原字节。

   `--previous` 填 `0546de91bf4793b3882e235f70fe7a4b801902de`。此提交原样导入 187 的现役 Range 与用户分析页，并复用 #1460 合并前与现场匹配的 `user_store.py` 和 `rbac.py`。发布 checkout 须可读取该提交。适配器校验 Range 与用户分析页的固定 SHA-256，再将四份现役源码的 Git 字节与捕获哈希逐项比较。若报 `audience_previous_baseline_mismatch`，核对 `--previous`。若报 `audience_active_source_drift`，重新捕获当前源码并确认应移植的变更后再制包。

   ```sh
   python3 -B release_fc_audience.py prepare --repo <checkout> --commit <merged-commit> \
     --previous 0546de91bf4793b3882e235f70fe7a4b801902de \
     --capture <private-capture> --stage <new-stage>
   ```

2. 候选 `approved-manifest.json` 默认 `releaseReady=false`。按 FS 发布流程锁定实际载荷与批准 SHA，再在 stage 运行 `release_fc_audience.py inspect`、`apply --approved-manifest-sha <sha256> --release-id <nav-UTC-id>`。载荷是用户分析订单投影代码、四份名单代码、Range 路由、IAM 资源、用户分析导航链接、Nginx include 和两份新 systemd 单元。激活动作只重启 `auth-portal.service`、`fs-business-range.service`，校验并重载 Nginx，重新加载 systemd。
3. FS 管理员按现行超级角色访问，普通 Viewer、角色通配和兼容规则均无法取得名单。只有当前授权明确要求给现有 FS 账号开放时，才配置 `fc-audience` 的账号级显式 `view`。IAM 路径为 `/opt/auth-portal/data/fs-iam/policy.json` 的 `bindings[实际账号].grants`，新增 `{"resources":["fc-audience"],"actions":["view"]}`，沿用 `rbac.save_policy` 带管理员身份和审计备注保存。保留账号原角色、授权和拒绝条目。
4. 安装独立依赖目录并核对版本。服务只从该目录导入 `phonenumberslite`。号码库包哈希见 [fc-audience-requirements.txt](fc-audience-requirements.txt)。

   ```sh
   /opt/python39/bin/python3 -m pip install --no-deps --require-hashes --only-binary=:all: \
     --target /opt/fs-hermes-fc/fc-audience-deps -r fc-audience-requirements.txt
   cmp /etc/localtime /usr/share/zoneinfo/Asia/Shanghai
   systemd-analyze verify /etc/systemd/system/fs-fc-audience.timer /etc/systemd/system/fs-fc-audience.service
   ```

### 已部署 #1462 后的 systemd 219 修复

187 使用 systemd 219。日历表达式使用上海本地时间及显式小时列表，服务启动前用 `install` 创建 root 所有的 `0700` 名单目录。

已经部署 #1462 时，私有 `--capture` 只需 `sha256.json`，记录两个现役单位及 `PROTECTED` 的 SHA-256。使用 `prepare --systemd-compat --previous 4efa9b905faec0741b5b7f38ff77bd5c849aaf81`，其余参数与正常发布相同。审核两项载荷后用同一适配器执行 `inspect` 和 `apply`。适配器核对两个旧单位与 #1462 的 Git 字节并只替换这两个单位，执行 `daemon-reload`。启用后通过 `systemctl list-timers --all` 检查下次触发时间，并读回 timer 和 service 的 `LoadState=loaded`。

## 一次性历史回填与启用

1. 发布新投影后在 187 复用现役 Admin 共享会话及 `user_jobs.py sync --recheck`。先用完整日验证再分段补齐历史；付款日均以上海零点切分，结束日不计入，FC27 从 2026-09-08 有单，FC26 需要从 `history_backfill_start`（现为 2026-01-01）补齐。已成功窗口按原回执推进，遇 `deferred` 从该窗口恢复。回执只核日期、状态和计数。

   ```sh
   /opt/python39/bin/python3 -B /opt/fs-hermes-fc/user_jobs.py sync --site 266 \
     --start <first-shanghai-date> --end <exclusive-shanghai-date> --recheck
   ```

2. 联系方式表 `fc_audience_contacts` 位于 `/var/lib/fs-user-analytics/customers.sqlite3`，沿用该库和备份的私有权限；历史回填涉及站点的现行全状态读取，表只存 FC26/27 联系观察。原始订单正文、回放版本和用户分析接口保持原字段。新产物是 `0700` 目录 `/var/lib/fs-fc-audience` 中 `0600` 的 `editions.sqlite3`。新一期和清理旧期在同一事务中提交，保留最近 8 期。普通日志只有汇总回执和受限错误码。
3. 回填后启用 `systemctl enable --now fs-fc-audience.timer`。周一 06:00（上海）首触发，同日每 15 分钟重试缺失回执或缺失联系方式观察的发行；成功后同一期只复用。发生缺口时保留上期可下载。核预期周日截止日、发布版本、各分类数和手机号人数，使用管理员、已明确授权的白名单账号（如有）及一个普通账号分别回读页面、最新期、历史期和 GET 方法权限。确认匿名入口执行门户认证，响应头无缓存，核现有 v4 明细和连接器明细字段。确认下一个真实周一自然轮入库。

## 回退

先禁用并停止 `fs-fc-audience.timer`，若服务正在生成，等其结束。用 IAM 的原子保存和审计入口撤销本批账号的 `fc-audience` 授权后，使用同一适配器 `rollback --backup <原发布备份目录> --approved-manifest-sha <原批准SHA>`。旧 IAM 校验器要求策略中的资源均可识别，先移除新资源授权。验证原用户分析和门户入口，保留私有订单库、名单库、备份及审计供回查。

已应用兼容修复时，先按兼容修复的备份目录和批准 SHA 回退两份单位，再按原发布备份和批准 SHA 回退整项功能。仅回退兼容修复后定时器保持禁用，直到兼容单位恢复。
