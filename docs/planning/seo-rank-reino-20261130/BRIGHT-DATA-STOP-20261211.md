# 四游戏 Bright Data 停采：2026-12-11

用户已确认停止 FC27、D4、AION2、WOW Forever 的 Bright Data 夜间采集，保留历史。FC27 的 Reino 在 12 月 7–11 日连续五天可用；另外三个游戏将不再产生新的旧版关键词/竞品排名。Reino、GSC、GA4、Admin、订单及四游戏 SEO 定时器保持原状。只关闭 FS 的采集开关，不动 Bright Data 账户、zone 或密钥。

## 187 发布清单

- 从 main 的已合并提交发布，使用现场 `/etc/fs-seo/config.json`，只将 `sources.serp.enabled` 从 `true` 改成 `false`；不能整份覆盖生产配置。现有日批会重新读配置，无需重启任何服务。
- 避开北京时间 02:20–03:50。核日批、Reino 预同步及通知服务空闲，沿用原发布器的导航/看板共享锁，再持有 SEO 批次锁。记录现场配置 SHA-256，并在替换前核对未变。
- SEO 工作库原有 35 天轮换不会因为停采而停止。先在私有、不参与轮换的 `/var/backups/fs-seo/bright-data-20261211/` 保存原配置（0600）和一份 Bright Data 排名归档（只含 `facts`、`coverage` 的 `source='serp'` 行）。读取工作库用 SQLite `mode=ro`，在同一读事务复制两表，核对四游戏行数与日期边界，再验证归档的 `PRAGMA integrity_check` 和 SHA-256。归档未验证不得关闭开关。现有快照、工作库和保留规则不改；旧排名会按原规则退出滚动看板，仍可从归档查询。
- 使用原发布器的原子替换工具保存配置（0600），读回比较解析后的 JSON 与发布前的唯一区别。核实 SEO 日批和 Reino 的定时器仍 active，当前发布快照 ID 和 SHA 未变，保留发布回执。若需回退，先验收配置当前 SHA 与本次发布产物一致，再在同样的锁下原子恢复备份；归档不随回退删除。
- 次日自然轮：核对 SEO 日批正常发布、FC27 Reino 更新，以及 `provider_requests` 未新增、SERP 未产生新的源日。不开手工采集验证。
