# FS 游戏资讯雷达

在工作台打开「游戏监控台」即可查看同事维护的 WorkBuddy 游戏资讯雷达。「打开原页」在新标签页打开同一雷达。FS 的目录入口、`index.html`、`operations.html` 和原情报筛选书签都打开雷达，游戏数据由雷达原页更新。

## 网页与共享数据

[网页构建器](build.py)把当前的雷达分享地址、[样式](web/styles.css)和工作台主题编入同一份 HTML。生产分享地址由发布环境提供，构建产物沿原工作台鉴权入口交付。更新分享地址时，由原发布者提供新的可用地址。

游戏监控页面只加载雷达。原数据采集仍有三个独立使用方。

- [成员连接器](../../../fs_mcp_connector/catalog.json)通过既有鉴权路由读取 `intelligence.json`、`intelligence.status.json`、`seo-news.json`、`seo-news.status.json`。
- [SEO 日历](../../../mmoexp_google_data/seo/calendar.py)读取已发布的 `game-monitor.json`。Hermes 日报核对快照对应的 `game-monitor.status.json`、有效期及内容摘要。
- Hermes 的资讯查询复用 MMOEXP 新闻快照。[共享采集任务](backend/discovery.py)按[原定时器](deploy/fs-game-intelligence.timer)运行。

## 构建和验证

从仓库根目录执行。真实分享地址只在受保护的发布环境中设置为 `FS_GAME_RADAR_URL`。浏览器测试用自带的测试地址，在临时目录构建页面。

```sh
python ui-system/modules/game-monitor/build.py --output ui-system/modules/game-monitor/candidate/operations.html
python -m unittest discover -s ui-system/modules/game-monitor/tests -p "test_*.py" -q
node ui-system/modules/game-monitor/tests/browser.cjs
```

## 发布和恢复

[准备脚本](prepare_ui.py)生成并检查清单。通过既有发布器核对当前版本和备份、原子切换两份受保护的 HTML，并保留共享数据接口与历史版本。发布后从工作台菜单和旧书签读回，验证嵌入雷达、「打开原页」及原鉴权。回退使用本次清单摘要及对应备份。
