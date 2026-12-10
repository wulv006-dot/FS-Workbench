# FC27 互动日报

两个机器人在 MMOEXP Official Club 记录玩家触发的按钮、斜杠命令及受理的普通消息。服务配置中的运营测试账号、测试群及机器人账号均不入账。每个 Discord 事件最多计一次。两次真实点击分别计数。

按钮计数覆盖 Discord 回传的原生按钮，包含有私密回复的情况。直接跳转网页的按钮、表情、下拉框和表单提交不计入按钮。普通消息只在现有聊天路由受理后入账，`/chat` 归入斜杠命令。自动发帖、自动赛况及后台任务不计。

在 187 以巡检账号运行以下只读入口，并传入所查的北京时间自然日。

```sh
/opt/mmoexp-fc-community/.venv-ssl/bin/python -B /opt/mmoexp-fc-community/interaction_stats.py --date YYYY-MM-DD
```

`bots.assistant` 与 `bots.chat` 分别输出按钮、斜杠命令、聊天、总互动量和去重人数。`combined.unique_users` 跨两个机器人去重。快照只保存聚合值。上线日标为 `partial_day`，上线前或缺库标为 `unavailable`。对照服务停机及 `Discord interaction statistics write failed` 日志判断覆盖，不能用空结果补零。

部署目录为 `/opt/mmoexp-fc-community/var/engagement`。通过当前发布流程保留原服务和代码备份，在此目录为两项服务分别准备私有写入目录，并以同一个只读 32 字节 `actor.key` 计算每日用户摘要。统计库仅保存日期、类别及摘要，在下一次写入时滚动清理 30 天前的事件。密钥及数据库留在 187。
