const gameAssetBase = new URL('.', document.currentScript.src);
const gameTimerTasks = [];
window.FS_GAME_TIMERS = [];
function scheduleGameTimer(run, delay){
  const start = () => window.FS_GAME_TIMERS.push(setInterval(() => {
    if(!document.hidden) run();
  }, delay));
  gameTimerTasks.push({run, start});
  if(!document.hidden) start();
}
document.addEventListener('visibilitychange', () => {
  for(const id of window.FS_GAME_TIMERS.splice(0)) clearInterval(id);
  if(document.hidden) return;
  for(const {run, start} of gameTimerTasks){
    start();
    run();
  }
});

let gameGuideData, gameGuideRequest;
function loadGameGuide(){
  if(!gameGuideRequest){
    gameGuideRequest = fetch(new URL('game-guide.json', gameAssetBase)).then(response => {
      if(!response.ok) throw Error('game guide HTTP '+response.status);
      return response.json();
    }).then(data => {
      if(!data?.guide || !data.tools) throw Error('invalid game guide data');
      gameGuideData = data;
    }).finally(() => { gameGuideRequest = null; });
  }
  return gameGuideRequest;
}
window.GAME_TIMELINE_DATA = {
 "updated": "2026-09-28",
 "games": [
  {"key":"ea-sports-fc","name_en":"EA SPORTS FC Series (FC 26 / FC 27)","name_cn":"EA SPORTS FC 系列（FC26 / FC27）","tier":"S","owner":"吴律","group":"球类","developer":"EA Vancouver / EA Romania (EA SPORTS)","publisher":"Electronic Arts","platforms":["PS5","PS4","Xbox Series X|S","Xbox One","PC (EA app/Steam/Epic)","Nintendo Switch","Nintendo Switch 2","Amazon Luna (FC26)"],"monetization":"付费买断 + 内购。FC27 标准版 $69.99（Steam 国区 ¥248），终极版 $99.99（国区 ¥448），Ultimate Plus 限时版（2026-08-31 前），另提供免费 FC 27 Lite（2026-09-25 16:00 UTC 上线，限 PS/Xbox/PC）。FC26 标准版 $69.99。内购货币为 FC Points，用于 Football Ultimate Team (FUT)。","services":["FUT 金币（FUT Coins）","FC Points 充值","账号（成品 FUT 账号 / Web App 起步号）","代练（Rivals/Champs 段位、Squad Battles、SBC/Objectives、周赛资格）","Evolution 进化代肝","Web App / Companion App 开包组号服务"],"key_services":["FUT 金币","FC Points 充值","FUT 成品账号","Champs/Rivals 代练"],"intro":"足球模拟与阵容收集并行；Ultimate Team、Career 与 Clubs 是不同进度线，不能把单机阵容当可交易卡。 FC26/FC27、主机/PC/移动版均分开；不因同名球员就认定同一张卡或同一交易池。","cover_url":"assets/covers/ea-sports-fc.jpg","asset_urls":["https://drop-assets.ea.com/images/4qr3ETuzn59vJBTZNudgCK/d7ed583bebef2c12352c75b6e0b1ddc5/fc-27-ultimate-key-art-16x9.jpg","https://drop-assets.ea.com/images/15VqAXZo2fThrwnnfx5cX7/5e8f03989e7dd09e7a150cb0ce784bec/fc-27-ultimate-plus-key-art-16x9.jpg","https://drop-assets.ea.com/images/7yoMZ6xTTBIOiJzyuuaS9l/7df7927425c4bcfda0b1603453f2ec44/EA_FC27_STD_KeyArt_RGB_16-9_3840x2160__1_.jpg","https://s25.q4cdn.com/103200307/files/doc_multimedia/2025/7/1009957747/FC26_SE_Cover_16x9.jpg","https://s25.q4cdn.com/103200307/files/doc_multimedia/2025/7/1009957747/FC26_UE_Preorder2_1x1.jpg"],"official_site":"https://www.ea.com/games/ea-sports-fc/fc-27","events":[{"title":"FC26 Ultimate Edition 封面球星公布：Zlatan Ibrahimović","type":"预热","date":"2025-07-14","end_date":null,"version_type":"FC26 Ultimate Edition","platform":"全平台","estimated":true,"detail":"EA 于 2025-07-16 公告中称 Ibrahimović 于本周早些时候被公布为 FC26 Ultimate Edition 封面球星；官方未给出精确日，日期依据“本周早些时候”推算。","source":"https://news.ea.com/press-releases/press-releases-details/2025/The-Club-Is-Yours-With-EA-SPORTS-FC-26-Jude-Bellingham-and-Jamal-Musiala-Revealed-as-Cover-Stars-of-EA-SPORTS-FCS-Most-Community-Driven-Title/default.aspx"},{"title":"FC26 标准版封面球星 + 首支实机预告：Jude Bellingham & Jamal Musiala","type":"预热","date":"2025-07-16","end_date":null,"version_type":"FC26 Standard Edition","platform":"全平台","estimated":false,"detail":"官方公布 FC26 双封面球星并发布 Reveal Trailer（首次实机演示），预购同步开启。","source":"https://news.ea.com/press-releases/press-releases-details/2025/The-Club-Is-Yours-With-EA-SPORTS-FC-26-Jude-Bellingham-and-Jamal-Musiala-Revealed-as-Cover-Stars-of-EA-SPORTS-FCS-Most-Community-Driven-Title/default.aspx"},{"title":"FC26 Ultimate Edition 抢先体验开始（含 EA Play 10 小时试玩）","type":"上线","date":"2025-09-19","end_date":"2025-09-25","version_type":"FC26 Ultimate Edition","platform":"PS5/PS4/Xbox/PC/Switch/Switch 2/Luna","estimated":false,"detail":"Ultimate Edition 玩家 9 月 19 日提前进入；EA Play 会员同日开放 10 小时抢先试玩。","source":"https://help.ea.com/ko/articles/ea-sports-fc/ea-sports-fc-new-season/"},{"title":"EA SPORTS FC 26 全球正式发售","type":"发售","date":"2025-09-26","end_date":null,"version_type":"FC26 Standard Edition","platform":"PS5/PS4/Xbox Series X|S/Xbox One/PC/Amazon Luna/Switch/Switch 2","estimated":false,"detail":"FC26 全球发售，标准版 $69.99；PS Store 页面显示发售日 2025-09-26。","source":"https://store.playstation.com/en-us/concept/10011898"},{"title":"FC27 封面球星（标准版/终极版）公布：Kylian Mbappé","type":"预热","date":"2026-07-21","end_date":null,"version_type":"FC27 Standard / Ultimate Edition","platform":"全平台","estimated":true,"detail":"EA 2026-07-23 公告称姆巴佩已于本周早些时候被公布为标准版与终极版封面球星；该日期依据官方“本周早些时候”表述推算（约 7 月 20-21 日）。","source":"https://news.ea.com/press-releases/press-releases-details/2026/Kylian-Mbapp-and-Jude-Bellingham-Welcome-You-to-EA-SPORTS-FC-27-Launching-Worldwide-on-September-25/default.aspx"},{"title":"FC27 Ultimate Plus 封面 + 实机 Reveal：Mbappé & Bellingham，预购开启","type":"预热","date":"2026-07-23","end_date":null,"version_type":"FC27 Ultimate Plus Edition","platform":"全平台","estimated":false,"detail":"官方公布 Ultimate Plus Edition 封面（姆巴佩+贝林厄姆）并发布 Reveal Trailer，三版本预购开启；Ultimate Plus 为限时版，售至 2026-08-31。","source":"https://news.ea.com/press-releases/press-releases-details/2026/Kylian-Mbapp-and-Jude-Bellingham-Welcome-You-to-EA-SPORTS-FC-27-Launching-Worldwide-on-September-25/default.aspx"},{"title":"FC27 Web App 上线","type":"上线","date":"2026-09-17","end_date":null,"version_type":"FC27 Web App","platform":"Web","estimated":false,"detail":"EA 官方 Launch Update：FC27 Web App 于 9 月 17 日上线。","source":"https://forums.ea.com/blog/ea-sports-fc-game-info-hub-en/ea-sports-fc%E2%84%A2-27--launch-update/13707911"},{"title":"FC27 抢先体验开始（Ultimate/Ultimate Plus；PC 9/17 23:00 UTC，主机 9/18 区域时间）","type":"上线","date":"2026-09-18","end_date":"2026-09-24","version_type":"FC27 Ultimate / Ultimate Plus Edition","platform":"PS5/PS4/Xbox/PC/Switch/Switch 2","estimated":false,"detail":"PC 端 9 月 17 日 23:00 UTC 解锁，其他平台 9 月 18 日 00:00 区域时间解锁；EA Play Pro 9/17 23:00 UTC 可玩，EA Play 10 小时试玩 9/18 04:00 UTC 开始。最多 7 天抢先体验。","source":"https://forums.ea.com/blog/ea-sports-fc-game-info-hub-en/ea-sports-fc%E2%84%A2-27--launch-update/13707911"},{"title":"FC27 全球正式发售（PC 9/24 23:00 UTC，主机 9/25）","type":"发售","date":"2026-09-25","end_date":null,"version_type":"FC27 Standard Edition","platform":"PS5/PS4/Xbox Series X|S/Xbox One/PC/Switch/Switch 2","estimated":false,"detail":"FC27 全球发售；标准版 $69.99，终极版 $99.99（Steam 国区 ¥248/¥448）。The Grounds 模式仅支持 PS5/Xbox Series X|S/PC/Switch 2。","source":"https://news.ea.com/press-releases/press-releases-details/2026/Kylian-Mbapp-and-Jude-Bellingham-Welcome-You-to-EA-SPORTS-FC-27-Launching-Worldwide-on-September-25/default.aspx"},{"title":"FC27 Season 1：Ones to Watch","type":"赛季","date":"2026-09-17","end_date":"2026-10-22","version_type":"FUT Season 1","platform":"全平台","estimated":false,"detail":"FUT 第一赛季 Ones to Watch 于 2026-09-17 至 2026-10-22 进行，含 Ones to Watch/Destined for Glory/Future Stars 内容。","source":"https://forums.ea.com/blog/ea-sports-fc-game-info-hub-en/ea-sports-fc%E2%84%A2-27--launch-update/13707911"},{"title":"FC27 Season 2（预计 10 月下旬接档）","type":"赛季","date":"2026-10-23","end_date":null,"version_type":"FUT Season 2","platform":"全平台","estimated":true,"detail":"官方仅公布赛季大致路线图，Season 2 确切日期未公布；依据 Season 1 于 2026-10-22 结束、FUT 赛季通常约 5-6 周推算，Season 2 预计 10 月下旬开启。","source":"https://forums.ea.com/blog/ea-sports-fc-game-info-hub-en/ea-sports-fc%E2%84%A2-27--launch-update/13707911"}],"cover_remote":" ","icon":"⚽","platform_pricing":{"note":"价格以美区为准，Steam 国区 ¥248/¥448；内购货币 FC Points。","rows":[{"p":"FC27 标准版（全平台）","price":"$69.99"},{"p":"FC27 终极版 Ultimate","price":"$99.99"},{"p":"FC 27 Lite（PS/Xbox/PC，免费版）","price":"免费"},{"p":"FC26 标准版","price":"$69.99"}]},"phaseboard":{"generated_at":"2026-11-03","game":{"name":"EA SPORTS FC","edition":"FC27","platform":"全平台"},"current_stage_banner":{"season":"FC27 Ultimate Team","week":"赛季周次未核","latest_promo":"Ultimate Scream","promo_status":"表列活动期：10-23 至 11-06","weekly_rhythm":"周赛周五开启","demand":"未核","risk":"未核","action":"下一节点：11-06 UEFA Primetime（社区追踪）；黑五11-27、TOTY 01-21、TOTS 04-23重点关注，评级沿原表。"},"risk_alerts":[{"level":"high","title":"现金交易监控期","human":"官方严查买金与现金交易，封号风险上升","since":"2026-09-25"}],"timeline":[{"id":"fc27-launch","primary_category":"版本·赛季","secondary_category":"发售 / 预购期","title_human":"正式开服 · 第一赛季上线","title_raw":"FC27 Launch · Early Access","start":"2026-09-25T00:00:00+08:00","end":"2026-09-30T23:59:00+08:00","granularity":"season","credibility":"🟢 官方公告","impact_products":["FC Coins","成品账号","代练","FC Points 代充"],"impact_direction":"↑↑","action":"发售首周为全年需求峰值，提前备货球员卡与金币，全渠道排班","source":"EA 官方发售公告","nested":[]},{"id":"fc27-s1","primary_category":"版本·赛季","secondary_category":"赛季开启 / 赛季结算","title_human":"第一赛季","title_raw":"FC27 Season 1","start":"2026-09-17T01:00:00+08:00","end":"2026-10-22T23:59:00+08:00","granularity":"season","credibility":"🟢 官方公告","impact_products":["FC Coins","成品账号"],"impact_direction":"↑","action":"赛季中期需求平稳，按周补货，关注周末波峰","source":"EA 官方赛季路线图","nested":[{"id":"fc27-otw","primary_category":"活动·卡池","secondary_category":"年度大活动","title_human":"新援观察 · 开幕活动","title_raw":"Ones to Watch","start":"2026-09-17T01:00:00+08:00","end":"2026-10-08T23:59:00+08:00","status":"已完成","granularity":"promo","impact_products":["FC Coins","成品账号"],"impact_direction":"↑↑","credibility":"🟢 官方公告","action":"活动已收官，相关动态卡价格回落，停止追高备货","source":"EA 官方活动页"},{"id":"fc27-sbc-mid","primary_category":"活动·卡池","secondary_category":"SBC 与限时任务","title_human":"中期阵容挑战（预计）","title_raw":"Mid-season SBC","start":"2026-10-12T01:00:00+08:00","end":"2026-10-18T23:59:00+08:00","status":"待跟进","granularity":"promo","impact_products":["FC Coins"],"impact_direction":"↑","credibility":"🟠 数据推算","action":"SBC 上线会集中消耗金币，提前 1–2 天小幅备货，等官方确认","source":"依据 FUT 历年中期 SBC 节奏推算","note":"日期为推算，官方未公布，临近需二次核实"}]},{"id":"fc27-s2","primary_category":"版本·赛季","secondary_category":"赛季开启 / 赛季结算","title_human":"第二赛季（预计 10 月下旬接档）","title_raw":"FC27 Season 2","start":"2026-10-23T01:00:00+08:00","end":null,"granularity":"season","credibility":"🟠 数据推算","impact_products":["FC Coins","成品账号","代练"],"impact_direction":"↑↑","action":"新赛季开局为又一需求峰，提前一周备货并制定排班","source":"依据 Season 1 于 10-22 结束、FUT 赛季通常 5–6 周推算","note":"官方仅公布赛季大致路线图，Season 2 确切开启日以官方为准","nested":[]},{"id":"fc27-calendar-01","primary_category":"活动·卡池","secondary_category":"动态卡","title_human":"命运时刻","title_raw":"Destined for Glory","start":"2026-09-25","end":"2026-10-09","granularity":"promo","credibility":"官方确认（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★☆☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"赛季首个动态卡促销，如巴佩/伊萨克/姆贝乌莫等，随真实表现升级。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-02","primary_category":"活动·卡池","secondary_category":"新星卡+升级","title_human":"未来之星·第一波","title_raw":"Future Stars T1","start":"2026-10-09","end":"2026-10-30","granularity":"promo","credibility":"官方确认（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"新星卡，升级于2027-02-03到期；10-17开启PlayStyle+实验室与首轮UEFA星卡。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-03","primary_category":"活动·卡池","secondary_category":"万圣节主题","title_human":"尖叫","title_raw":"Ultimate Scream","start":"2026-10-23","end":"2026-11-06","granularity":"promo","credibility":"官方确认（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"真实位置转换；11-24河狸满月起一周，一项属性升至99+满化学。Token Store延至11-13。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-04","primary_category":"活动·卡池","secondary_category":"欧战主题","title_human":"欧战时光","title_raw":"UEFA Primetime","start":"2026-11-06","end":"2026-11-13","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★☆☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"欧战赛事主题卡，紧随尖叫之后。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-05","primary_category":"活动·卡池","secondary_category":"队长主题","title_human":"队长","title_raw":"Captains","start":"2026-11-13","end":"2026-11-20","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★☆☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"俱乐部领袖/队长强化卡。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-06","primary_category":"活动·卡池","secondary_category":"电竞联动","title_human":"FC Pro Live","title_raw":"FC Pro Live","start":"2026-11-20","end":"2026-11-27","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★☆☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"e-sport联动，卡随职业选手赛果升级。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-07","primary_category":"活动·卡池","secondary_category":"动态卡/黑五","title_human":"黑五·雷霆","title_raw":"Thunderstruck","start":"2026-11-27","end":"2026-12-11","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★★★","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"Black Friday大量开包，动态卡随真实表现变化，赛季首次市场大放量。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-08","primary_category":"活动·卡池","secondary_category":"防守主题","title_human":"坚不可摧","title_raw":"Unbreakables","start":"2026-12-11","end":"2026-12-18","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"防守/硬汉主题卡。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-09","primary_category":"活动·卡池","secondary_category":"节日+位置转换","title_human":"冬季外卡","title_raw":"Winter Wildcards","start":"2026-12-18","end":"2027-01-01","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"假日季促销，位置转换+每日奖励。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-10","primary_category":"活动·卡池","secondary_category":"传奇回顾","title_human":"时光回溯","title_raw":"Time Warp","start":"2027-01-01","end":"2027-01-14","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"新年促销，回溯球星巅峰期版本。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-11","primary_category":"活动·卡池","secondary_category":"年度最佳","title_human":"年度最佳TOTY","title_raw":"Team of the Year","start":"2027-01-21","end":"2027-02-11","granularity":"promo","credibility":"官方确认（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★★★","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"赛季经济顶点：分位置波次放出+两个Icon队+荣誉提名。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-12","primary_category":"活动·卡池","secondary_category":"新星卡","title_human":"未来之星·第二波","title_raw":"Future Stars T2","start":"2027-01-30","end":"2027-02-12","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"新星卡第二波。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-13","primary_category":"活动·卡池","secondary_category":"淘汰赛主题","title_human":"淘汰赛传奇","title_raw":"Knockout Royalty","start":"2027-02-12","end":"2027-02-19","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★☆☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"欧战淘汰赛主题卡。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-14","primary_category":"活动·卡池","secondary_category":"动态卡","title_human":"幻想足球","title_raw":"Fantasy FC","start":"2027-02-19","end":"2027-03-05","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"按联赛个人/球队数据动态调整。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-15","primary_category":"活动·卡池","secondary_category":"庆典","title_human":"FUT生日","title_raw":"FUT Birthday","start":"2027-03-05","end":"2027-03-19","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"周年庆典，花式动作/逆足强化。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-16","primary_category":"活动·卡池","secondary_category":"预热","title_human":"赛季最佳预热","title_raw":"TOTS Warm-Up","start":"2027-04-16","end":"2027-04-23","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"赛季最佳(TOTS)前预热。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-17","primary_category":"活动·卡池","secondary_category":"赛季最佳","title_human":"赛季最佳TOTS","title_raw":"Team of the Season","start":"2027-04-23","end":"2027-05-21","granularity":"promo","credibility":"官方确认（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★★★","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"分联赛陆续放出（英超/德甲/意甲等），5月下旬TOTS Ultimate大集合。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]},{"id":"fc27-calendar-18","primary_category":"活动·卡池","secondary_category":"夏季收尾","title_human":"足球盛典","title_raw":"Greats of the Game","start":"2027-06-18","end":"2027-06-30","granularity":"promo","credibility":"社区追踪（原表标注）","impact_products":["FC Coins"],"impact_direction":"","action":"原表市场等级：★★★☆☆","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","note":"夏季节庆收尾，国际传奇卡。 按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","nested":[]}],"weekly_rhythm":[{"weekday":"周三","event":"TOTW 周最佳阵容更新","category":"活动·卡池","detail":"新一周黑金卡上线，带动球员卡与金币需求"},{"weekday":"周五","event":"FUT Champions 周赛开启","category":"赛事·竞技","detail":"周末排位赛开始，玩家集中冲奖励"},{"weekday":"周日","event":"周赛结束 · 交付高峰","category":"赛事·竞技","detail":"奖励结算前夜下单最多，为每周交付最高峰"}],"glossary":[{"term":"UT / Ultimate Team","human":"卡牌模式：球员卡收藏与交易系统，我们的主战场"},{"term":"FC Coins","human":"游戏内金币，可在转会市场买卖球员卡，核心商品"},{"term":"FC Points","human":"官方付费点券，只能官方渠道充值，我们做代充"},{"term":"SBC","human":"阵容挑战：做任务换卡，大量消耗金币和卡"},{"term":"TOTW","human":"每周最佳阵容卡，每周更新一次"},{"term":"FUT Champions 周赛","human":"每周末排位赛，奖励最好，周末需求波峰"}]},"activity_calendar":{"game":"FC27 Ultimate Team","source":"用户于2026-11-03提供的《FC27活动运营表》活动日历截图","source_note":"按截图转录。官方确认仅代表原表标注，未独立核对EA公告；社区追踪为预测。日期时区未逐项注明，不由表底周五18:00惯例推定具体上线时刻。市场等级为原表评级。","columns":["中文名","英文名","开始日期","结束日期","类型","日期来源","活动简介","市场等级"],"events":[["命运时刻","Destined for Glory","2026-09-25","2026-10-09","动态卡","官方确认","赛季首个动态卡促销，如巴佩/伊萨克/姆贝乌莫等，随真实表现升级。",2],["未来之星·第一波","Future Stars T1","2026-10-09","2026-10-30","新星卡+升级","官方确认","新星卡，升级于2027-02-03到期；10-17开启PlayStyle+实验室与首轮UEFA星卡。",3],["尖叫","Ultimate Scream","2026-10-23","2026-11-06","万圣节主题","官方确认","真实位置转换；11-24河狸满月起一周，一项属性升至99+满化学。Token Store延至11-13。",3],["欧战时光","UEFA Primetime","2026-11-06","2026-11-13","欧战主题","社区追踪","欧战赛事主题卡，紧随尖叫之后。",2],["队长","Captains","2026-11-13","2026-11-20","队长主题","社区追踪","俱乐部领袖/队长强化卡。",2],["FC Pro Live","FC Pro Live","2026-11-20","2026-11-27","电竞联动","社区追踪","e-sport联动，卡随职业选手赛果升级。",2],["黑五·雷霆","Thunderstruck","2026-11-27","2026-12-11","动态卡/黑五","社区追踪","Black Friday大量开包，动态卡随真实表现变化，赛季首次市场大放量。",5],["坚不可摧","Unbreakables","2026-12-11","2026-12-18","防守主题","社区追踪","防守/硬汉主题卡。",3],["冬季外卡","Winter Wildcards","2026-12-18","2027-01-01","节日+位置转换","社区追踪","假日季促销，位置转换+每日奖励。",3],["时光回溯","Time Warp","2027-01-01","2027-01-14","传奇回顾","社区追踪","新年促销，回溯球星巅峰期版本。",3],["年度最佳TOTY","Team of the Year","2027-01-21","2027-02-11","年度最佳","官方确认","赛季经济顶点：分位置波次放出+两个Icon队+荣誉提名。",5],["未来之星·第二波","Future Stars T2","2027-01-30","2027-02-12","新星卡","社区追踪","新星卡第二波。",3],["淘汰赛传奇","Knockout Royalty","2027-02-12","2027-02-19","淘汰赛主题","社区追踪","欧战淘汰赛主题卡。",2],["幻想足球","Fantasy FC","2027-02-19","2027-03-05","动态卡","社区追踪","按联赛个人/球队数据动态调整。",3],["FUT生日","FUT Birthday","2027-03-05","2027-03-19","庆典","社区追踪","周年庆典，花式动作/逆足强化。",3],["赛季最佳预热","TOTS Warm-Up","2027-04-16","2027-04-23","预热","社区追踪","赛季最佳(TOTS)前预热。",3],["赛季最佳TOTS","Team of the Season","2027-04-23","2027-05-21","赛季最佳","官方确认","分联赛陆续放出（英超/德甲/意甲等），5月下旬TOTS Ultimate大集合。",5],["足球盛典","Greats of the Game","2027-06-18","2027-06-30","夏季收尾","社区追踪","夏季节庆收尾，国际传奇卡。",3]]}},
  {"key":"mlb-the-show-26","name_en":"MLB The Show 26","name_cn":"MLB The Show 26（MLB 26）","tier":"S","owner":"吴律","group":"球类","developer":"San Diego Studio","publisher":"Sony Interactive Entertainment","platforms":["PS5","Xbox Series X|S","Nintendo Switch (兼容 Switch 2)","Mobile (MLB The Show Mobile，免费)"],"monetization":"付费买断 + 内购；无 PS4 版。标准版 PS Store 标价 $49.99（调研时页面价，可能为促销价），Digital Deluxe Edition $79.99；同步上线的 MLB The Show Mobile 免费游玩。内购货币 Stubs。","services":["Stubs（游戏货币）","Diamond Dynasty 成品账号","代练（Ranked Seasons、Programs/XP Path、Conquest、Mini Seasons、Team Affinity）","卡包/球员卡收集代肝","WBC 世界棒球经典赛内容代打"],"key_services":["Stubs","Diamond Dynasty 账号","Programs/排位代练"],"intro":"棒球模拟包含 Diamond Dynasty 卡牌阵容、Road to the Show 生涯和 Franchise 球队经营；同名球员不同卡版不能混同。 26与25分开；官方文章确认26有WBC内容、Mini-seasons更新，未核活动奖励不写为当前开放。","cover_url":"assets/covers/mlb-the-show-26.jpg","asset_urls":["https://media.theshow.com/wp-content/uploads/2026/01/27081033/MLBTS26_ANNOUNCE-PINSTRIPES-1024x1024.png","https://media.theshow.com/wp-content/uploads/2026/03/12205858/MLB26-Judge-Walk-Off-16x9-001-BN-1-1024x576.png","https://media.theshow.com/wp-content/uploads/2026/03/12170220/MLBTS26_16x9_PS_XB_NS_4UP_DDE_STE_BEAUTY_SHOT_SOCIAL-21-1024x575.png"],"official_site":"https://theshow.com/","events":[{"title":"封面球星公布：Aaron Judge","type":"预热","date":"2026-01-27","end_date":null,"version_type":"Standard / Digital Deluxe Edition","platform":"全平台","estimated":false,"detail":"官方宣布 Aaron Judge 担任 MLB The Show 26 封面球星（其 2018 年后再度登封面），并预告 2 月 3 日实机预告。","source":"https://theshow.com/news/mlb-the-show-26-reveal-aaron-judge/"},{"title":"实机 Gameplay 预告 + 预购开启","type":"预热","date":"2026-02-03","end_date":null,"version_type":"Standard / Digital Deluxe Edition","platform":"全平台","estimated":false,"detail":"官方实机预告发布；标准版与 Digital Deluxe Edition 于 2 月 3 日 12:00 EST 开启预购。","source":"https://theshow.com/news/mlb-the-show-26-reveal-aaron-judge/"},{"title":"Digital Deluxe Edition 抢先体验开始","type":"上线","date":"2026-03-13","end_date":"2026-03-16","version_type":"Digital Deluxe Edition","platform":"PS5/Xbox Series X|S/Switch","estimated":false,"detail":"Digital Deluxe 玩家提前 4 天进入（美西 3 月 12 日 21:00 PT，即美东 3 月 13 日），含 20,000 Stubs、20 个 The Show Packs 等。","source":"https://theshow.com/news/mlb-the-show-26-early-access/"},{"title":"MLB The Show 26 正式发售（含 Mobile 全球上线）","type":"发售","date":"2026-03-17","end_date":null,"version_type":"Standard Edition","platform":"PS5/Xbox Series X|S/Switch（兼容 Switch 2）/Mobile","estimated":false,"detail":"标准版于美西 3 月 16 日 21:00 PT（3 月 17 日）全面解锁；同日免费手游 MLB The Show Mobile 全球上线。登陆 PS5/Xbox Series X|S/Switch，无 PS4 版。","source":"https://www.playstation.com/en-us/games/mlb-the-show/"},{"title":"Diamond Dynasty：World Baseball Classic 赛事（年度内容）","type":"赛季","date":"2026-03-13","end_date":null,"version_type":"Diamond Dynasty WBC","platform":"全平台","estimated":false,"detail":"WBC 世界棒球经典赛锦标赛回归 Diamond Dynasty，含 20 支国家队、130+ 球员卡及四个球场；赛季内容按每 4 周 XP Path 节奏持续更新。","source":"https://theshow.com/news/mlb-the-show-26-early-access/"}],"cover_remote":" ","icon":"⚾","platform_pricing":{"note":"无 PS4 版；内购货币 Stubs；Mobile 免费。","rows":[{"p":"标准版（PS5/Xbox/Switch）","price":"$49.99"},{"p":"Digital Deluxe 版","price":"$79.99"},{"p":"MLB The Show Mobile","price":"免费"}]}},
  {"key":"college-football-27","name_en":"EA SPORTS College Football 27","name_cn":"College Football 27","tier":"A","owner":"刘峻洋","group":"球类","developer":"EA Tiburon","publisher":"Electronic Arts","platforms":["PS5","Xbox Series X|S","PC (EA app/Steam/Epic，首次)","Mobile（首次）"],"monetization":"付费买断 + 内购。标准版 $69.99（S$99.90），豪华版 $99.99（S$129.90，含 4,600 College Football Points），MVP Bundle $149.99（含 Madden NFL 27 豪华版），Kickoff Bundle $99.99；订阅制 MVP+ Membership 可提前 7 天。内购货币 College Football Points。","services":["CUT 金币/卡包（College Football Ultimate Team）","College Football Points 充值","CUT 成品账号","代练（CUT Champions/H2H、Road to Glory、Dynasty、Road to the CFP）","Team Builder 自定义队打造"],"key_services":["CUT 金币","College Football Points 充值","CUT 账号","Road to Glory/Dynasty 代练"],"intro":"大学橄榄球模拟围绕学校阵容、战术与赛事展开；College Ultimate Team、Dynasty 与个人生涯不能共用一套交易口径。 只使用27对应公告；不把Mobile活动、26卡牌或现实球队排名当成27主机卡牌能力。","cover_url":"assets/covers/college-football-27.jpg","asset_urls":["https://s25.q4cdn.com/103200307/files/doc_multimedia/2026/6/1011152761/EA_CFB27_STD_KeyArt_RGB_9-10_4500x5000_PF@thumbnail.png"],"official_site":"https://www.ea.com/games/college-football/college-football-27","events":[{"title":"封面球星公布：Dante Moore、Malachi Toney、Kewan Lacy","type":"预热","date":"2026-06-02","end_date":null,"version_type":"Standard / Deluxe Edition","platform":"全平台","estimated":false,"detail":"标准版封面为俄勒冈 QB Dante Moore、迈阿密 WR Malachi Toney、Ole Miss RB Kewan Lacy；豪华版含 Colin Simmons、Leonard Moore、Jayden Maiava 与教练 Curt Cignetti。","source":"https://news.ea.com/press-releases/press-releases-details/2026/EA-SPORTS-College-Football-27-Reveals-Cover-Athletes-Celebrating-The-Next-Generation-of-Football-Stars/default.aspx"},{"title":"College Football 27 完整公布（Reveal Trailer）","type":"预热","date":"2026-06-04","end_date":null,"version_type":"College Football 27","platform":"全平台","estimated":false,"detail":"官方在 YouTube（美东 20:00）完整公布 Dynasty Blueprint、Road to Glory 等特性。","source":"https://forums.ea.com/discussions/college-football-27-discussion-en/welcome-to-college-football-27/13457108"},{"title":"MVP+ 7 天抢先体验","type":"上线","date":"2026-07-02","end_date":"2026-07-08","version_type":"MVP+ Membership","platform":"PS5/Xbox Series X|S/PC","estimated":false,"detail":"MVP+ 会员 7 月 2 日提前 7 天进入。","source":"https://forums.ea.com/discussions/college-football-27-discussion-en/welcome-to-college-football-27/13457108"},{"title":"豪华版 3 天抢先体验（Deluxe / MVP Bundle）","type":"上线","date":"2026-07-06","end_date":"2026-07-08","version_type":"Deluxe Edition / MVP Bundle","platform":"PS5/Xbox Series X|S/PC","estimated":false,"detail":"豪华版与 MVP Bundle 于美东 7 月 6 日 14:00 提前 3 天解锁，含抢先 Solo Challenges；7 月 9 日 13:59 后抢先期结束。","source":"https://forums.ea.com/discussions/college-football-27-discussion-en/welcome-to-college-football-27/13457108"},{"title":"College Football 27 全球发售（首次登陆 PC 与手机）","type":"发售","date":"2026-07-09","end_date":null,"version_type":"Standard Edition","platform":"PS5/Xbox Series X|S/PC/Mobile","estimated":false,"detail":"全球发售；136 所 FBS 院校，Dynasty 模式 138 种玩法；首次推出 PC 版与移动版。","source":"https://news.ea.com/press-releases/press-releases-details/2026/EA-SPORTS-College-Football-27-Launches-Worldwide-Bringing-New-Era-of-College-Football-to-Life/default.aspx"}],"cover_remote":" ","icon":"🏈","platform_pricing":{"note":"首次登陆 PC/Mobile；内购 College Football Points；MVP+ 会员可提前 7 天。","rows":[{"p":"标准版（PS5/Xbox/PC/Mobile）","price":"$69.99"},{"p":"豪华版","price":"$99.99"},{"p":"MVP Bundle（含 Madden 27 豪华版）","price":"$149.99"},{"p":"Kickoff Bundle","price":"$99.99"}]}},
  {"key":"college-football-26","name_en":"EA SPORTS College Football 26","name_cn":"EA SPORTS College Football 26（大学橄榄球26）","tier":"A","owner":"吴律","group":"球类","developer":"EA Tiburon (EA SPORTS)","publisher":"Electronic Arts","platforms":["PS5","Xbox Series X|S"],"monetization":"付费买断。标准版 $74.99，含 College Football Points 内购（Ultimate Team）。","services":["CF Ultimate Team 金币（Coins）","College Football Points 充值","CF Ultimate Team 成品账号","Dynasty/Road to Glory 代练"],"key_services":["CFUT 金币","CF Points 充值","CFUT 成品账号"],"intro":"保留26代的大学橄榄球玩法与术语资料，供旧订单和历史内容对照；不把27或Mobile的新机制倒写为26的能力。 此条只作旧版知识与售后定位；是否仍有在线模式、货源与可售服务须核当前官方状态和原业务配置。","cover_url":"assets/covers/college-football-26.jpg","asset_urls":[],"official_site":"https://www.ea.com/games/ea-sports-college-football/college-football-26","events":[{"title":"College Football 26 全球发售","type":"发售","date":"2025-07-10","end_date":null,"version_type":"Standard Edition","platform":"PS5/Xbox Series X|S","estimated":false,"detail":"全球发售；136所FBS院校，Road to Glory 与 Dynasty 模式，Metallica 合作开场音乐。","source":"https://news.ea.com/press-releases/press-releases-details/2025/EA-SPORTS-College-Football-26-Launches-Worldwide-Bringing-Saturday-Gameday-to-Life-Like-Never-Before/default.aspx"},{"title":"CFUT 赛季内容持续运营","type":"赛季","date":"2025-09-15","end_date":null,"version_type":null,"platform":"PS5/Xbox","estimated":false,"detail":"College Football Ultimate Team 全年滚动赛季内容（新卡池/挑战/比赛日）。","source":""}],"icon":"🏈","platform_pricing":{"note":"含 College Football Points 内购（Ultimate Team）。","rows":[{"p":"标准版（PS5/Xbox）","price":"$74.99"}]}},
  {"key":"madden-nfl","name_en":"Madden NFL 26 / Madden NFL 27","name_cn":"Madden NFL 26 与 Madden NFL 27","tier":"A","owner":"张星宇","group":"球类","developer":"EA Tiburon","publisher":"Electronic Arts","platforms":["PS5","Xbox Series X|S","Nintendo Switch 2","PC (EA app/Steam/Epic)","Mobile (Madden 27)","Apple Arcade (Madden 27 Arcade，首次)"],"monetization":"付费买断 + 内购。Madden 27 标准版 $69.99（Steam ¥348），豪华版 $99.99（¥498），MVP Bundle（含 College Football 27 豪华版）$149.99，Kickoff Bundle $99.99；并有订阅制 MVP+ Membership。Madden 26 标准版/豪华版同价位带。内购货币 Madden Points。","services":["MUT 金币（Madden Ultimate Team Coins）","Madden Points 充值","MUT 成品账号","代练（MUT Champions/Solo Battles/H2H、Squad、赛季等级）","Franchise/Superstar 生涯代肝"],"key_services":["MUT 金币","Madden Points 充值","MUT 账号","MUT Champions 代练"],"intro":"NFL橄榄球模拟以战术执行和阵容建设为核心；MUT、Franchise与个人生涯服务不同目标，金币不能被写成全模式通货。 26/27和Mobile分区；官方当前27信息包含Franchise Persona Engine，不能把Mobile促销映射成主机MUT促销。","cover_url":"assets/covers/madden-nfl.jpg","asset_urls":["https://s25.q4cdn.com/103200307/files/doc_multimedia/2026/6/1011157047/EAS_Madden27_DLX_KeyArt_RGB_9-10_4500x5000_PF_1.jpg","https://s25.q4cdn.com/103200307/files/doc_multimedia/2025/6/1009794878/M26_PR_Crops_1.jpg"],"official_site":"https://www.ea.com/games/madden-nfl/madden-nfl-27","events":[{"title":"Madden NFL 26 封面球星公布：Saquon Barkley","type":"预热","date":"2025-06-02","end_date":null,"version_type":"Madden 26 Standard / Deluxe Edition","platform":"全平台","estimated":false,"detail":"官方宣布 Saquon Barkley 为 Madden 26 双版本封面球星；MVP Bundle 预购同步开放。","source":"https://news.ea.com/press-releases/press-releases-details/2025/Super-Bowl-Champion-Saquon-Barkley-Is-the-EA-SPORTS-Madden-NFL-26-Cover-Star/default.aspx"},{"title":"Madden NFL 26 完整公布（Reveal Trailer）","type":"预热","date":"2025-06-04","end_date":null,"version_type":"Madden 26","platform":"全平台","estimated":false,"detail":"官方公布 QB DNA / Coach DNA 等新特性与实机预告。","source":"https://news.ea.com/press-releases/press-releases-details/2025/Real-NFL-Data-Powers-EA-SPORTS-Madden-NFL-26-to-New-Heights-Featuring-All-New-QB-DNA-and-Coach-DNA/default.aspx"},{"title":"Madden NFL 26 豪华版抢先体验（含 EA Play 10 小时试玩）","type":"上线","date":"2025-08-11","end_date":"2025-08-13","version_type":"Madden 26 Deluxe Edition","platform":"PS5/Xbox Series X|S/Switch 2/PC","estimated":false,"detail":"豪华版提前 3 天进入；EA Play 会员 8 月 11 日开放 10 小时试玩。","source":"https://news.ea.com/press-releases/press-releases-details/2025/Real-NFL-Data-Powers-EA-SPORTS-Madden-NFL-26-to-New-Heights-Featuring-All-New-QB-DNA-and-Coach-DNA/default.aspx"},{"title":"Madden NFL 26 全球发售","type":"发售","date":"2025-08-14","end_date":null,"version_type":"Madden 26 Standard Edition","platform":"PS5/Xbox Series X|S/Switch 2/PC","estimated":false,"detail":"Madden NFL 26 登陆 PS5/Xbox Series X|S/Switch 2/PC（EA app/Steam/Epic）。","source":"https://store.steampowered.com/app/3230400/EA_SPORTS_Madden_NFL_26/"},{"title":"Madden NFL 27 封面球星公布：Caleb Williams","type":"预热","date":"2026-06-03","end_date":null,"version_type":"Madden 27 Standard / Deluxe Edition","platform":"全平台","estimated":false,"detail":"官方宣布芝加哥熊 QB Caleb Williams 为 Madden 27 封面球星（熊队史第一人），标准版与豪华版双封面。","source":"https://news.ea.com/press-releases/press-releases-details/2026/Caleb-Williams-Named-EA-SPORTS-Madden-NFL-27-Cover-Athlete/default.aspx"},{"title":"Madden NFL 27 完整公布（Reveal Trailer）","type":"预热","date":"2026-06-04","end_date":null,"version_type":"Madden 27","platform":"全平台","estimated":false,"detail":"官方在 YouTube 完整公布 Persona Engine、G.O.A.T. Career 等新特性。","source":"https://forums.ea.com/discussions/madden-nfl-27-general-discussion-en/welcome-to-madden-nfl-27/13457095"},{"title":"Madden NFL 27 MVP+ 7 天抢先体验（含 EA Play 10 小时试玩）","type":"上线","date":"2026-08-06","end_date":"2026-08-12","version_type":"MVP+ Membership","platform":"PS5/Xbox Series X|S/Switch 2/PC","estimated":false,"detail":"MVP+ 会员 8 月 6 日提前 7 天进入；EA Play 10 小时试玩同日开始。","source":"https://forums.ea.com/discussions/madden-nfl-27-general-discussion-en/welcome-to-madden-nfl-27/13457095"},{"title":"Madden NFL 27 豪华版 3 天抢先体验（含 EA Play Pro）","type":"上线","date":"2026-08-10","end_date":"2026-08-12","version_type":"Madden 27 Deluxe Edition / MVP Bundle","platform":"PS5/Xbox Series X|S/Switch 2/PC","estimated":false,"detail":"豪华版与 MVP Bundle 提前 3 天进入（美东 8 月 10 日 14:00）；EA Play Pro 同日可玩。","source":"https://store.steampowered.com/app/4681420/"},{"title":"Madden NFL 27 全球发售（首次登陆 Apple Arcade）","type":"发售","date":"2026-08-13","end_date":null,"version_type":"Madden 27 Standard Edition","platform":"PS5/Xbox Series X|S/Switch 2/PC/Mobile/Apple Arcade","estimated":false,"detail":"Madden 27 全球发售，首次登陆移动端与 Apple Arcade（Arcade Edition 含 Franchise/Quick Play）；Steam 国区显示 8 月 14 日（区域解锁差异）。","source":"https://news.ea.com/press-releases/press-releases-details/2026/Its-Your-League-EA-SPORTS-Madden-NFL-27-Launches-Worldwide-Giving-Players-More-Control-Than-Ever-Before/default.aspx"}],"cover_remote":" ","icon":"🏈","platform_pricing":{"note":"Steam ¥348/¥498；内购 Madden Points；Madden 26 同价位带。","rows":[{"p":"Madden 27 标准版（主机/PC）","price":"$69.99"},{"p":"Madden 27 豪华版","price":"$99.99"},{"p":"MVP Bundle（含 College Football 27 豪华版）","price":"$149.99"},{"p":"Kickoff Bundle","price":"$99.99"},{"p":"Madden 27 Mobile","price":"免费"},{"p":"Apple Arcade（Madden 27 Arcade）","price":"订阅"}]}},
  {"key":"nba-2k","name_en":"NBA 2K26 / NBA 2K27","name_cn":"NBA 2K26 与 NBA 2K27","tier":"B","owner":"杜浩哲","group":"球类","developer":"Visual Concepts","publisher":"2K","platforms":["PS5","Xbox Series X|S","Nintendo Switch 2","PC (Steam)","PS4 (仅 2K26)","Xbox One (仅 2K26)","Nintendo Switch (仅 2K26)"],"monetization":"付费买断 + 重度内购。NBA 2K27 标准版 $69.99、豪华版 $99.99（Caitlin Clark，含 100,000 VC）、Ultra 限时版 $149.99（Derrick Rose，售至 2026-09-06）；仅登陆本世代平台。NBA 2K26 标准版 $69.99（Switch $59.99）、Superstar $99.99、Leave No Doubt $149.99。内购货币 VC，MyTEAM 卡牌经济。","services":["MT 币（MyTEAM Coins）","VC 充值","MyTEAM/MyCAREER 成品账号","代练（MyCAREER 99 OVR、徽章 Badges 代肝、MyTEAM Unlimited/Limited/Triple Threat、赛季等级）","球员卡/卡包服务"],"key_services":["MT 币","VC 充值","99 OVR/徽章代练","MyTEAM 账号"],"intro":"篮球模拟把 MyTEAM 卡牌收集、MyCAREER 自建球员与 MyNBA 球队经营分开；MT、VC与球员卡并非同一种资产。 2K26、2K27、Mobile不混写；卡版、主机代际与平台必须明确。","cover_url":"assets/covers/nba-2k.jpg","asset_urls":["https://cdn.prgloo.com/media/f0891cd8f5c240f7ada01d52904a5016.jpg?width=442&height=663","https://assets.2k.com/1a6ngf98576c/1oHh8RVvqHg33rW7S7BwH5/50c3ff935064c87b009e800d4a87e2da/NBA27-DELUXE-COVER_ATHLETE_RESIZING_NBA_ONLY_SENDS_ALL_MODULES-NA-STATIC-ENUS-NO_RATING-AGN-748x896-FINAL-300w__1_.png"],"official_site":"https://nba.2k.com/2k27/","events":[{"title":"NBA 2K26 封面球星公布：Shai Gilgeous-Alexander / Angel Reese / Carmelo Anthony","type":"预热","date":"2025-07-09","end_date":null,"version_type":"Standard/WNBA/Superstar/Leave No Doubt Edition","platform":"全平台","estimated":false,"detail":"标准版 SGA，WNBA 版 Angel Reese（GameStop 美版实体独占），Superstar 版 Carmelo Anthony，三人共享 Leave No Doubt 版封面。","source":"https://www.take2games.com/ir/news/nbar-2k26-unveils-2025-mvp-and-finals-mvp-shai-gilgeous"},{"title":"NBA 2K26 抢先体验开始","type":"上线","date":"2025-08-29","end_date":"2025-09-04","version_type":"Superstar / Leave No Doubt Edition","platform":"PS5/Xbox Series X|S/PC","estimated":false,"detail":"Superstar 与 Leave No Doubt 版玩家于 8 月 29 日 09:00 PT 提前一周进入。","source":"https://nba.2k.com/2k26/faq/"},{"title":"NBA 2K26 全球发售","type":"发售","date":"2025-09-05","end_date":null,"version_type":"Standard Edition","platform":"PS5/PS4/Xbox Series X|S/Xbox One/PC/Switch/Switch 2","estimated":false,"detail":"NBA 2K26 登陆 PS5/PS4/Xbox/PC/Switch/Switch 2，Switch 2 首次获得本世代特性版本。","source":"https://nba.2k.com/2k26/faq/"},{"title":"NBA 2K27 封面球星公布：Wembanyama / Caitlin Clark / Derrick Rose","type":"预热","date":"2026-07-22","end_date":null,"version_type":"Standard/Deluxe/Ultra Edition","platform":"全平台","estimated":false,"detail":"标准版 Wembanyama、豪华版 Caitlin Clark（首位独占全球封面的 WNBA 球员）、限时 Ultra 版 Derrick Rose；预购同步开启。","source":"https://newsroom.2k.com/news/nbar-2k27-cover-athletes-revealed-victor-wembanyama-caitlin-clark-and-derrick-rose"},{"title":"NBA 2K27 实机 Gameplay 预告","type":"预热","date":"2026-07-28","end_date":null,"version_type":"NBA 2K27","platform":"全平台","estimated":false,"detail":"官方于 7 月 28 日发布首支实机玩法预告。","source":"https://newsroom.2k.com/news/nbar-2k27-cover-athletes-revealed-victor-wembanyama-caitlin-clark-and-derrick-rose"},{"title":"NBA 2K27 抢先体验开始","type":"上线","date":"2026-08-28","end_date":"2026-09-03","version_type":"Deluxe / Ultra Edition","platform":"PS5/Xbox Series X|S/PC","estimated":false,"detail":"豪华版与 Ultra 版玩家于 8 月 28 日 09:00 PT 提前进入（最多一周）。","source":"https://newsroom.2k.com/news/nbar-2k27-cover-athletes-revealed-victor-wembanyama-caitlin-clark-and-derrick-rose"},{"title":"NBA 2K27 全球发售","type":"发售","date":"2026-09-04","end_date":null,"version_type":"Standard Edition","platform":"PS5/Xbox Series X|S/PC (Steam)/Switch 2","estimated":false,"detail":"NBA 2K27 仅登陆本世代平台（PS5/Xbox Series X|S/PC/Switch 2），无 PS4/Xbox One/Switch 版。","source":"https://nba.2k.com/2k27/overview/"}],"cover_remote":" ","icon":"🏀","platform_pricing":{"note":"2K27 仅登本世代平台；2K26 Switch 版 $59.99；内购货币 VC。","rows":[{"p":"NBA 2K27 标准版","price":"$69.99"},{"p":"NBA 2K27 豪华版","price":"$99.99"},{"p":"NBA 2K27 Ultra 限时版","price":"$149.99"},{"p":"NBA 2K26 标准版","price":"$69.99"}]}},
  {"key":"aion2","name_en":"AION 2","name_cn":"永恒之塔2","tier":"S","owner":"陈超","group":"RPG","developer":"NC (NCSOFT)","publisher":"NC (NCSOFT)","platforms":["PC (Steam)","PC (NC PURPLE Launcher)"],"monetization":"全球版 2026-10-05 起免费游玩(F2P)+商城内购；抢先体验需购买 Founder's Pack：Standard $24.99 / Deluxe $49.99 / Ultimate $99.99，均含30天 Special Quai 会员。会员订阅约 $15/月，解锁拍卖行(Market)、个人交易、Quna兑换、远程仓库等。","services":["Kinah(基纳金币)","天/魔族账号","代练","装备道具","Quna 充值","会员订阅"],"key_services":"Kinah 金币、阵营账号、会员/充值","intro":"NCSOFT的MMORPG以角色养成、副本协作与阵营世界为核心；国际服与各地区进度需分开，旧AION职业机制不可直接沿用。 Global与韩台服补丁、技能名称与数值不同；旧深度攻略保留作参考，不宣称本周最优。","cover_url":"assets/covers/aion2.jpg","asset_urls":["https://store.steampowered.com/app/3393110/AION_2/","https://purple.plaync.com/game/aion2global"],"official_site":"https://aion2.plaync.com/en-us/","events":[{"title":"韩国/台湾上线","type":"上线","date":"2025-11-19","end_date":null,"version_type":"正式版","platform":"韩国/台湾（锁区）","estimated":false,"detail":"已运营，区域锁定。","source":"https://aion2hub.com/guides/aion-2-download"},{"title":"Founder's Pack 开售","type":"预热","date":"2026-07-22","end_date":null,"version_type":"Standard/Deluxe/Ultimate","platform":"Steam/PURPLE","estimated":false,"detail":"7/22 16:00 UTC 开售；每账号限1包、平台锁定；9/16 修订公告确认每档含30天会员。","source":"https://aion2hub.com/news/aion-2-founders-packs-on-sale"},{"title":"Launch Scale Test 压力测试","type":"预热","date":"2026-09-17","end_date":"2026-09-18","version_type":"免费测试（删档）","platform":"Steam(独立app 4972320)/PURPLE","estimated":false,"detail":"免费无需资格；测试结束全部进度删除，不继承到抢先/正式版。","source":"https://aion2.plaync.com/en-us/board/notice/view?articleId=6aaa92d0a279104f7d9d5c5c"},{"title":"Founder's Pack 抢先体验（5天）","type":"上线","date":"2026-09-30","end_date":"2026-10-04","version_type":"Early Access（付费包）","platform":"Steam/PURPLE","estimated":false,"detail":"Advanced access 9/30 起共5天，全平台同步；5个无区域锁定服务器（NA West/East、South America、Central Europe、Japan）。","source":"https://aion2hub.com/news/aion-2-october-5-global-launch-date","focus_open":true,"focus":"<div class=\"gf-h\">为什么这是2026下半年最核心的“淘金期”<\/div><ul><li>5天抢先体验窗口（9/30–10/4）内，首批硬核/氪金/工作室玩家因礼包获30天会员，<b>全员具备完整交易权限<\/b>，形成高价值封闭经济圈。<\/li><li>10/5大部队（白嫖玩家）进驻前，Kina需求将达到顶峰 → MMOEXP 应<b>9/30当天立即上架 Kinah 板块<\/b>，抢占&#34;Buy Aion 2 Kinah&#34;的谷歌SEO头把交椅。<\/li><\/ul><div class=\"gf-h\">创始人礼包三档速览<\/div><ul><li><span class=\"gf-price\">Standard $24.99<\/span>：5天抢先 + 30天会员（解锁市场交易的门槛）+ 专属称号 + 基础补给箱 → 核心刚需。<\/li><li><span class=\"gf-price\">Deluxe $49.99<\/span>：标准全部 + 升腾守护者防具 + Eternal Sun 特效武器皮肤 → 颜值党/工作室团长首选。<\/li><li><span class=\"gf-price\">Ultimate $99.99<\/span>：豪华全部 + 月光咏叹调防具 + 黑龙宠物 + 炽烈之阳翅膀；宠物有高价值<b>自动拾取<\/b>，极大提升前期刷怪刷金效率。<\/li><\/ul><div class=\"gf-h\">MMOEXP 立刻做的 3 件事<\/div><ul><li>建好 aion-2-kinah 与 aion-2-power-leveling 页面并完成收录（9/30前）。<\/li><li>推出针对 Founder's Pack 用户的&#34;5天EA代练套餐&#34;（10/5前到指定等级/阵营声望）+ 开服追赶套餐。<\/li><li>收货/出货渠道分清 Advanced Access 与 10/5 新服，<b>避免跨服交易暴雷<\/b>；同时准备礼包代购 + Quna 海外代充业务。<\/li><\/ul><div class=\"gf-h\">可顺带深耕的流量<\/div><ul><li>撰写《Aion 2 Founder's Pack Guide: Standard vs Deluxe vs Ultimate》评测/性价比文，内嵌Kina购买引导外链，吃足&#34;买哪个版&#34;&#34;皮肤是否绑定&#34;的争议搜索量。<\/li><\/ul>","trade_open":true,"trade":"<div class=\"gf-h\">💰 5天EA窗口 = 金币生意最锋利的一段<\/div><ul><li><b>全员交易权限开局<\/b>：买创始人包必得30天会员，而会员是解锁游戏内<b>基纳(Kinah)兑换与市场交易<\/b>的唯一门槛 → EA期5天经济圈直接闭环，是Kinah最早也最贵的阶段。<\/li><li><b>封闭高价值盘<\/b>：10/5白嫖大部队进场前，只有付费硬核/工作室在玩，缺口大、溢价高；EA服与外服物价可能分化，<b>务必分服报价<\/b>，防跨服倒卖暴雷。<\/li><li><b>立刻动作<\/b>：9/30当天上架 aion-2-kinah 板块并抢SEO头位；推&#34;5天EA代练套餐&#34;（承诺10/5前满级/冲声望）；备好 Quna 海外代充与礼包代购渠道。<\/li><\/ul><div class=\"gf-h\">🧾 交易玩法要盯三件事<\/div><ul><li>EA服（5个无锁区服）10/5后会不会与新服物价鸿沟 → 决定跨服倒货策略。<\/li><li>官方是否锁定EA角色交易/绑定 → 决定账号能否变现。<\/li><li>NC对市场交易的抽成/佣金比例 → 直接算Kinah盘子毛利率。<\/li><\/ul>"},{"title":"全球免费上线","type":"上线","date":"2026-10-05","end_date":null,"version_type":"F2P 正式版","platform":"Steam/PURPLE","estimated":false,"detail":"gamescom ONL 2026-08-25 全球发售日预告确认，周一全球 F2P 上线；8大职业。","source":"https://www.rpgsite.net/news/21195-aion-2-full-launch-date-confirmed-on-october-5","trade_open":true,"trade":"<div class=\"gf-h\">💰 10/5 全球公测 = 交易全面放量的起爆点<\/div><ul><li><b>大盘冲量日<\/b>：F2P白嫖大部队进场，玩家基数暴涨 → 金币(Kinah)与道具需求、代练量同步冲到全年峰值；这一天开始是MMOEXP<b>源源不断的现金奶牛<\/b>。<\/li><li><b>EA服与新服并轨<\/b>：9/30抢先体验玩家带进度进入全球服，两边物价会快速拉平——EA期囤的货、控的价要看准放量节点出货。<\/li><li><b>立刻动作<\/b>：aion-2-kinah / aion-2-power-leveling 页面全量上线并盯排名；上新服整号代练、材料/装备道具交易服务；监控Open的拍卖行与玩家市场价、及时调价。<\/li><\/ul><div class=\"gf-h\">🧾 交易玩法要盯的转化点<\/div><ul><li>正式服的市场交易是否延续会员门槛、抽成比例 → 确定长期Kinah供给结构。<\/li><li>世界BOSS、副本产量与掉落值钱道具名称 → 决定具体卖哪些货、定价基准。<\/li><li>各区F2P物价差异与跨服套利空间（若开转服） → 是GM做接盘价差的命门。<\/li><\/ul>","note":"🔎 抢先体验角色是否保留：官方尚未明确抢先体验角色/进度是否继承至正式上线（行业惯例为保留，NC仅承诺未来提供转服服务）；在官方公告前保持不确定标注，禁止断言。"}],"cover_remote":" ","icon":"🧝","platform_pricing":{"note":"本体免费，Quna 为付费货币；会员解锁拍卖行/交易/兑换。","rows":[{"p":"Steam / NC PURPLE（本体）","price":"免费"},{"p":"Special Quai 会员","price":"$15/月"},{"p":"Founder's Pack Standard","price":"$24.99"},{"p":"Founder's Pack Deluxe","price":"$49.99"},{"p":"Founder's Pack Ultimate","price":"$99.99"}]}},
  {"key":"diablo4","name_en":"Diablo IV","name_cn":"暗黑破坏神4","tier":"S","owner":"陈超","group":"RPG","developer":"Blizzard Entertainment","publisher":"Blizzard Entertainment","platforms":["PC (Battle.net/Steam)","PS5","PS4","Xbox Series X|S","Xbox One","Nintendo Switch 2"],"monetization":"买断制。基础版 $69.99；资料片《Vessel of Hatred》《Lord of Hatred》需另行购买。BlizzCon 2026 官方确认 Lord of Hatred 为最后一部资料片，后续仅赛季更新；暴雪重心转向 Diablo V（2029年春）。","services":["游戏金币(Gold)","赛季/永恒账号","代练(等级/赛季旅程/巅峰)","装备(暗金/神话暗金/符文)","副本/世界Boss带打"],"key_services":"赛季账号、装备与暗金、赛季旅程/巅峰代练","intro":"刷装ARPG通过技能、装备和终局挑战形成循环；Lord of Hatred资料片带来Paladin与Warlock，不能继续只列旧六职业。 本体、Vessel of Hatred、Lord of Hatred及赛季权限分开；职业强度须按具体补丁复核。","cover_url":"assets/covers/diablo4.jpg","asset_urls":["https://news.blizzard.com/en-us/article/24295394/celebrate-30-years-of-diablo-in-season-of-hell-s-legacy","https://bnetcmsus-a.akamaihd.net/cms/page_media/k6/K6UKO2T3G8T51776877478094.png"],"official_site":"https://diablo4.blizzard.com/","events":[{"title":"Diablo IV 正式发售","type":"发售","date":"2023-06-06","end_date":null,"version_type":"标准版/豪华版/终极版","platform":"PC/PS/Xbox","estimated":false,"detail":"豪华/终极版提前至 2023-06-02 解锁。","source":"https://news.blizzard.com/en-us/diablo4"},{"title":"资料片 Vessel of Hatred（憎恨之躯）","type":"扩展","date":"2024-10-08","end_date":null,"version_type":"付费资料片","platform":"全平台","estimated":false,"detail":"首个资料片，新增佣兵系统与纳汉图区域。","source":"https://diablo4.blizzard.com/"},{"title":"第12赛季 Season of Slaughter","type":"赛季","date":"2026-03-11","end_date":"2026-04-27","version_type":"赛季","platform":"全平台","estimated":false,"detail":"较短赛季；圣骑士可免费试玩至25级。","source":"https://us.forums.blizzard.com/en/d4/t/new-season-im-lost/244448/2"},{"title":"资料片 Lord of Hatred（憎恨之王）","type":"扩展","date":"2026-04-28","end_date":null,"version_type":"付费资料片","platform":"全平台","estimated":false,"detail":"美西 4/27 16:00 PDT 起全球滚动上线（北京 4/28 07:00）；新职业 Warlock 与 Paladin、Skovos 区域、等级上限提至70。官方确认为 D4 最后一部资料片。","source":"https://news.blizzard.com/en-us/article/24267729/prepare-for-the-reckoning-lord-of-hatred-draws-near"},{"title":"第13赛季 Season of Reckoning（清算）","type":"赛季","date":"2026-04-28","end_date":"2026-06-24","version_type":"赛季","platform":"全平台","estimated":false,"detail":"与资料片同步（北京 4/28 07:30）。","source":"https://d4.blizzard.cn/news/24267729/index.html"},{"title":"第14赛季 Season of Death Awakening","type":"赛季","date":"2026-06-24","end_date":"2026-09-16","version_type":"赛季","platform":"全平台","estimated":false,"detail":"新职业 Warlock 相关内容。","source":"https://news.blizzard.com/en-us/feed/diablo-4"},{"title":"第15赛季 Season of Hell's Legacy（地狱遗赠，当前赛季）","type":"赛季","date":"2026-09-13","end_date":null,"version_type":"赛季","platform":"全平台","estimated":false,"detail":"美西 9/15 09:30 PT 开始滚动，9/16 完成赛季更替；暗黑30周年主题，三魔神回响与经典暗金。S14角色/战争计划于9/16并入永恒模式。","source":"https://news.blizzard.com/en-us/article/24295394/celebrate-30-years-of-diablo-in-season-of-hell-s-legacy"},{"title":"第15赛季预计结束","type":"赛季","date":"2026-12-16","end_date":null,"version_type":"赛季","platform":"全平台","estimated":true,"detail":"官方未公布结束日；按约3个月常规赛季节奏估算，禁止视为确定日期。","source":"https://diablo4.blizzard.com/en-us/upcoming"},{"title":"Age of Hatred Collection 登陆 Switch 2","type":"平台","date":"2026-09-15","end_date":null,"version_type":"合集（本体+两资料片）","platform":"Nintendo Switch 2","estimated":false,"detail":"含基础游戏、Vessel of Hatred、Lord of Hatred。","source":"https://news.blizzard.com/en-us/article/24301509/"},{"title":"Amazon（亚马逊）新职业包","type":"扩展","date":"2027-03-31","end_date":null,"version_type":"职业包","platform":"全平台","estimated":true,"detail":"官方在 BlizzCon 2026 确认 2027 年上半年上线；具体日期未公布，日期为估算。","source":"https://news.blizzard.com/en-us/article/24301509/"},{"title":"重置机制说明","type":"删档","date":"2026-09-16","end_date":null,"version_type":null,"platform":"全平台","estimated":false,"detail":"每个赛季需新建（或用 Rebirth 重生）赛季角色从1级开始；赛季结束角色不删除，全部并入永恒国度，物品邮件/储藏箱保留。非永久删档，仅赛季进度与经济重置。","source":"https://news.blizzard.com/en-us/article/24295394/"}],"cover_remote":" ","icon":"😈","platform_pricing":{"note":"两部资料片需另购；Lord of Hatred 为最后资料片，后续仅赛季更新。","rows":[{"p":"基础版（PC/PS/Xbox/Switch 2）","price":"$69.99"},{"p":"资料片 Vessel of Hatred","price":"另购"},{"p":"资料片 Lord of Hatred","price":"另购"}]}},
  {"key":"poe2","name_en":"Path of Exile 2","name_cn":"流放之路2","tier":"S","owner":"陈超","group":"RPG","developer":"Grinding Gear Games","publisher":"Grinding Gear Games / Tencent(CN)","platforms":["PC","Steam","Epic Games Store","PS5","Xbox Series X|S"],"monetization":"抢先体验期付费（EA 入场包约 $29.99 起）；2026-12-11 1.0 正式版起永久免费(F2P)，靠商城外观/仓库页盈利。","services":["通货/货币(Divine/Exalted等)","账号","装备(传奇/暗金)","代练/剧情与终局带打","赛季开荒陪玩"],"key_services":"通货交易、赛季账号、装备","intro":"GGG刷装ARPG通过技能宝石与装备构筑成长；官方已公告1.0于12月11日推出，未来Duelist不能当作当前已开放职业。 PoE1与PoE2完全分开；商店完整规划的十二职业不等于当前全部可玩。Duelist为1.0公告内容。","cover_url":"assets/covers/poe2.jpg","asset_urls":["https://web.poecdn.com/public/news/2026-08-31/ForbiddenRitesLoginScreen.png","https://www.pathofexile.com/forum/view-thread/3999509"],"official_site":"https://www.pathofexile2.com/","events":[{"title":"Path of Exile 2 抢先体验上线","type":"上线","date":"2024-12-06","end_date":null,"version_type":"Early Access（付费）","platform":"PC/Steam/Epic","estimated":false,"detail":"0.1 抢先体验开启。","source":"https://www.pathofexile2.com/"},{"title":"0.2 Dawn of the Hunt 联赛","type":"赛季","date":"2025-04-05","end_date":null,"version_type":"EA临时联赛","platform":"全平台","estimated":false,"detail":"首个EA大型联赛。","source":"https://www.pathofexile.com/forum/view-forum/2211"},{"title":"0.3 The Third Edict 联赛","type":"赛季","date":"2025-08-27","end_date":null,"version_type":"EA临时联赛","platform":"全平台","estimated":false,"detail":"","source":"https://www.pathofexile.com/forum/view-forum/2211"},{"title":"0.4","type":"赛季","date":"2026-03-05","end_date":null,"version_type":"EA临时联赛","platform":"全平台","estimated":true,"detail":"0.4 版本约于2026年3月上线（具体日期以官方为准，标注估算）。","source":"https://www.pathofexile.com/forum/view-forum/2211"},{"title":"0.5 Return of the Ancients / Runes of Aldur 联赛","type":"赛季","date":"2026-05-29","end_date":"2026-12-11","version_type":"EA临时联赛","platform":"全平台","estimated":false,"detail":"Runes of Aldur 为1.0前最后一个主要内容联赛，持续到1.0。","source":"https://www.pathofexile.com/forum/view-forum/2211"},{"title":"0.5.5 Forbidden Rites 事件联赛（当前）","type":"赛季","date":"2026-09-04","end_date":"2026-12-11","version_type":"EA事件联赛","platform":"全平台","estimated":false,"detail":"9/4 13:00 PDT 开启，全新经济与挑战；持续至1.0，与 Runes of Aldur 同时结束。","source":"https://www.pathofexile.com/forum/view-thread/4000430/filter-account-type/staff"},{"title":"ExileCon 2026","type":"预热","date":"2026-11-07","end_date":"2026-11-08","version_type":"线下展会","platform":"Auckland, New Zealand (Aotea Centre)","estimated":false,"detail":"第三届 ExileCon，GGG 20周年；含 PoE1/PoE2 竞速决赛与重大发布，Twitch/YouTube 直播。","source":"https://www.pathofexile.com/"},{"title":"1.0 正式版发布并转免费","type":"正式版","date":"2026-12-11","end_date":null,"version_type":"1.0 正式版（F2P）","platform":"PC/Steam/Epic/PS5/Xbox","estimated":false,"detail":"PST 12/11 上线；新增 Duelist（剑盾）职业与最后两章战役，完整剧情，永久免费。","source":"https://www.pathofexile.com/forum/view-thread/3999509"},{"title":"联赛重置机制","type":"删档","date":"2026-09-04","end_date":null,"version_type":null,"platform":"全平台","estimated":false,"detail":"每个新联赛开放全新经济，需建新角色；旧联赛角色不删除，联赛结束后并入 Standard 永久区。","source":"https://www.pathofexile.com/forum/view-thread/4000430/filter-account-type/staff"}],"cover_remote":" ","icon":"🟣","platform_pricing":{"note":"2026-12-11 起 1.0 永久免费，靠商城外观/仓库页盈利。","rows":[{"p":"抢先体验入场包（当前）","price":"$29.99 起"},{"p":"1.0 正式版（12/11，全平台）","price":"免费"}]}},
  {"key":"dark-and-darker","name_en":"Dark and Darker","name_cn":"越来越黑","tier":"A","owner":"耿毅迪","group":"RPG","developer":"IRONMACE","publisher":"IRONMACE (Blacksmith launcher)","platforms":["PC (Steam)","PC (Blacksmith Launcher)"],"monetization":"2024-06 起基础游戏免费(F2P)；可选付费 DLC『Legendary Status』($29.99，解锁 High-Roller 副本/额外角色栏/共享仓库/市场等)，赛季包另售。仍处于抢先体验(EA)。","services":["金币(Gold)","装备/Artifact","账号(Legendary)","代练(冒险等级Adventure Rank)","代肝材料"],"key_services":"装备/神器、金币、冒险等级代练","intro":"第一人称地牢撤离冒险把PvE、遭遇战和带出战利品结合；角色职业与装备配置影响组队职责，成功撤离才形成有效收获。 免费与Legendary资格、Normal与High-Roller的功能不同；补丁会改技能，旧数值不能当当前事实。","cover_url":"assets/covers/dark-and-darker.jpg","asset_urls":["https://front.darkanddarker.com/media_8.webp","https://www.darkanddarker.com/news/215"],"official_site":"https://www.darkanddarker.com/","events":[{"title":"Early Access 抢先体验上线","type":"上线","date":"2023-08-07","end_date":null,"version_type":"Early Access（原买断）","platform":"PC","estimated":false,"detail":"后于2024年6月转为免费。","source":"https://www.darkanddarker.com/"},{"title":"EA Season 9 Face the Inferno","type":"赛季","date":"2026-04-28","end_date":"2026-07-17","version_type":"EA赛季","platform":"PC","estimated":false,"detail":"Inferno 区域重做。","source":"https://gamexjp.com/games/2506/"},{"title":"EA Season 10（当前赛季）","type":"赛季","date":"2026-07-17","end_date":"2026-10-09","version_type":"EA赛季","platform":"PC","estimated":false,"detail":"7/17 开启，所有等级/物品/仓库/代币/业力全部重置；新增近40个技能法术、新Artifacts、近战弹反；Hotfix #126 升级 UE5.8 并开启赛季末活动。","source":"https://darkanddarker.com/news/204"},{"title":"EA Season 10 结束","type":"赛季","date":"2026-10-09","end_date":null,"version_type":"EA赛季","platform":"PC","estimated":false,"detail":"2026-10-09 03:00 UTC 结束；9/30–10/6 开放无损失 Non-Season Arena。","source":"https://consolepcgaming.com/dark-and-darker-hotfix-126-starts-tavern-volksfest-and-season-10s-end-event/"},{"title":"EA Season 11（预计）","type":"赛季","date":"2026-10-09","end_date":null,"version_type":"EA赛季","platform":"PC","estimated":true,"detail":"官方未公布S11具体开始日期；按S10结束(10/9)后衔接估算，日期为估算。","source":"https://www.darkanddarker.com/news/all"},{"title":"赛季删档机制","type":"删档","date":"2026-07-17","end_date":null,"version_type":null,"platform":"PC","estimated":false,"detail":"每个EA赛季开始时全部角色等级、物品、仓库、奖励代币、业力、任务、好感与凯旋等级强制重置（硬删档）。","source":"https://darkanddarker.com/news/204"}],"cover_remote":" ","icon":"🕯️","platform_pricing":{"note":"仍处抢先体验；Legendary Status 解锁高风险副本/额外栏位。","rows":[{"p":"基础游戏（Steam/Blacksmith）","price":"免费"},{"p":"DLC：Legendary Status","price":"$29.99"}]}},
  {"key":"poe1","name_en":"Path of Exile","name_cn":"流放之路","tier":"A","owner":"金晟","group":"RPG","developer":"Grinding Gear Games","publisher":"Grinding Gear Games / Tencent(CN)","platforms":["PC","Steam","Epic Games Store","PS5","PS4","Xbox"],"monetization":"永久免费(F2P)，商城仅售外观、仓库页与账号功能；无付费战力。","services":["通货/货币","账号","装备(传奇/稀有)","代练/剧情带打","挑战成就代做"],"key_services":"通货交易、账号","intro":"初代PoE围绕宝石、天赋、装备和地图终局构筑；七个基础职业与各自升华共同影响玩法，独立于PoE2的技能和经济体系。 PoE1/PoE2、联盟/永久、专家/普通分区；升华和制作方案须按当前补丁复核。","cover_url":"assets/covers/poe1.jpg","asset_urls":["https://www.pathofexile.com/forum/view-thread/4007872","https://www.pathofexile.com/"],"official_site":"https://www.pathofexile.com/","events":[{"title":"Path of Exile 正式发售","type":"发售","date":"2013-10-23","end_date":null,"version_type":"F2P","platform":"PC","estimated":false,"detail":"","source":"https://www.pathofexile.com/"},{"title":"3.27 Keepers of the Flame 挑战联赛","type":"赛季","date":"2025-10-24","end_date":null,"version_type":"挑战联赛","platform":"全平台","estimated":false,"detail":"","source":"https://www.pathofexile.com/forum/view-forum/1007"},{"title":"3.28 Mirage 挑战联赛","type":"赛季","date":"2026-02-27","end_date":"2026-07-24","version_type":"挑战联赛","platform":"全平台","estimated":false,"detail":"","source":"https://www.pathofexile.com/forum/view-forum/1007"},{"title":"3.29 Curse of the Allflame 挑战联赛（当前）","type":"赛季","date":"2026-07-24","end_date":null,"version_type":"挑战联赛","platform":"全平台","estimated":false,"detail":"新经济与航海/海图机制；当前补丁 3.29.3。","source":"https://new.poe.how/guides/curse-of-the-allflame"},{"title":"3.30 下一挑战联赛（预计）","type":"赛季","date":"2026-10-23","end_date":null,"version_type":"挑战联赛","platform":"全平台","estimated":true,"detail":"官方尚未公布3.30名称与日期；按约13周周期（7/24起）估算约10月下旬，可能与 ExileCon(11/7-8) 节点联动。日期为估算。","source":"https://www.pathofexile.com/"},{"title":"挑战联赛重置机制","type":"删档","date":"2026-07-24","end_date":null,"version_type":null,"platform":"全平台","estimated":false,"detail":"每个挑战联赛开启全新经济，需新角色；联赛结束角色并入 Standard/硬核永久区，不删除。","source":"https://www.pathofexile.com/"}],"cover_remote":" ","icon":"🧿","platform_pricing":{"note":"商城仅售外观、仓库页与账号功能，无付费战力。","rows":[{"p":"PC/Steam/Epic/PS5/PS4/Xbox","price":"免费"}]}},
  {"key":"skull-and-bones","name_en":"Skull and Bones","name_cn":"碧海黑帆","tier":"A","owner":"金晟","group":"RPG","developer":"Ubisoft Singapore","publisher":"Ubisoft","platforms":["PS5","Xbox Series X|S","PC (Ubisoft Store/Steam/Epic)"],"monetization":"买断制（首发 $69.99，经多次永久降价，Steam 标准版约 S$29.25 / 国区约¥128，频繁骨折与免费周末）；也可通过 PS Plus、Ubisoft+ Classics 订阅游玩。赛季通行证(Smuggler Pass)分免费/付费线。","services":["银币(Pieces of Eight)/材料","账号","赛季/精通代练","船只与装备","充值"],"key_services":"账号、赛季代练（经济与需求规模较小）","intro":"开放世界海战以船只、武器与装备配置为核心；船型承担不同作战职责，船长并没有一套可套用陆地MMO的固定职业。 以下是舰队分工而非角色职业；船只和赛季系统按当前官方说明核对，不沿用旧赛季奖励。","cover_url":"assets/covers/skull-and-bones.jpg","asset_urls":["https://staticctf.ubisoft.com/J3yJr34U2pZ2Ieem48Dwy9uqj5PNUQTn/4fJLnzKMy2KTRKgNGVaR7U/1ab4ab2b20bbe0b9721cbee77ed7f42a/SAB_Junk.jpg","https://news.ubisoft.com/en-gb/article/6iJLlTzOifzX4g956Ef5jv/"],"official_site":"https://www.ubisoft.com/en-us/game/skull-and-bones","events":[{"title":"Skull and Bones 正式发售","type":"发售","date":"2024-02-16","end_date":null,"version_type":"标准版/豪华版/高级版","platform":"PS5/Xbox/PC(Ubisoft/Epic)","estimated":false,"detail":"","source":"https://www.ubisoft.com/en-us/game/skull-and-bones"},{"title":"登陆 Steam（随 Season 3）","type":"平台","date":"2024-08-23","end_date":null,"version_type":"正式版","platform":"Steam","estimated":false,"detail":"Season 3 Into the Dragon's Wake 同期上线Steam。","source":"https://newsroom.ubisoft-press.com/category/skull-and-bones"},{"title":"Year 2（持续更新）","type":"赛季","date":"2025-04-16","end_date":"2026-05-13","version_type":"Y2S1-S4","platform":"全平台","estimated":false,"detail":"Y2S4 Eye of the Beast 2026-02-10 上线，新增 Corvette 大船与海怪。","source":"https://newsroom.ubisoft-press.com/category/skull-and-bones"},{"title":"Year 3 Season 1 Shattered Seas","type":"赛季","date":"2026-05-13","end_date":"2026-08-18","version_type":"Y3S1","platform":"全平台","estimated":false,"detail":"Galeon 大船、赛季精通与世界位阶重做。","source":"https://newsroom.ubisoft-press.com/category/skull-and-bones"},{"title":"Year 3 Season 2 Crimson Waters（当前赛季）","type":"赛季","date":"2026-08-18","end_date":null,"version_type":"Y3S2","platform":"全平台","estimated":false,"detail":"新增第四艘大型船 Junk（中式帆船）、深渊舰队、改装转移、Adept mods、Impetus 赛季能力。","source":"https://news.ubisoft.com/en-gb/article/6iJLlTzOifzX4g956Ef5jv/skull-and-bones-crimson-waters-sail-the-new-large-ship-take-on-the-abyssal-fleet-and-more"},{"title":"Y3S3（下一赛季，预计）","type":"赛季","date":"2026-11-18","end_date":null,"version_type":"Y3S3","platform":"全平台","estimated":true,"detail":"官方未公布日期；按约3个月赛季节奏估算。日期为估算。","source":"https://newsroom.ubisoft-press.com/category/skull-and-bones"},{"title":"赛季重置机制","type":"删档","date":"2026-08-18","end_date":null,"version_type":null,"platform":"全平台","estimated":false,"detail":"赛季不做角色/船只硬删档，主要为赛季通行证与赛季精通/世界位阶的阶段性重置，长期资产保留。","source":"https://www.ubisoft.com/en-us/game/skull-and-bones"}],"cover_remote":" ","icon":"🏴☠️","platform_pricing":{"note":"首发 $69.99，经多次永久降价、频繁骨折与免费周末；可经 PS Plus / Ubisoft+ Classics 游玩。","rows":[{"p":"标准版（PS5/Xbox/PC）","price":"约 $20（国区 ¥128）"},{"p":"Smuggler Pass 付费线","price":"另购"}]}},
  {"key":"arena-breakout-infinite","name_en":"Arena Breakout: Infinite","name_cn":"暗区突围：无限","tier":"B","owner":"金晟","group":"RPG","developer":"MoreFun Studios (Tencent)","publisher":"Tencent","platforms":["PC (Steam)"],"monetization":"免费游玩(F2P)；游戏内 Koen 为主要流通货币，Bonds（债券）为付费高级货币，含通行证/军需补给。","services":["Koen 游戏币","Bonds 债券充值","账号","武器/装备","代练(段位/赛季等级)"],"key_services":"Koen、Bonds 充值、账号","intro":"拟真撤离射击围绕搜集、战斗和带出装备展开；角色分工来自装备与队伍协作，不能把其他同名游戏或移动版机制直接套入。 以下是战术分工而非官方固定职业；原稿Steam app460930错误，正确Infinite为app2073620。","cover_url":"assets/covers/arena-breakout-infinite.jpg","asset_urls":["https://store.steampowered.com/app/460930/Arena_Breakout_Infinite/","https://consolepcgaming.com/arena-breakout-infinites-season-7-schedule-includes-zombie-events-and-a-780000-koen-collectible/"],"official_site":"https://www.arenabreakoutinfinite.com/","events":[{"title":"PC 抢先体验上线(Steam)","type":"上线","date":"2024-08-13","end_date":null,"version_type":"Early Access（F2P）","platform":"PC/Steam","estimated":false,"detail":"移动端 Arena Breakout 的PC版本。","source":"https://store.steampowered.com/app/460930/Arena_Breakout_Infinite/"},{"title":"Season 6 White Nights / ABI 2.0","type":"赛季","date":"2026-06-30","end_date":"2026-09-16","version_type":"赛季","platform":"PC","estimated":false,"detail":"引入 Mastery 系统；夏季活动8/13起。","source":"https://idcgames.com/en/arena-breakout-infinite/"},{"title":"Season 7 UTOPIA（当前赛季）","type":"赛季","date":"2026-09-16","end_date":null,"version_type":"赛季","platform":"PC","estimated":false,"detail":"官方预告 9/16 上线；含丧尸主题活动、Bountiful Autumn 秋收活动(9/28起)及高额 Koen 收集奖励。","source":"https://m.youtube.com/watch?v=XJM7NAd5dXA"},{"title":"Season 8（下一赛季，预计）","type":"赛季","date":"2026-12-16","end_date":null,"version_type":"赛季","platform":"PC","estimated":true,"detail":"官方未公布日期；按约3个月赛季节奏估算。日期为估算。","source":"https://www.arenabreakoutinfinite.com/"},{"title":"赛季重置机制","type":"删档","date":"2026-09-16","end_date":null,"version_type":null,"platform":"PC","estimated":false,"detail":"赛季切换进行段位/赛季等级的阶段性重置（soft wipe）；撤离类装备本身在对局中死亡掉落，部分长期资产与货币保留。","source":"https://www.arenabreakoutinfinite.com/"}],"cover_remote":" ","icon":"🪖","platform_pricing":{"note":"Koen 为主要流通货币，Bonds 为付费高级货币。","rows":[{"p":"PC (Steam)","price":"免费"}]}},
  {"key":"odin-valhalla-rising","name_en":"Odin: Valhalla Rising","name_cn":"奥丁：神叛","tier":"B","owner":"耿毅迪","group":"RPG","developer":"Lionheart Studio (Nexon)","publisher":"Kakao Games","platforms":["PC (官方启动器)","iOS","Android"],"monetization":"免费游玩(F2P)+内购；PC/移动数据互通跨平台。","services":["金币/钻石充值","账号","代练","装备","资源代肝"],"key_services":"账号、代练、充值","intro":"北欧神话开放世界MMORPG结合任务、装备和公会协作；官方商店介绍四个基础职业，后续进阶与地区开放状态需要另核。 基线只覆盖商店介绍的Warrior、Sorceress、Rogue、Priest；未逐项核地区新增职业，不冒称全地区最终名单。","cover_url":"assets/covers/odin-valhalla-rising.jpg","asset_urls":["https://gcdn.pcpf.kakaogames.com/ui-contents/gbod/news/gbod_news_1748480867655_33.webp"],"official_site":"https://odinvalhallarising.kakaogames.com/","events":[{"title":"韩国上线","type":"上线","date":"2021-06-29","end_date":null,"version_type":"F2P","platform":"韩国(PC/移动)","estimated":false,"detail":"","source":"https://odinvalhallarising.kakaogames.com/"},{"title":"全球版上线","type":"上线","date":"2025-04-29","end_date":null,"version_type":"F2P","platform":"全球(PC/iOS/Android)","estimated":false,"detail":"下载自4/28起开放，4/29全球上线。","source":"https://www.lagofast.com/en/blog/odin-valhalla-rising-download/"},{"title":"Thunderbringer 新职业版本（当前）","type":"版本","date":"2025-08-21","end_date":null,"version_type":"版本更新","platform":"全球","estimated":true,"detail":"战士新转职 Thunderbringer（雷霆）上线；具体日期以官方为准，标注估算。","source":"https://www.bluestacks.com/campaign/com.kakaogames.gbod/en/"},{"title":"2026 下半年更新路线图（下一关键节点）","type":"版本","date":"2026-09-16","end_date":null,"version_type":"版本更新","platform":"全球","estimated":true,"detail":"官方已公布 2026 Second Half Update Roadmap，具体内容/日期待后续公告；节点日期为估算。","source":"https://odinvalhallarising.kakaogames.com/"}],"cover_remote":" ","icon":"🛡️","platform_pricing":{"note":"PC/移动数据互通，跨平台。","rows":[{"p":"PC / iOS / Android","price":"免费"}]}},
  {"key":"arc-raiders","name_en":"ARC Raiders","name_cn":"《ARC 掠夺者》","tier":"S","owner":"刘乐","group":"综合","developer":"Embark Studios","publisher":"Embark Studios","platforms":["PC (Steam/Epic/GeForce NOW)","PS5","Xbox Series X|S"],"monetization":["付费买断","标准版约 $39.99","豪华版约 $59.99（含 Wanderer Set + 2400 Raider Tokens）"],"services":["账号","代练升级","Raider Tokens 充值","装备/物资带出"],"key_services":["账号","代练升级"],"intro":"多人撤离冒险让玩家在地表搜集资源、对抗ARC机械威胁并返回安全区；原稿把战术分工误写为固定职业，本轮纠正。 以下分工为入门教学判断，不是官方Ranger/Infiltrator/Brute/Hunter职业表；不承诺点对点交付。","cover_url":"assets/covers/arc-raiders.jpg","asset_urls":[],"official_site":"https://arcraiders.com","events":[{"title":"正式发售（非抢先体验、不删档）","type":"上线","date":"2025-10-30","end_date":null,"version_type":"1.0 正式版","platform":"Steam/Epic/PS5/Xbox Series","estimated":false,"detail":"登陆 PC、PS5、Xbox Series X|S 与 GeForce NOW；发售前 10/17-19 举办 Server Slam 公测。","source":"Steam 商店页 / IGN"},{"title":"Frozen Trail 更新","type":"赛季","date":"2026-10-08","end_date":null,"version_type":"大型内容更新","platform":"全平台","estimated":false,"detail":"新地图、新 ARC Operation、新 ARC 敌人与 Outpost。","source":"Embark Studios 官方更新公告"},{"title":"Riven Tides 更新","type":"扩展","date":"2026-04-01","end_date":null,"version_type":"大型内容更新（新地图+大型 ARC）","platform":"全平台","estimated":false,"detail":"2026 年已陆续上线 Headwinds(1/27)、Shrouded Sky(2月)、Flashpoint(3月)、Riven Tides(4月)。","source":"Embark Studios 官方更新公告"}],"cover_remote":" ","icon":"🚀","platform_pricing":{"note":"10/8–10/12 限时免费周末；进度保留；当前全平台 5 折促销。","rows":[{"p":"标准版（PC/PS5/Xbox）","price":"$39.99"},{"p":"豪华版 Deluxe","price":"$59.99"}]}},
  {"key":"runescape","name_en":"RuneScape (RS3 & Old School RuneScape)","name_cn":"《江湖》（RS3 与旧版江湖 OSRS）","tier":"S","owner":"JIM","group":"综合","developer":"Jagex","publisher":"Jagex","platforms":["PC (官方客户端/Steam)","iOS","Android"],"monetization":["免费游玩","会员订阅 Membership","RS3 含内购/宝箱（Treasure Hunter 正在试点移除）"],"services":["金币 GP","账号（含联赛/Leagues 账号）","代练（技能/任务/团本）","道具装备","Bond/会员充值"],"key_services":["金币 GP","账号","代练"],"intro":"开放技能MMORPG围绕技能、任务、战斗和经济活动成长；RS3与OSRS是不同版本，职业分工来自技能与装备而非固定选职。 排除同名Dragonwilds误匹配；Ironman等自力限制与普通账号分开。Jagex规则明确处罚RWT。","cover_url":"assets/covers/runescape.jpg","asset_urls":[],"official_site":"https://www.runescape.com","events":[{"title":"RS3 Leagues II: Equilibrium（联赛II：平衡）","type":"赛季","date":"2026-08-10","end_date":"2026-09-21","version_type":"限时联赛（首个免费玩家可参与的联赛）","platform":"PC/移动","estimated":false,"detail":"三阵营（Order/Chaos/Balance）、7级 relic、8级 blessing、Ironman 规则、无伤害上限，起始区域 Misthalin+Havenhythe，共约42天。","source":"Jagex 官方新闻（runenation.org 转载）"},{"title":"RuneFest 2026（25周年玩家盛典）","type":"预热","date":"2026-10-03","end_date":"2026-10-04","version_type":"线下大型活动，预计公布 RS3/OSRS 下一阶段内容","platform":"全平台","estimated":false,"detail":"6000人规模、两个主舞台、技能芯片与专属任务排行榜、纪念礼包。","source":"mypvm.com《OSRS 2026 Roadmap》（2026-05-29 Summer Campfire）"},{"title":"OSRS Blood Moon Rises（Grandmaster 任务）","type":"扩展","date":"2026-06-30","end_date":null,"version_type":"Grandmaster 级任务，Myreque 线结局","platform":"PC/移动","estimated":false,"detail":"开启 Vampyrium，含 Maggot King Boss、Necklace of Rupture、Crimson Kisten、Seeker Arrows。","source":"mypvm.com《OSRS 2026 Roadmap》"},{"title":"OSRS The Fractured Archive（第4个团本）","type":"扩展","date":"2026-10-01","end_date":null,"version_type":"全新团本（Autumn 2026）","platform":"PC/移动","estimated":true,"detail":"官方仅标注 2026 年秋季上线，首战 Archive Guardian（含 Bork/Smork），更多 Boss 陆续公布；具体日期未公布，此处以季度起始月占位。","source":"mypvm.com《OSRS 2026 Roadmap》（Jagex 官方路线图）"},{"title":"RS3 大型区域扩展 Havenhythe","type":"扩展","date":"2026-09-22","end_date":null,"version_type":"史上最大区域（Morytania 以东），含 Beyond The Bridge Part II","platform":"PC/移动","estimated":false,"detail":"起始镇 Wendlewick，配套 Leagues II 故事线持续更新。","source":"Jagex 社区新闻（2026-09-22）"}],"cover_remote":" ","icon":"🧙","platform_pricing":{"note":"RS3 含内购/宝箱（Treasure Hunter 试点移除）；OSRS 仅会员制扩展。","rows":[{"p":"RS3 / OSRS（PC/iOS/Android）","price":"免费"},{"p":"Membership 会员订阅","price":"订阅"}]}},
  {"key":"black-ops-7","name_en":"Call of Duty: Black Ops 7","name_cn":"《使命召唤：黑色行动7》","tier":"A","owner":"刘乐","group":"综合","developer":"Treyarch","publisher":"Activision","platforms":["PS5","PS4","Xbox Series X|S","Xbox One","PC (Battle.net/Steam)"],"monetization":["付费买断","战斗通行证","COD Points 内购"],"services":["账号（等级/迷彩/僵尸彩蛋）","代练（排位/迷彩/战役）","CP 点数充值"],"key_services":["代练","账号"],"intro":"Call of Duty射击包含战役、多人和僵尸等模式；配装与模式职责影响玩法，不能把Warzone或其他代的进度奖励当BO7独有事实。 以下是战术职责而非RPG职业；僵尸、战役、多人、Warzone的规则和解锁分别核对。","cover_url":"assets/covers/black-ops-7.jpg","asset_urls":[],"official_site":"https://www.callofduty.com/blackops7","events":[{"title":"Season 06: The Haunting（万圣节赛季）","type":"赛季","date":"2026-09-17","end_date":null,"version_type":"第6赛季（当前赛季）","platform":"全平台","estimated":false,"detail":"含 Quantum/Bloodstead 地图、Hordepoint、僵尸新生存图 Tenshu、Rex Infernus Directed Mode、Warzone Haunted Hollow、DOOM Event Pass（Doom Slayer）、新武器 TR51 Para/VMP/Arcblade/Roc 20mm、BlackJack 通行证。","source":"Call of Duty 官方博客（2026-09-08）"},{"title":"Season 05 Reloaded","type":"赛季","date":"2026-09-02","end_date":null,"version_type":"第5赛季中段更新","platform":"全平台","estimated":false,"detail":"第5赛季中段内容。","source":"Call of Duty 官方博客"}],"cover_remote":" ","icon":"🔫","platform_pricing":{"note":"在线多人需 PS Plus / Xbox Game Pass Core；含战斗通行证与 COD Points。","rows":[{"p":"标准版（PS5/PS4/Xbox/PC）","price":"$69.99"}]}},
  {"key":"diablo-2-resurrected","name_en":"Diablo II: Resurrected","name_cn":"《暗黑破坏神2：狱火重生》","tier":"长尾","owner":"刘乐","group":"综合","developer":"Blizzard Albany（原 Vicarious Visions）","publisher":"Blizzard Entertainment","platforms":["PC (Battle.net)","PS5","PS4","Xbox Series X|S","Xbox One","Nintendo Switch"],"monetization":["付费买断"],"services":["账号","符文/装备道具","代练（99级/天梯）","天梯开荒"],"key_services":["账号","道具（符文之语）","代练"],"intro":"经典刷装ARPG保留角色与符文装备成长；Reign of the Warlock已新增第八职业Warlock，旧七职业名单不再覆盖全部版本。 D2 Warlock与D4 Warlock不同；本体、LoD和新DLC权限分开，天梯/非天梯与专家/普通分区。","cover_url":"assets/covers/diablo-2-resurrected.jpg","asset_urls":[],"official_site":"https://news.blizzard.com/en-us/diablo-ii-resurrected","events":[{"title":"天梯第14赛季结束","type":"赛季","date":"2026-08-17","end_date":null,"version_type":"赛季结算（11AM PDT）","platform":"全平台","estimated":false,"detail":"角色转入非天梯，共享仓库存入仅取出标签页。","source":"news.blizzard.com 官方文章 24296140"},{"title":"天梯第15赛季 + 3.3 补丁","type":"赛季","date":"2026-08-21","end_date":null,"version_type":"第15赛季（当前赛季）","platform":"全平台","estimated":false,"detail":"北美 8/21 5PM PDT、欧/亚 8/22；Patch 3.3 物品平衡、Terror Zone 调整、8件旧天梯物品转入非天梯。","source":"news.blizzard.com 官方文章 24296140（2026-08-08）"},{"title":"天梯第16赛季（预计）","type":"赛季","date":"2027-02-21","end_date":null,"version_type":"下赛季（约6个月节奏）","platform":"全平台","estimated":true,"detail":"官方表示未来赛季节奏约6个月一轮，据此推测 2027 年初；确切日期未公布。","source":"news.blizzard.com 官方文章 24296140（节奏说明）"}],"cover_remote":" ","icon":"🔥","platform_pricing":{"note":"2021 年发售，常打折，史低约 $13.19。","rows":[{"p":"标准版（PC/PS/Xbox/Switch）","price":"$39.99"}]}},
  {"key":"dune-awakening","name_en":"Dune: Awakening","name_cn":"《沙丘：觉醒》","tier":"长尾","owner":"刘乐","group":"综合","developer":"Funcom","publisher":"Funcom","platforms":["PC (Steam)","PS5","Xbox Series X|S"],"monetization":["付费买断","外观 DLC（Filmic Archive $9.99）","赛季章节内容"],"services":["账号","代练","Solaris/货币充值","道具/装备"],"key_services":["账号","代练"],"intro":"沙丘开放世界生存结合探索、建造、制作和RPG技能；五大学派提供不同能力，可以混合学习，不能当作永久互斥职业。 Planetologist不在初始创建选项中，需要后续学习；五大学派可混合，不能承诺固定职业套餐。","cover_url":"assets/covers/dune-awakening.jpg","asset_urls":[],"official_site":"https://duneawakening.com","events":[{"title":"PC 正式上线","type":"上线","date":"2025-06-05","end_date":null,"version_type":"PC 1.0","platform":"PC (Steam)","estimated":true,"detail":"官方确认 2025 年 6 月发售，确切日期各资料指向 6/5-6/10 不一，取 6/5 占位，需以 Funcom 官方为准。","source":"Funcom 官方 / Communinet Signal"},{"title":"主机版 + 单人模式（Book One 最终章 Act 5）","type":"平台","date":"2026-09-22","end_date":null,"version_type":"PS5/Xbox 发售 + 单人模式","platform":"PS5/Xbox Series","estimated":false,"detail":"Xbox Game Pass 首发、Xbox Play Anywhere、Xbox Cloud Gaming；Steam Deck verified、GeForce Now；单人模式地图不重置、建筑不清除、Coriolis Storm 减弱；主机间及PC-主机暂不跨平台（Xbox↔Windows Store 除外）。","source":"Funcom 官方 / Xbox Wire"},{"title":"Filmic Archive DLC","type":"扩展","date":"2026-08-01","end_date":null,"version_type":"外观 DLC（$9.99）","platform":"全平台","estimated":true,"detail":"Gamescom 2026 公布，确切上线日期未明确，此处为发布会月份占位。","source":"Funcom Gamescom 2026 公告"},{"title":"Polar Cap 极地地图（免费更新）","type":"扩展","date":"2026-12-31","end_date":null,"version_type":"大型免费内容更新","platform":"全平台","estimated":true,"detail":"官方确认 2026 年底上线，含冰原新生存机制；确切日期未公布，此日期为年末占位。另有《沙丘3》电影 12/18 上映联动化妆品。","source":"Funcom 官方路线图"}],"cover_remote":" ","icon":"🏜️","platform_pricing":{"note":"Xbox 版首发进 Game Pass，支持 Play Anywhere；Filmic Archive 外观 DLC $9.99。","rows":[{"p":"标准版（PC/PS5/Xbox）","price":"$49.99"},{"p":"豪华版 Deluxe","price":"$69.99"},{"p":"终极版 Ultimate","price":"$79.99"},{"p":"DLC：Filmic Archive","price":"$9.99"}]}},
  {"key":"elden-ring","name_en":"Elden Ring (incl. Nightreign)","name_cn":"《艾尔登法环》（含《黑夜君临》）","tier":"长尾","owner":"刘乐","group":"综合","developer":"FromSoftware","publisher":"Bandai Namco Entertainment","platforms":["PC (Steam)","PS5","PS4","Xbox Series X|S","Xbox One"],"monetization":["付费买断","DLC 单独付费","Nightreign 为独立付费作品 $39.99"],"services":["账号（高周目/全收集）","代练（Boss/符文 Rune）","道具/装备"],"key_services":["账号","代练"],"intro":"开放世界动作RPG以探索、战斗和构筑成长为核心；本体出身只是起点，Nightreign的Nightfarer角色属于另一套规则。 本体原十出身和Tarnished新增Heavy Knight/Idus Knight按版本区分；Nightreign不放进本体职业表。","cover_url":"assets/covers/elden-ring.jpg","asset_urls":[],"official_site":"https://en.bandainamcoent.eu/elden-ring/elden-ring","events":[{"title":"本体发售","type":"发售","date":"2022-02-25","end_date":null,"version_type":"正式版","platform":"PC/PS/Xbox","estimated":false,"detail":"开放世界动作 RPG。","source":"Bandai Namco 官方"},{"title":"DLC 黄金树之影（Shadow of the Erdtree）","type":"扩展","date":"2024-06-21","end_date":null,"version_type":"大型资料片","platform":"PC/PS/Xbox","estimated":false,"detail":"唯一大型资料片。","source":"Bandai Namco 官方"},{"title":"Elden Ring Nightreign 发售","type":"发售","date":"2025-05-30","end_date":null,"version_type":"独立衍生作（3人合作 roguelite 生存动作）","platform":"PC/PS5/PS4/Xbox Series/Xbox One","estimated":false,"detail":"标准版 $39.99，首日全球出货超 200 万、累计超 500 万。","source":"FromSoftware 官方新闻稿 / Bandai Namco"},{"title":"Nightreign DLC The Forsaken Hollows","type":"扩展","date":"2025-12-04","end_date":null,"version_type":"首个 DLC","platform":"全平台","estimated":false,"detail":"2 名新 Nightfarer、2 个新 Boss（含 Dreglord）、新 Shifting Earth；豪华/收藏版自带，单卖约 1760 日元。","source":"Bandai Namco / FromSoftware 官方"},{"title":"The Duskbloods（FromSoftware 全新作）","type":"发售","date":"2026-12-31","end_date":null,"version_type":"Switch 2 独占多人动作（最多8人 PvPvE）","platform":"Nintendo Switch 2","estimated":true,"detail":"2025-04 官宣、宫崎英高执导，KADOKAWA 财报确认 2026 年内发售，但确切日期未公布；此日期为年末占位。","source":"KADOKAWA 财报 / fromsoftware.jp / Nintendo Direct 2025-04-02"}],"cover_remote":" ","icon":"⚔️","platform_pricing":{"note":"Shadow of the Erdtree 为本体 DLC；Nightreign 为独立付费作品。","rows":[{"p":"本体标准版（PC/PS/Xbox）","price":"$59.99"},{"p":"DLC：Shadow of the Erdtree","price":"$39.99"},{"p":"Nightreign（独立作品）","price":"$39.99"}]}},
  {"key":"helldivers-2","name_en":"Helldivers 2","name_cn":"《绝地潜兵2》","tier":"长尾","owner":"刘乐","group":"综合","developer":"Arrowhead Game Studios","publisher":"Sony Interactive Entertainment","platforms":["PS5","PC (Steam)","Xbox Series X|S"],"monetization":["付费买断","Premium Warbond 付费战争债券","Super Credits 内购"],"services":["账号（等级/奖章/样本）","代练","Super Credits 充值","战争债券/勋章解锁"],"key_services":["代练","账号"],"intro":"合作射击通过任务目标、团队火力和战备配置完成银河战争行动；没有固定职业，分工由武器、护甲和Stratagem组合形成。 以下为团队配置分工，不是官方职业；Warbond内容与购买资格按当前平台商店核对。","cover_url":"assets/covers/helldivers-2.jpg","asset_urls":["https://live.staticflickr.com/65535/55520195429_e52e8a1399_k.jpg","https://live.staticflickr.com/65535/55520039531_075cda14a6_k.jpg","https://live.staticflickr.com/65535/55520147113_d8de9fb33b_k.jpg","https://live.staticflickr.com/65535/55519027767_7ca6f0aebc_k.jpg"],"official_site":"https://www.helldiversgame.com","events":[{"title":"Premium Warbond: Ironclad Democracy","type":"赛季","date":"2026-09-22","end_date":null,"version_type":"最新付费战争债券","platform":"全平台","estimated":false,"detail":"武器 AR-11 Arbitrator/GL-15 Evictor/P-34 Breacher、投掷物 G-60/G-8、装甲 BFM-16/BFM-220，首个含坦克专属图案的付费债券。","source":"blog.playstation.com 官方 PS Blog（2026-09-15）"},{"title":"Warhammer 40K: Castellan's Creed（传奇战争债券）","type":"扩展","date":"2026-08-12","end_date":null,"version_type":"Legendary 联动战争债券","platform":"全平台","estimated":false,"detail":"战锤40K 联动债券。","source":"Arrowhead / PlayStation 官方"},{"title":"重大更新 Devoid of Liberty（Illuminate 变异敌人/新世界）","type":"扩展","date":"2026-11-30","end_date":null,"version_type":"下一重大游戏内更新","platform":"全平台","estimated":true,"detail":"官方页面已列为 next major in-game update，含 Illuminate 变异新敌人、Void 新世界与高烈度前线；确切日期未公布，此日期为推测占位。","source":"Helldivers 官方页面 / Arrowhead 公告"}],"cover_remote":" ","icon":"🛰️","platform_pricing":{"note":"PS5 联机需 PS Plus；含 Premium Warbond 与 Super Credits。","rows":[{"p":"标准版（PS5/PC/Xbox）","price":"$39.99"}]}},
  {"key":"legend-of-ymir","name_en":"Legend of YMIR","name_cn":"《伊米尔传奇》","tier":"长尾","owner":"刘乐","group":"综合","developer":"Wemade XR","publisher":"Wemade","platforms":["PC (Steam/WEMIX PLAY)","iOS","Android"],"monetization":["免费 F2P","Web3 版含 G-WEMIX 代币经济","Steam 版不提供部分区块链功能"],"services":["账号","金币","代练","充值代充","道具"],"key_services":["账号","金币","代练"],"intro":"北欧神话MMORPG以角色技能、装备、公会和跨服战为主要方向；原稿通用Ymir职业命名并非官方名单，本轮改用官方英文名称。 官方页面出现Berserker、Volva、Skald、Archer、Warlord、Rune Fighter；具体地区上线与技能另核。","cover_url":"assets/covers/legend-of-ymir.jpg","asset_urls":[],"official_site":"https://www.legendofymir.com/en","events":[{"title":"全球上线（WEMIX PLAY/移动）","type":"上线","date":"2025-10-28","end_date":null,"version_type":"全球服正式版（12:00 UTC+8）","platform":"WEMIX PLAY/iOS/Android","estimated":false,"detail":"近20万同时在线。","source":"Wemade 官方公告"},{"title":"Steam 上线 + 新职业 Rune Fighter","type":"平台","date":"2026-04-07","end_date":null,"version_type":"Steam 版本（3个Steam专属服）","platform":"PC (Steam)","estimated":false,"detail":"10:00 KST 上线，同步拳踢近战、带 Barrier 结界的新职业 Rune Fighter。","source":"Wemade / Steam 官方公告"},{"title":"SSS Season 4（当前赛季）","type":"赛季","date":"2026-09-22","end_date":null,"version_type":"SSS 第4赛季","platform":"全平台","estimated":false,"detail":"9/22 补丁与赛季开启，持续赛事与跨服战。","source":"legendofymir.com 官方新闻（2026-09-22）"}],"cover_remote":" ","icon":"🧊","platform_pricing":{"note":"Web3 版含 G-WEMIX 代币经济；Steam 版不提供部分区块链功能。","rows":[{"p":"PC / iOS / Android","price":"免费"}]}},
  {"key":"mistfall-hunter","name_en":"Mistfall Hunter","name_cn":"《雾影猎人》","tier":"长尾","owner":"刘乐","group":"综合","developer":"Bellring Games","publisher":"Skystone Games","platforms":["PC (Steam)","PS5","Xbox Series X|S"],"monetization":["付费买断","标准版 ¥88 / 约 $19.99","豪华版 ¥138 / 约 $29.99","纯外观内购（官方称零 P2W）"],"services":["账号","代练","赛季任务","外观/货币"],"key_services":["账号","代练"],"intro":"第三人称PvPvE撤离ARPG通过战斗、搜集与撤离带回战利品；官方商店说明六职业和双武器姿态，未核名单不补造职业名。 本轮只核到商店六职业数量，未取得全部官方英文名单；下列为玩法分工而非六职业替代名单。","cover_url":"assets/covers/mistfall-hunter.jpg","asset_urls":[],"official_site":"https://store.steampowered.com/app/3282300/Mistfall_Hunter/","events":[{"title":"Open Beta 3（含第六职业 Withered Knight）","type":"预热","date":"2026-06-14","end_date":"2026-06-22","version_type":"公开测试（进度删档、外观奖励继承）","platform":"Steam/PS5/Xbox","estimated":false,"detail":"新职业 Withered Knight 首次开放。","source":"Bellring Games / Steam 官方公告"},{"title":"正式发售","type":"上线","date":"2026-07-29","end_date":null,"version_type":"1.0 全平台正式版","platform":"PC/PS5/Xbox Series","estimated":false,"detail":"UTC 为 7/30 01:00；发售初期褒贬不一、近期多半差评（好评率约37%-52%）。","source":"Steam 商店页 / Skystone 官方"},{"title":"秋季 10% 折扣促销","type":"赛季","date":"2026-09-15","end_date":"2026-10-01","version_type":"不停服更新+促销","platform":"全平台","estimated":false,"detail":"修复赛季任务条件，标准版9折促销至 10/1。","source":"Bellring Games / Steam 公告"}],"cover_remote":" ","icon":"🌫️","platform_pricing":{"note":"纯外观内购，官方称零 P2W；主机版约 $19.99。","rows":[{"p":"标准版（PC）","price":"¥88 / $12.99"},{"p":"标准版（PS5/Xbox）","price":"$19.99"},{"p":"豪华版（PC）","price":"¥138 / $19.99"},{"p":"豪华版（主机）","price":"$29.99"}]}},
  {"key":"raven-2","name_en":"Raven 2","name_cn":"《渡鸦2》","tier":"长尾","owner":"刘乐","group":"综合","developer":"Netmarble","publisher":"Netmarble","platforms":["iOS","Android","PC（官方/Epic 客户端）"],"monetization":["免费 F2P","内购（抽卡/礼包/月卡）","18+"],"services":["账号","金币/钻石货币","代练","充值代充","道具/装备"],"key_services":["账号","货币","代练"],"intro":"Netmarble黑暗奇幻MMORPG以任务、角色养成和公会战斗展开；官方职业页面与移动商店为本轮资料源，不把同名其他游戏混入。 Global官网本次列十职业，含Warlord与Gunslingers；地区权限、技能与平衡另核，不把旧六职业名单当当前完整列表。","cover_url":"assets/covers/raven-2.jpg","asset_urls":[],"official_site":"https://raven2w.netmarble.com","events":[{"title":"全球上线","type":"上线","date":"2025-10-22","end_date":null,"version_type":"全球服正式版","platform":"iOS/Android/PC","estimated":false,"detail":"App Store 版本史标注 10/21、外媒首评 10/22、部分渠道列 10/16（地区先行），取全球主上线 10/22。","source":"Netmarble 官网 / App Store 版本史 / 外媒评测"},{"title":"新职业 Gunslinger","type":"扩展","date":"2025-12-17","end_date":null,"version_type":"职业更新","platform":"全平台","estimated":false,"detail":"枪手新职业上线。","source":"Netmarble 官方公告"},{"title":"首个 Fresh Start 新服 ZERO","type":"上线","date":"2026-09-16","end_date":null,"version_type":"全新起始服务器（v3.04.02）","platform":"全平台","estimated":false,"detail":"零付费墙、移除 Mythic 召唤/觉醒、无随机 PK，送传奇圣衣/灵宠/最高550抽，同步 Festival of Legends 活动。","source":"Netmarble 官方公告（2026-09）"}],"cover_remote":" ","icon":"🦅","platform_pricing":{"note":"内购含抽卡/礼包/月卡，18+。","rows":[{"p":"iOS / Android / PC","price":"免费"}]}},
  {"key":"wow-classic-20","name_en":"WoW Classic 20th Anniversary Realms","name_cn":"《魔兽世界》20周年纪念服","tier":"长尾","owner":"刘乐","group":"综合","developer":"Blizzard Entertainment","publisher":"Blizzard Entertainment","platforms":["PC (Battle.net)"],"monetization":["订阅制（需游戏时间）"],"services":["金币","账号","代练（升级/团本/PvP）","代充订阅"],"key_services":["金币","账号","代练"],"intro":"20周年怀旧条目保留最初经典阶段的知识对照；普通周年服后续推进与硬核规则不能混写，当前TBC周年内容已另设条目。 本条初始经典内容按历史资料理解；普通周年服推进TBC与硬核服的规则分别核对，不套用SoD符文。","cover_url":"assets/covers/wow-classic-20.jpg","asset_urls":[],"official_site":"https://worldofwarcraft.blizzard.com","events":[{"title":"20周年纪念新鲜服开服","type":"上线","date":"2024-11-21","end_date":null,"version_type":"Fresh Anniversary Realms（PvE/PvP/Hardcore）","platform":"PC","estimated":false,"detail":"每地区每规则一个大服，含 Chronoboon Displacer、新荣誉系统、无buff/debuff上限、原生 LFG 工具、NA/EU 禁 GDKP、PvP 服阵营平衡。","source":"eu.forums.blizzard.com 官方蓝帖 / worldofwarcraft.blizzard.com 24156594"},{"title":"熔火之心/奥妮克希亚开放","type":"赛季","date":"2024-12-12","end_date":null,"version_type":"首个团本阶段（刻意延后数周）","platform":"PC","estimated":false,"detail":"Hardcore 服同步开放团本，但战场与战场军官禁用。","source":"Blizzard 官方蓝帖"},{"title":"普通/PvP 服转入燃烧远征","type":"扩展","date":"2026-02-05","end_date":null,"version_type":"版本推进（与 TBC 周年服为同一批服务器）","platform":"PC","estimated":false,"detail":"Hardcore 周年服保留在经典旧世、不转入 TBC。","source":"Blizzard 官方"}],"cover_remote":" ","icon":"🏰","platform_pricing":{"note":"需有效订阅/游戏时间，无免费档。","rows":[{"p":"PC (Battle.net)","price":"订阅 $14.99/月"}]}},
  {"key":"wow-tbc-classic-anniversary","name_en":"World of Warcraft: Burning Crusade Classic Anniversary Edition","name_cn":"《魔兽世界》燃烧远征怀旧服（周年纪念版）","tier":"长尾","owner":"刘乐","group":"综合","developer":"Blizzard Entertainment","publisher":"Blizzard Entertainment","platforms":["PC (Battle.net)"],"monetization":["订阅制（需游戏时间）","无免费档"],"services":["金币","账号","代练（升级/团本/PvP）","代充订阅/时光徽章"],"key_services":["金币","代练","账号"],"intro":"燃烧远征周年版延伸外域、血精灵与德莱尼等内容；它与经典阶段、其他怀旧服和Forever分别维护，不能共用阶段或角色进度。 TBC周年版与旧TBC发布、SoD、Modern和Forever分开；血精灵/德莱尼及飞行内容以对应版准入核对。","cover_url":"assets/covers/wow-tbc-classic-anniversary.jpg","asset_urls":[],"official_site":"https://worldofwarcraft.blizzard.com","events":[{"title":"TBC 前夕 Pre-Patch","type":"上线","date":"2026-01-13","end_date":null,"version_type":"前夕补丁","platform":"PC","estimated":false,"detail":"周年服由经典旧世转入燃烧远征的前夕。","source":"Blizzard 官方 / wowcarry.com"},{"title":"黑暗之门开启（TBC 正式上线）","type":"上线","date":"2026-02-05","end_date":null,"version_type":"TBC 正式阶段","platform":"PC","estimated":false,"detail":"70 级与外域开放。","source":"Blizzard 官方"},{"title":"Phase 1 团本（卡拉赞/格鲁尔/玛瑟里顿）","type":"赛季","date":"2026-02-19","end_date":null,"version_type":"第一阶段团本","platform":"PC","estimated":false,"detail":"Karazhan、Gruul's Lair、Magtheridon 开放，开门任务限制放宽。","source":"wowclassicui.com 路线图 / Blizzard 官方"},{"title":"Phase 2 Overlords of Outland（SSC/风暴要塞）","type":"赛季","date":"2026-05-14","end_date":null,"version_type":"第二阶段","platform":"PC","estimated":false,"detail":"Tempest Keep: The Eye（凯尔萨斯）与 Serpentshrine Cavern（瓦丝琪）开放，竞技场第2赛季、迅捷飞行形态。","source":"worldofwarcraft.blizzard.com 官方新闻 24276752"},{"title":"Phase 3 黑暗神殿/海加尔山","type":"赛季","date":"2026-08-27","end_date":null,"version_type":"第三阶段（当前阶段）","platform":"PC","estimated":false,"detail":"Black Temple（伊利丹）与 The Battle for Mount Hyjal（阿克蒙德）开放，全球 8/27 23:00 BST 上线。","source":"news.blizzard.com 官方文章 24291476（2026-08-25）"},{"title":"Phase 4 祖阿曼 Zul'Aman","type":"赛季","date":"2026-10-15","end_date":null,"version_type":"10人追赶团本（Autumn 2026）","platform":"PC","estimated":true,"detail":"官方仅确认 2026 年秋季上线，含限时奖励 Amani War Bear；具体日期未公布，此日期按加速节奏推测占位。","source":"wowclassicui.com 路线图（粉丝站，非官方确切日期）"},{"title":"Phase 5 太阳之井 Sunwell","type":"赛季","date":"2026-11-15","end_date":null,"version_type":"终局阶段（late Autumn 2026）","platform":"PC","estimated":true,"detail":"官方未公布确切日期，社区有 10/22 等猜测；按加速节奏预计深秋，此日期为推测占位。","source":"us.forums.blizzard.com 玩家讨论 / wowclassicui.com"}],"cover_remote":" ","icon":"🏰","platform_pricing":{"note":"需有效订阅/游戏时间，无免费档。","rows":[{"p":"PC (Battle.net)","price":"订阅 $14.99/月"}]}},
  {"key":"wow-forever","name_en":"World of Warcraft: Forever","name_cn":"《魔兽世界》永恒","tier":"S","owner":"陈超","group":"RPG","developer":"Blizzard Entertainment","publisher":"Blizzard Entertainment","platforms":["PC (Battle.net)"],"monetization":["订阅制（需游戏时间/月卡）"],"services":["金币","账号","代练（升级/团本）","代充订阅"],"key_services":["金币","账号","代练"],"intro":"Forever在经典基础上扩展区域、任务与成长系统，官方列出九职业和Legacy横向成长；不能拿经典1.12技能表当新版本最终配置。 官方宣布11月4日上线；Skyborne与Zephras Isle需要指定礼包权限，不能因为订阅包含游戏就写成所有可选内容免费。","cover_url":"assets/covers/wow-forever.jpg","asset_urls":["https://news.blizzard.com/en-us/article/24301164/world-of-warcraft-forever-whats-next-panel-recap","https://worldofwarcraft.blizzard.com"],"official_site":"https://worldofwarcraft.blizzard.com","events":[{"title":"《魔兽世界：永恒》正式上线","type":"发售","date":"2026-11-04","end_date":null,"version_type":"全球首发（PST 11/4 15:00 = 北京时间 11/5 07:00）","platform":"PC","estimated":false,"detail":"全新永久版 Azeroth，含于现有订阅/游戏时间；四种规则集（Normal/PvP/RP/Hardcore），Hardcore 上线后加入。","source":"worldofwarcraft.blizzard.com 官方 / BlizzCon 2026"},{"title":"Beta 公开测试","type":"测试","date":"2026-09-17","end_date":"2026-10-21","version_type":"公开 Beta（购买指定组合包可得资格）","platform":"PC","estimated":false,"detail":"测试期 9/17–10/21，含规则集/角色/天裔精灵/传承系统；反馈用于正式上线准备。","source":"worldofwarcraft.blizzard.com 官方公告"},{"title":"天裔精灵种族与新地图公开","type":"内容","date":"2026-09-25","end_date":null,"version_type":"新可玩种族 Skyborne（微风光之岛 1-12 级起始区）","platform":"PC","estimated":false,"detail":"全新天裔精灵种族与传承系统公布，BlizzCon 2026 现场问答。","source":"news.blizzard.com 官方 / BlizzCon 2026"}],"cover_remote":" ","icon":"🌪️","platform_pricing":{"note":"含于现有订阅/游戏时间，无需单独购买。","rows":[{"p":"PC (Battle.net)","price":"订阅 $14.99/月"}]}},
  {"key":"maplestory","name_en":"MapleStory","name_cn":"《冒险岛》","tier":"A","owner":"刘乐","group":"综合","developer":"Nexon","publisher":"Nexon","platforms":["PC"],"monetization":["免费游玩（F2P）+ 游戏内购/现金商城"],"services":["金币（Meso）","账号","代练（升级/Boss/联盟）","装备道具","NX 代充"],"key_services":["金币（Meso）","账号","代练"],"intro":"Nexon 2D 横版卷轴 MMO，正式服（GMS）长期运营，当前 v271（芙莉莲联动），11 月 v272 主版本 PTS 于 10/29 开跑；Classic World 怀旧服 2026-10-21 18:00 UTC 全球开服，Lv100 封顶、四职业两转、六个 Boss。F2P + NX 现金商城。经营重点是 Classic 首月的 Meso/账号/代练供给，与正式服 Heroic/Interactive 分区跟价并行。","cover_url":"assets/covers/maplestory.jpg","asset_urls":["https://www.nexon.com/maplestory/news/update/3","https://maplestory.nexon.com"],"official_site":"https://maplestory.nexon.com","events":[{"title":"Classic World 创始人通道（Founder's Access）","type":"抢先体验","date":"2026-10-06","end_date":null,"version_type":"Global MapleStory Classic World（抢先体验）","platform":"PC","estimated":false,"detail":"10/06 11:00 PDT 开放创始人通道；创始人包分 Snail / Orange Mushroom / Zakum 三档，10/14 23:59 PDT 停售，道具须在 11/30 23:59 UTC 前于游戏内邮箱领取。官方 FAQ：https://www.nexon.com/maplestory/news/general/45385/global-maple-story-classic-world-faq","source":"https://www.nexon.com/maplestory/news/general/45385/global-maple-story-classic-world-faq"},{"title":"Classic World 全球开服（Grand Launch）","type":"上线","date":"2026-10-21","end_date":null,"version_type":"Global MapleStory Classic World（Lv100 / 二转版本）","platform":"PC","estimated":false,"detail":"10/21 11:00 PDT（18:00 UTC）全球开服，Nexon Launcher 与 Steam 双端；Lv10 一转 Warrior/Magician/Bowman/Thief，Lv30 二转十条分支，等级上限 Lv100；开放六个 Boss（Mano/Stumpy/Mushmom/Shade/Zombie Mushmom/Jr. Balrog）与 Kerning City PQ；Forgotten Hollow 11 月开放。新账号交易需角色达 Lv15 后再等 24 小时。官方公告：https://www.nexon.com/maplestory/news/general/46506/grand-launch-release-notes","source":"https://www.nexon.com/maplestory/news/general/46506/grand-launch-release-notes"},{"title":"GMS v272 公开测试（PTS）","type":"测试","date":"2026-10-29","end_date":"2026-11-01","version_type":"GMS v272（11 月主版本，正式日期未公布）","platform":"PC","estimated":false,"detail":"官方公告：v272 为 11 月主版本，PTS 于 10/29–11/01 开放，报名截至 10/21 16:00 PT；部分内容已在 10/17 MapleStory Fest 预告。正式上线日期官方尚未公布，不预设日期。来源：https://www.nexon.com/maplestory/news/general/45500","source":"https://www.nexon.com/maplestory/news/general/45500"},{"title":"创始人包游戏内领取截止","type":"节点","date":"2026-11-30","end_date":null,"version_type":"Classic World 创始人包","platform":"PC","estimated":false,"detail":"创始人包道具须在 2026-11-30 23:59 UTC 前从游戏内邮箱领取，过期失效；领取后 30 天内开启。来源同官方 Classic World FAQ。","source":"https://www.nexon.com/maplestory/news/general/45385/global-maple-story-classic-world-faq"}],"cover_remote":" ","icon":"🍄","platform_pricing":{"note":"F2P；现金商城用 NX，Classic World 与正式服共享 NX 余额，Classic 另有 Leaf Points，Maple Points 不跨到 Classic。Classic World 客户端（2026-10-21 Grand Launch 版）支持 Windows 与 macOS；正式服平台另行核对。正式服 Heroic 服装备不可交易、无 Auction House/Meso Market，Interactive 服可交易。","rows":[{"p":"PC","price":"免费"}]}},
  {"key":"gta6","name_en":"Grand Theft Auto VI","name_cn":"《侠盗猎车手6》","tier":"A","owner":"刘乐","group":"综合","developer":"Rockstar Games","publisher":"Rockstar Games / Take-Two Interactive","platforms":["PlayStation 5","Xbox Series X|S"],"monetization":["买断制（标准版 $79.99 / 终极版 $99.99）"],"services":["账号"],"key_services":["账号"],"intro":"Rockstar已公开Jason与Lucia及Leonida故事背景，官网列11月19日发售；尚未上线的内容不应写成已验证在线经济与可交付服务。 本轮只做已公布资料；没有把GTA V Online货币、Shark Cards、PC版本或线上模式当VI已确认能力。","cover_url":"assets/covers/gta6.jpg","asset_urls":["https://www.rockstargames.com/newswire","https://www.rockstargames.com/VI"],"official_site":"https://www.rockstargames.com/VI","events":[{"title":"《侠盗猎车手6》正式发售","type":"发售","date":"2026-11-19","end_date":null,"version_type":"全球首发（各地零点解锁，预载 11/12）","platform":"PS5 / Xbox Series X|S","estimated":false,"detail":"标准版 $79.99、终极版 $99.99；已两次延期后官方多次重申准时，首发仅主机平台，PC 版预计 2027。","source":"Rockstar Games 官方 / Take-Two 财报"},{"title":"GTA VI: The Album 原声专辑","type":"内容","date":"2026-11-19","end_date":null,"version_type":"官方原声专辑随发售上线","platform":"全平台","estimated":false,"detail":"Rockstar 于 9/17 官宣原声专辑 11/19 发布，营销节奏进入发售前冲刺。","source":"Rockstar Newswire 官方"}],"cover_remote":" ","icon":"🌴","platform_pricing":{"note":"首发仅主机；PC 版预计 2027 年。","rows":[{"p":"标准版（PS5/Xbox）","price":"$79.99"},{"p":"终极版","price":"$99.99"}]}},
  {"key":"dreadmyst","name_en":"Dreadmyst","name_cn":"Dreadmyst（暗影之谜）","tier":"长尾","owner":"林鑫","group":"RPG","developer":"dreadmyst.com（独立开发者）","publisher":"dreadmyst.com","platforms":["PC (Steam)"],"monetization":"免费游玩（Truly Free，无付费内容计划）","services":["金币/材料代练","角色养成（Paladin/Mage/Ranger/Cleric）","副本带刷"],"key_services":["代练"],"intro":"独立引擎的在线奇幻RPG采用锁定目标战斗与四职业，包含副本和PvP；Steam页标明已停售，不能继续描述为正常商店销售。 官网四职业为Paladin、Mage、Ranger、Cleric；商店停售不等于已确认服务器关闭，二者不能混称。","cover_url":"assets/covers/dreadmyst.jpg","asset_urls":[],"official_site":"https://dreadmyst.com/","events":[{"title":"Dreadmyst 上线 Steam","type":"发售","date":"2026-01-09","end_date":null,"version_type":"Free-to-play","platform":"PC","estimated":false,"detail":"免费 MMORPG 上线，暗黑奇幻、Tab-target 战斗。","source":"https://store.steampowered.com/app/4241850/Dreadmyst/"},{"title":"开发暂停但服务器持续运营","type":"运营","date":"2026-06-09","end_date":null,"version_type":null,"platform":"PC","estimated":false,"detail":"官方公告：开发暂时中止，但网站、服务器与账号注册仍在线。","source":""}],"icon":"👻","platform_pricing":{"note":"Truly Free，官方暂无付费内容计划。","rows":[{"p":"PC (Steam)","price":"免费"}]}}
 ]
};
;
"use strict";
const DATA = ((window.GAME_TIMELINE_DATA && window.GAME_TIMELINE_DATA.games) ? window.GAME_TIMELINE_DATA.games : []).filter(g=>g.key!=="college-football-26");
window.GAME_TIMELINE_DATA.games = DATA;
const GROUP_META = {
  "球类":  {emoji:"⚽", color:"#34c759"},
  "RPG":   {emoji:"⚔️", color:"#af52de"},
  "综合":  {emoji:"🎲", color:"#5ac8fa"},
};
const TYPE_STYLE = {
  "预热":{bg:"#0071e3",tx:"#fff"},
  "上线":{bg:"#1a8f4c",tx:"#fff"},
  "发售":{bg:"#1a8f4c",tx:"#fff"},
  "正式":{bg:"#1a8f4c",tx:"#fff"},
  "赛季":{bg:"#7a5af8",tx:"#fff"},
  "联赛":{bg:"#7a5af8",tx:"#fff"},
  "扩展":{bg:"#b36bd4",tx:"#fff"},
  "删档":{bg:"#d93025",tx:"#fff"},
  "平台":{bg:"#8e8e93",tx:"#fff"},
  "展会":{bg:"#ff9f0a",tx:"#fff"},
  "college-football-26":{
    play:[
      ["🎯 它是什么",["EA 官方大学橄榄球年货（FC27 同引擎姊妹作）","核心玩法：CFUT（大学终极球队）+ Dynasty + Road to Glory","封面：Ryan Williams / Jeremiah Smith"]],
      ["🏈 怎么玩",["收集大学球员卡组 CFUT 阵容 → H2H 在线对战/单人赛季","Dynasty 扮演教练经营球队多年；Road to Glory 扮演球员成长","核心链路：打比赛赚币 → 开包/SBC → 转会市场 → 组大学豪门"]],
      ["🃏 卡片分级",["NIL 星秀卡/大学名校卡/活动促销卡(TOTW等)/金卡","球员卡按学校/位置/评分定价，名校球星卡最贵"]],
      ["📅 节奏",["秋季 NCAA 赛季热度最高，冬季碗赛/全国锦标赛为高峰","年度作品：当前赛季为 26（Madden 前）"]],
    ],
    terms:[
      ["CFUT","大学终极球队，抽卡组队核心玩法"],["CFP","大学橄榄球季后赛"],["NIL","大学球员姓名/肖像权机制(球星特色)"],
      ["Dynasty","教练生涯经营模式"],["Road to Glory","扮演球员的生涯模式"],["H2H","线上对战"],["CFP Coins","大学季后赛金币"],["CF Points","College Football Points 付费点券"]
    ],
    eco:[
      ["💱 货币",["CF Points 官方购买；金币走币市交易","CFUT 金币是第三方交易核心标的"]],
      ["📊 市场热度",["美服热度高（大学橄榄球国民运动）","第三方 ★★★：金币+卡包+账号+代练"]],
      ["💰 MMOEXP 落点",["CFUT 金币为主，CF Points 走官方白名单","代练：CFUT Champions/H2H 段位、Dynasty、Road to Glory","大学名校球星卡是卡价爆点"]],
      ["⚠️ 风险",["EA 查金币交易中高，需分批走量"]],
    ],
    ops:[
      ["🔎 SEO",["词：buy college football 26 coins / cfb 26 ultimate team coins / cfb 26 accounts","内容：NIL 球星盘点、CFUT 组队攻略、Dynasty 玩法指南"]],
      ["🚀 投放",["素材=大学球场盛况+球星视觉；9-12月赛季节高峰"]],
      ["🛒 运营",["发售于 FC27 同周期；赛季节备货 CFUT 金币","符合 NIL 简称口径"]],
      ["🎧 客服 FAQ",["Q:金币到账慢 → A:发货时段说明","Q:CFUT 被封 → A:核验交易流程、不承诺封保"]],
    ]
  },
  "dreadmyst":{
    play:[
      ["🎯 它是什么",["单人/多人 3D MMORPG，免费游玩（Truly Free）","官方无计划付费内容，纯玩家驱动经济","四职业：Paladin 圣骑士/Mage 法师/Ranger 游侠/Cleric 牧师"]],
      ["⚔️ 怎么玩",["选职业 → 打怪刷怪升级 → 副本/PvP/社交","开放式 3D 世界，传统 MMORPG 养成","核心链路：打怪刷材料 → 装备/炼制 → 副本带刷"]],
      ["🃏 特色",["四职业定位互补：坦/法/远/奶","免费模型，无 VIP/付费墙","开发进度较慢（2026-01 上线后放缓）"]],
      ["📅 节奏",["小团队独立开发，更新节奏慢","社区玩家以怀旧尝鲜为主"]],
    ],
    terms:[
      ["Paladin","圣骑士（坦克/近战）"],["Mage","法师（远程施法）"],["Ranger","游侠（远程物理）"],["Cleric","牧师（治疗）"],["Truly Free","官方宣称完全免费、无付费内容"],["Co-op","多人合作"]
    ],
    eco:[
      ["💱 货币",["金币/材料为玩家交易货币","纯玩家经济，无官方售卖"]],
      ["📊 市场热度",["小众独立 MMO，热度平稳偏低","第三方 ★：金/材料代练需求有限"]],
      ["💰 MMOEXP 落点",["金币/材料代练、四职业角色养成","副本带刷(Co-op)"]],
      ["⚠️ 风险",["玩家基数小、需求低，需按需备货","开发放缓，长期关注社区活跃度"]],
    ],
    ops:[
      ["🔎 SEO",["词：dreadmyst gold / dreadmyst boost / dreadmyst leveling","内容：四职业攻略、免费 MMO 推荐"]],
      ["🚀 投放",["素材=职业套装+3D 世界；小众免费 MMO 目标用户"]],
      ["🛒 运营",["轻量运营，按订单备货","重点跟社区更新动态"]],
      ["🎧 客服 FAQ",["Q:游戏还活着吗 → A:服务器在运营、更新放缓","Q:代练安全 → A:全程直播/录屏保障"]],
    ]
  }
};

const MS_DAY = 86400000, MS_HOUR = 3600000;
const TZ_CN = "Asia/Shanghai";           // 中国时区（DY 所在地）
const TZ_DEFAULT = "America/Los_Angeles"; // 游戏发布默认按美西时间，可被 g.tz / ev.tz 覆盖
const pad=n=>String(n).padStart(2,"0");
function uid(){return Math.random().toString(36).slice(2,9);}
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
// 取某时区在指定 UTC 时刻下的标准/DST 偏移（分钟）
function tzOffset(tz, at){
  const wd=new Intl.DateTimeFormat("en-US",{timeZone:tz,hour:"2-digit",hourCycle:"h23"}).formatToParts(at).find(p=>p.type==="hour").value;
  let off=Math.round((at-Date.UTC(at.getUTCFullYear(),at.getUTCMonth(),at.getUTCDate(),wd))/60000);
  if(Math.abs(off)>720){ // 跨 DST 交界落到相邻一天时校正
    const at2=new Date(at.getTime()+(off>0?1:-1)*12*3600000);
    const wd2=new Intl.DateTimeFormat("en-US",{timeZone:tz,hour:"2-digit",hourCycle:"h23"}).formatToParts(at2).find(p=>p.type==="hour").value;
    off=Math.round((at2-Date.UTC(at2.getUTCFullYear(),at2.getUTCMonth(),at2.getUTCDate(),wd2))/60000);
  }
  return off;
}
// 把"某时区当地日期(YYYY-MM-DD) 00:00"转成绝对 UTC 时刻
function localDateToUTC(tz, dateStr){
  if(!dateStr)return null;
  const [y,m,d]=dateStr.split("-").map(Number);
  const guess=Date.UTC(y,(m||1)-1,d||1);
  return new Date(guess-tzOffset(tz,new Date(guess))*60000);
}
// 某时区下的日历字段 {y,m,d,wd}
function partsIn(tz, utcDate){
  const f=new Intl.DateTimeFormat("en-US",{timeZone:tz,year:"numeric",month:"2-digit",day:"2-digit",weekday:"short"}).formatToParts(utcDate);
  const get=t=>f.find(x=>x.type===t).value;
  return {y:+get("year"),m:+get("month"),d:+get("day"),wd:get("weekday")};
}
const WD_CN={Sun:"周日",Mon:"周一",Tue:"周二",Wed:"周三",Thu:"周四",Fri:"周五",Sat:"周六"};
function cnDateStr(utcDate){const p=partsIn(TZ_CN,utcDate);return p.y+"-"+pad(p.m)+"-"+pad(p.d);}
function cnWeekday(utcDate){return WD_CN[partsIn(TZ_CN,utcDate).wd];}
function bjHM(utcDate){
  const f=new Intl.DateTimeFormat("en-US",{timeZone:TZ_CN,hour:"2-digit",minute:"2-digit",hour12:false}).formatToParts(utcDate);
  const get=t=>f.find(x=>x.type===t).value;
  return pad(get("hour"))+":"+get("minute");
}
function cnPad(utcDate){const p=partsIn(TZ_CN,utcDate);return {md:pad(p.m)+"/"+pad(p.d),year:p.y+"年"};}

DATA.forEach(g=>{
  g._id=g.key||uid();
  const gtz=g.tz||TZ_DEFAULT;
  (g.events||[]).forEach(ev=>{
    ev._id=uid();
    ev._start=ev.date;
    ev._end=ev.end_date||ev.date;
    ev._isRange=!!ev.end_date;
    ev._tz=ev.tz||gtz;
    ev._startUTC=localDateToUTC(ev._tz,ev._start);
    ev._endUTC=localDateToUTC(ev._tz,ev._end);
  });
});
function evStatus(ev){
  const now=Date.now();
  if(now>ev._endUTC.getTime())return "done";
  if(now>=ev._startUTC.getTime())return "live";
  return "upcoming";
}
function evTarget(ev,st){
  st=st||evStatus(ev);
  if(st==="live")return new Date(ev._endUTC.getTime()+MS_DAY-1);
  return ev._startUTC;
}

const state={q:""};

/* ---------- 游戏详情三级 playbook（按游戏 key 扩展，未配置走通用模板） ---------- */
/* ---------- 游戏详情四级 playbook（按游戏 key 扩展，未配置走通用模板） ---------- */


const PLAYBOOK={
  "maplestory": {
   "overview": "Nexon 2D 横版 MMO，正式服当前 v271（芙莉莲联动），11 月 v272 主版本 PTS 10/29 开跑；Classic World 怀旧服 10/21 18:00 UTC 开服，Lv100 封顶、四职业两转。F2P + NX 商城。经营重点：Classic 首月 Meso/账号/代练供给，与正式服分区跟价并行。",
   "core": "两条线分开看。Classic 复刻早期体验：Lv10 一转四职业，Lv30 二转十条分支，Lv100 封顶，只有六个 Boss 与 Kerning PQ。正式服是长线版本：六转 HEXA、Star Force（耗 Meso 的装备强化）、潜能、Legion、Link Skill、Arcane/Sacred Power 与周 Boss。两服共享 NX 与账号处罚，进度、经济、职业体系互不相通。",
   "tips": [
    "Classic 首两周先做 Meso 小额分层包，面额与单笔上限待实际供给与成交核定；只用白名单人工货源，按“角色 Lv15 后 24 小时”交易解锁节奏排交付。〔Hermes经营草稿·待运营确认〕",
    "账号先做 Lv30 二转起步号，标明职业分支与世界；不写 3 转、Orbis 等未上线内容，避免交付不符。〔Hermes经营草稿·待运营确认〕",
    "正式服跟价表按 Heroic（装备不可交易、无拍卖行）与 Interactive（可交易）分开建；Heroic 只报价代练与账号。〔Hermes经营草稿·待运营确认〕",
    "所有货源先查账号处罚：GMS 与 Classic 同一账号一封两服，被封过的号不得二次上架。〔Hermes经营草稿·待运营确认〕",
    "NX 代充只按官方商城价折算，Classic 用 NX/Leaf Points，Maple Points 不跨服，报价前先确认买家所在世界。〔Hermes经营草稿·待运营确认〕"
   ],
   "gallery": [
    "assets/maplestory/mscw-keyart.webp",
    "assets/maplestory/mscw-warrior.png",
    "assets/maplestory/mscw-bowman.png",
    "assets/maplestory/mscw-thief.png"
   ],
   "biz": [
    {
     "name": "金币 Meso",
     "star": 5,
     "type": "B2C",
     "focus": true,
     "desc": "〔Hermes经营草稿·待运营确认〕按世界建 SKU：Classic 与正式服 Interactive 服分表；面额分层与单笔上限待实际供给与成交核定，Heroic 服不售 Meso。",
     "why": "Meso 是两服唯一的通用硬通货：Classic 经济从零重建，强化、卷轴、药水、房屋全靠 Meso；正式服 Star Force 与潜能持续消耗 Meso，需求刚性。Heroic 服装备与 Meso 不可跨账号交易，不产生 Meso 订单。",
     "how": "①按世界建立价目表（Classic / Bera / Scania / Luna），Heroic 服屏蔽 Meso SKU；②Classic 首月只做白名单人工货源，单笔交付上限待实际供给与风控核定；③交付前核对买家角色 Lv15 且交易解锁已满 24 小时；④每周用竞品挂单价与到货成本重算挂牌价，不跟无货源的低价。",
     "eff": "判断/待验证：预计本游戏流水第一梯队（具体占比待按订单核定）。Classic 首月客单可能高于正式服常态（估算），毛利受货源价与封号损耗影响；未取有效成本前不设目标毛利率。",
     "opt": "每周一重排面额：小额包拉新、大额包做利润；Classic 币价回落时缩量，官方版本活动前 3 天加库存；连续两周零成交的档位下架。",
     "cmp": [
      [
       "MMOEXP",
       "自有 B2C；本游戏在售范围与交付能力待以当前货架核实",
       "自有"
      ],
      [
       "G2G",
       "已单开 MapleStory Classic World Mesos 类目，C2C 卖家竞价压价",
       "参考对齐"
      ],
      [
       "PlayerAuctions",
       "C2C 托管与争议仲裁，可参考挂牌区间与卖家信用结构",
       "借鉴信任"
      ]
     ],
     "refs": [
      [
       "G2G",
       "C2C",
       "设有 MapleStory 与 MapleStory Classic World Mesos 独立类目，可作价格参照（本轮未取价）"
      ],
      [
       "Eldorado",
       "B2C/C2C",
       "有 Mesos 与账号类目，页面结构可参考（本轮未取价）"
      ]
     ]
    },
    {
     "name": "账号交易",
     "star": 5,
     "type": "B2C",
     "focus": true,
     "desc": "〔Hermes经营草稿·待运营确认〕按 世界×职业分支×等级段 建 SKU：Classic 以 Lv30 二转起步号与 Lv50+ 进度号为主，正式服以高 Legion/六转进度号为主（分层可按实际成交调整）。",
     "why": "Classic 每账号限 3 个角色、二转分支决定后续定位（换分支需重练），买家愿为省时间付费；正式服 Legion 与 Link Skill 要求多角色养成，成品号可省数十小时。账号通常是全品类客单最高的服务。",
     "how": "①Classic 按 Lv30 二转 / Lv50+ / Lv70+ 分层（可按成交调整），标题写明职业分支与世界；②正式服按 Legion 等级、六转进度、核心装备分档；③交付附注册邮箱控制权与官方登录截图，不交付来源不明号；④下架含未上线内容（3 转/Orbis）的描述。",
     "eff": "判断/待验证：客单最高、周转最慢，占流水第二梯队（待按订单核定）；Classic 起步号走量、正式服高进度号做利润。",
     "opt": "版本更新后 48 小时内重估在售号；超过 21 天未售打折或拆装备另售；每条 SKU 保留登录与装备截图作为争议凭证。",
     "cmp": [
      [
       "MMOEXP",
       "自有 B2C；本游戏在售范围与凭证方式待核",
       "自有"
      ],
      [
       "Eldorado",
       "账号类目按游戏/平台分区，筛选维度细",
       "参考对齐"
      ],
      [
       "PlayerAuctions",
       "争议仲裁与卖家评级可降低大额纠纷",
       "借鉴信任"
      ]
     ],
     "refs": [
      [
       "Eldorado",
       "B2C/C2C",
       "有 MapleStory Accounts 类目，可参考分区与筛选维度（本轮未取价）"
      ]
     ]
    },
    {
     "name": "代练（升级/Boss/联盟）",
     "star": 4,
     "type": "B2C",
     "focus": false,
     "desc": "〔Hermes经营草稿·待运营确认〕Classic 做 Lv1-100 分段升级与六 Boss 首杀；正式服做 Legion/Link 养成与周 Boss。",
     "why": "Classic 升到 Lv100 需要长时间刷怪，二转节点与 Boss 首杀有明确交付目标；正式服 Legion 需要多角色堆等级，属于可标准化的长周期服务。",
     "how": "①Classic 拆 1-30/30-50/50-70/70-100 四段报价；②正式服按 Legion 目标等级与角色数报价；③全程录屏/直播留证，注明不代管账号密码以外的信息；④封号即停并如实告知，不承诺解封。",
     "eff": "走量型服务，客单低于账号、频次高于账号（待按订单核定）。",
     "opt": "按交付时长与封号率调整接单量；版本活动（如成长活动）期间加价并限单。",
     "cmp": [
      [
       "U7BUY",
       "有 MapleStory 代练/联盟类目，按区服与目标分段",
       "参考对齐"
      ]
     ],
     "refs": [
      [
       "U7BUY",
       "C2C",
       "有 MapleStory boosting/legion 类目，可参考分段报价方式（本轮未取价）"
      ]
     ]
    },
    {
     "name": "装备与道具",
     "star": 4,
     "type": "B2C",
     "focus": false,
     "desc": "〔Hermes经营草稿·待运营确认〕Classic 卖卷轴、强化材料与稀有掉落；正式服卖潜能装备、强化材料与 Boss 掉落。",
     "why": "Classic 装备提升依赖卷轴与强化，失败会毁装备，材料是持续消耗品；正式服潜能与 Star Force 决定装备价值，极品词条溢价高。",
     "how": "①Classic 按“卷轴/材料/成品”三类上架，标成功率与失败后果；②正式服按部位与潜能词条挂牌，附装备截图；③套装与单件分开定价；④不与账号混卖，避免交付口径混乱。",
     "eff": "单品客单低、复购高，适合做加购与凑单（待按订单核定）。",
     "opt": "每周按成交价更新；版本前囤消耗品，版本后 2 周清滞销。",
     "cmp": [
      [
       "G2G",
       "C2C 装备/材料按服务器分区，价格透明",
       "参考对齐"
      ]
     ],
     "refs": [
      [
       "G2G",
       "C2C",
       "装备与材料类目按服务器分区，可作价格参照（本轮未取价）"
      ]
     ]
    },
    {
     "name": "NX 代充",
     "star": 3,
     "type": "B2C",
     "focus": false,
     "desc": "〔Hermes经营草稿·待运营确认〕官方 Cash Shop 点卡/礼品代充：Classic 用 NX 与 Leaf Points，正式服用 NX 与 Maple Points。",
     "why": "两服共享 NX 余额，但 Maple Points 不跨服、Leaf Points 只在 Classic 使用；买家常混淆，代充有明确的信息服务价值。",
     "how": "①按官方商城价折算，标明到账方式与时差；②下单前确认世界与货币类型；③只做官方渠道，不接低价黑卡；④保留订单号与到账截图。",
     "eff": "低毛利导流品类，主要作用是带动账号/Meso 复购（待按订单核定）。",
     "opt": "只做官方价 + 固定服务费；黑卡价差不接，避免连带封号。",
     "cmp": [],
     "refs": [
      [
       "官方 Cash Shop",
       "官方",
       "NX 价格与道具以官方商城为准（Classic 与正式服共享 NX 余额）"
      ]
     ]
    },
    {
     "name": "账号租赁",
     "star": 1,
     "type": "B2C",
     "focus": false,
     "desc": "〔Hermes经营草稿·待运营确认〕不建议主推：账号共享违反 Nexon ToS，且 GMS 与 Classic 处罚互通，一封两服。",
     "why": "",
     "how": "",
     "eff": "",
     "opt": "",
     "cmp": [],
     "refs": [
      [
       "Nexon Banning Guidelines",
       "官方",
       "Account Sharing 属可处罚项，处罚跨 GMS/Classic 生效"
      ]
     ]
    }
   ],
   "dept": [
    [
     "产品",
     "把 Classic 与正式服做成两个货架：Classic 首屏放 Lv30 起步号、Meso 小额包与 1-100 代练；正式服放 Meso 大额包与 Legion 代练；同页标注世界与不可交易规则。（Hermes经营草稿·待运营确认）"
    ],
    [
     "设计",
     "首屏用官方 Classic 四职业立绘区分分支，标注 Lv100 封顶与六 Boss；正式服卡片用 Star Force/HEXA 术语，不把两服机制画在同一张图里。（Hermes经营草稿·待运营确认）"
    ],
    [
     "引流",
     "内容分两簇：Classic（classic world mesos / job builds / Lv100 guide）与正式服（maplestory mesos / legion / link skill）；每篇只挂对应世界的货架 CTA。（Hermes经营草稿·待运营确认）"
    ],
    [
     "投放",
     "SEM 高意向词 buy maplestory mesos、maplestory classic mesos、maplestory account；素材用官方职业立绘与 Boss 画面；负词 free/hack/bot/generator。（Hermes经营草稿·待运营确认）"
    ],
    [
     "私域",
     "建 Classic 开服群，按世界与职业分支分频道，播报官方维护、活动与到货；不做站内喊话引流，避免设备/IP 关联封禁。（Hermes经营草稿·待运营确认）"
    ],
    [
     "邮件",
     "对历史 Meso 买家分两封：Classic 开服首月权益、正式服 v272 前备货提醒；附世界选择指引与交易解锁条件。（Hermes经营草稿·待运营确认）"
    ],
    [
     "广告",
     "站内不投 Meso 广告（Ad Promoting 属永久封禁项）；只在自有站与合规渠道投放，文案不承诺防封。（Hermes经营草稿·待运营确认）"
    ],
    [
     "技术",
     "做世界级价目与库存看板：Classic/Interactive/Heroic 分列，Heroic 自动屏蔽 Meso SKU；接官方维护公告做交付时段提示。（Hermes经营草稿·待运营确认）"
    ],
    [
     "生产",
     "Classic 首月只走人工/白名单打金，禁止脚本多开；正式服 Heroic 不做 Meso 生产；每批货源记录账号与封禁回执。（Hermes经营草稿·待运营确认）"
    ]
   ]
  },
  "aion2":{"overview":"NCSOFT的MMORPG以角色养成、副本协作与阵营世界为核心；国际服与各地区进度需分开，旧AION职业机制不可直接沿用。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选择职业与地区→推进任务与养成→组队挑战副本→获取装备并调整技能配置→挑战更高目标；团队里坦克、治疗、输出与辅助承担不同职责。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。Global与韩台服补丁、技能名称与数值不同；旧深度攻略保留作参考，不宣称本周最优。","tips":["〔Hermes经营草稿·待运营确认〕先核对 AION2 Global；韩服/台服与旧AION分区，围绕 八职业组队、副本与Stigma配置 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Kinah与付费资源分开；交易限制按地区和物品状态核对 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 八职业组队、副本与Stigma配置 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["assets/aion2/aion2_scene_war.jpg","assets/aion2/aion2_logo_art.jpg","assets/aion2/aion2_gamplay.jpg","assets/aion2/aion2_key_art.jpg"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕AION 2：Kinah与付费资源分开；交易限制按地区和物品状态核对。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Kinah与付费资源分开；交易限制按地区和物品状态核对 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 AION2 Global；韩服/台服与旧AION分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 八职业组队、副本与Stigma配置 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://aion2.plaync.com/en-us/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕AION 2：守护星 / 治愈星。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：守护星 / 治愈星 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 AION2 Global；韩服/台服与旧AION分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 八职业组队、副本与Stigma配置 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://aion2.plaync.com/en-us/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕AION 2：八职业组队、副本与Stigma配置。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：八职业组队、副本与Stigma配置 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 AION2 Global；韩服/台服与旧AION分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 八职业组队、副本与Stigma配置 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://aion2.plaync.com/en-us/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕AION 2：AION2 Global；韩服/台服与旧AION分区。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：AION2 Global；韩服/台服与旧AION分区 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 AION2 Global；韩服/台服与旧AION分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 八职业组队、副本与Stigma配置 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://aion2.plaync.com/en-us/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 AION2 Global；韩服/台服与旧AION分区 与 Kinah与付费资源分开；交易限制按地区和物品状态核对 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 AION 2 官方图库做内部说明，明确 既有官方图片资产，沿原出处保留，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 八职业组队、副本与Stigma配置 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Kinah、Stigma 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 AION2 Global；韩服/台服与旧AION分区 记录玩家问题，将 八职业组队、副本与Stigma配置 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 AION 2 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Kinah与付费资源分开；交易限制按地区和物品状态核对 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 AION 2 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 守护星、治愈星 及 八职业组队、副本与Stigma配置 列验收目标；交付能力、时效与成本仍须实际核定。"]]},
  "poe2":{"overview":"GGG刷装ARPG通过技能宝石与装备构筑成长；官方已公告1.0于12月11日推出，未来Duelist不能当作当前已开放职业。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选当前已开放职业→剧情与装备成长→组合主动、辅助宝石和天赋→挑战终局→调整构筑与资源；联盟、永久、专家和自力模式的经济边界分开。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。PoE1与PoE2完全分开；商店完整规划的十二职业不等于当前全部可玩。Duelist为1.0公告内容。","tips":["〔Hermes经营草稿·待运营确认〕先核对 PoE2 Early Access当前；1.0 12/11为已公告未来节点，围绕 技能宝石、Ascendancy与终局构筑 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 通货道具而非单一金币；Divine、Exalted等按实际版本核对 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 技能宝石、Ascendancy与终局构筑 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2694490/f4676d0b868f78aef63d15833a1d96afc76dc8d2/ss_f4676d0b868f78aef63d15833a1d96afc76dc8d2.1920x1080.jpg?t=1787697213","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2694490/1ce58962d3ffb1a824a42dd2ca0ead64c7597fdf/ss_1ce58962d3ffb1a824a42dd2ca0ead64c7597fdf.1920x1080.jpg?t=1787697213","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2694490/07c21f3e884059d85bc2ed0213d71cd99a5499b5/ss_07c21f3e884059d85bc2ed0213d71cd99a5499b5.1920x1080.jpg?t=1787697213","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2694490/e8d9749bf7885a38c2db8c4ba64e55fd376b4715/ss_e8d9749bf7885a38c2db8c4ba64e55fd376b4715.1920x1080.jpg?t=1787697213"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile 2：通货道具而非单一金币；Divine、Exalted等按实际版本核对。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：通货道具而非单一金币；Divine、Exalted等按实际版本核对 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE2 Early Access当前；1.0 12/11为已公告未来节点 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能宝石、Ascendancy与终局构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/forum/view-thread/3999509"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile 2：战士 / 游侠。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：战士 / 游侠 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE2 Early Access当前；1.0 12/11为已公告未来节点 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能宝石、Ascendancy与终局构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/forum/view-thread/3999509"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile 2：技能宝石、Ascendancy与终局构筑。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：技能宝石、Ascendancy与终局构筑 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE2 Early Access当前；1.0 12/11为已公告未来节点 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能宝石、Ascendancy与终局构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/forum/view-thread/3999509"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile 2：PoE2 Early Access当前；1.0 12/11为已公告未来节点。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：PoE2 Early Access当前；1.0 12/11为已公告未来节点 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE2 Early Access当前；1.0 12/11为已公告未来节点 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能宝石、Ascendancy与终局构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/forum/view-thread/3999509"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 PoE2 Early Access当前；1.0 12/11为已公告未来节点 与 通货道具而非单一金币；Divine、Exalted等按实际版本核对 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Path of Exile 2 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 技能宝石、Ascendancy与终局构筑 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Skill Gem、Support Gem 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 PoE2 Early Access当前；1.0 12/11为已公告未来节点 记录玩家问题，将 技能宝石、Ascendancy与终局构筑 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Path of Exile 2 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 通货道具而非单一金币；Divine、Exalted等按实际版本核对 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Path of Exile 2 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 战士、游侠 及 技能宝石、Ascendancy与终局构筑 列验收目标；交付能力、时效与成本仍须实际核定。"]]},
  "diablo4":{"overview":"刷装ARPG通过技能、装备和终局挑战形成循环；Lord of Hatred资料片带来Paladin与Warlock，不能继续只列旧六职业。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选职业和规则集→剧情或赛季成长→获取装备与构筑联动→挑战终局内容→按掉落调整技能和装备；赛季、永恒与专家角色的资产和目标分开看。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。本体、Vessel of Hatred、Lord of Hatred及赛季权限分开；职业强度须按具体补丁复核。","tips":["〔Hermes经营草稿·待运营确认〕先核对 D4本体与资料片；赛季/永恒/专家模式分区，围绕 赛季构筑、终局掉落与交易限制 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Gold、材料与Platinum分开；绑定装备不能按可交易处理 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 赛季构筑、终局掉落与交易限制 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2344520/8512b560be0ddef49cb0da366b7d2ddf5df18cab/ss_8512b560be0ddef49cb0da366b7d2ddf5df18cab.1920x1080.jpg?t=1789491624","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2344520/24952fc1c8779c9a7a555c01489c76f9814f70a7/ss_24952fc1c8779c9a7a555c01489c76f9814f70a7.1920x1080.jpg?t=1789491624","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2344520/7eda1d661ffde2750d56517e1a46406f340675e5/ss_7eda1d661ffde2750d56517e1a46406f340675e5.1920x1080.jpg?t=1789491624","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2344520/38d64c37bf2e84bbec5138cf114529eada712ebc/ss_38d64c37bf2e84bbec5138cf114529eada712ebc.1920x1080.jpg?t=1789491624"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Diablo IV：Gold、材料与Platinum分开；绑定装备不能按可交易处理。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Gold、材料与Platinum分开；绑定装备不能按可交易处理 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D4本体与资料片；赛季/永恒/专家模式分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 赛季构筑、终局掉落与交易限制 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://diablo4.blizzard.com/en-us/lord-of-hatred"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Diablo IV：野蛮人 / 法师。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：野蛮人 / 法师 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D4本体与资料片；赛季/永恒/专家模式分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 赛季构筑、终局掉落与交易限制 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://diablo4.blizzard.com/en-us/lord-of-hatred"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Diablo IV：赛季构筑、终局掉落与交易限制。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：赛季构筑、终局掉落与交易限制 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D4本体与资料片；赛季/永恒/专家模式分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 赛季构筑、终局掉落与交易限制 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://diablo4.blizzard.com/en-us/lord-of-hatred"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Diablo IV：D4本体与资料片；赛季/永恒/专家模式分区。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：D4本体与资料片；赛季/永恒/专家模式分区 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D4本体与资料片；赛季/永恒/专家模式分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 赛季构筑、终局掉落与交易限制 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://diablo4.blizzard.com/en-us/lord-of-hatred"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 D4本体与资料片；赛季/永恒/专家模式分区 与 Gold、材料与Platinum分开；绑定装备不能按可交易处理 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Diablo IV 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 赛季构筑、终局掉落与交易限制 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Gold、Platinum 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 D4本体与资料片；赛季/永恒/专家模式分区 记录玩家问题，将 赛季构筑、终局掉落与交易限制 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Diablo IV 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Gold、材料与Platinum分开；绑定装备不能按可交易处理 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Diablo IV 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 野蛮人、法师 及 赛季构筑、终局掉落与交易限制 列验收目标；交付能力、时效与成本仍须实际核定。"]]},
  "ea-sports-fc":{"overview":"足球模拟与阵容收集并行；Ultimate Team、Career 与 Clubs 是不同进度线，不能把单机阵容当可交易卡。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选模式与平台→踢比赛或完成目标→获得奖励→在 Ultimate Team 调整球员、化学反应与战术→继续对局；Career 和 Clubs 的角色成长另算。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。FC26/FC27、主机/PC/移动版均分开；不因同名球员就认定同一张卡或同一交易池。","tips":["〔Hermes经营草稿·待运营确认〕先核对 FC27主机/PC；FC26仅历史对照，Mobile分开，围绕 SBC、Objectives 与 Evolution 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 FUT Coins / FC Points；金币与付费点数不互换概念 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 SBC、Objectives 与 Evolution 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["assets/ea-sports-fc/fc27_hero_wide.jpg","assets/ea-sports-fc/fc27_banner_wide.jpg","assets/ea-sports-fc/fc27_scene_war.jpg","assets/covers/ea-sports-fc.jpg"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕EA SPORTS FC：FUT Coins / FC Points；金币与付费点数不互换概念。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：FUT Coins / FC Points；金币与付费点数不互换概念 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 FC27主机/PC；FC26仅历史对照，Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 SBC、Objectives 与 Evolution 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-fc/fc-27"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕EA SPORTS FC：前锋 / 中场。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：前锋 / 中场 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 FC27主机/PC；FC26仅历史对照，Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 SBC、Objectives 与 Evolution 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-fc/fc-27"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕EA SPORTS FC：SBC、Objectives 与 Evolution。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：SBC、Objectives 与 Evolution 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 FC27主机/PC；FC26仅历史对照，Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 SBC、Objectives 与 Evolution 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-fc/fc-27"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕EA SPORTS FC：FC27主机/PC；FC26仅历史对照，Mobile分开。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：FC27主机/PC；FC26仅历史对照，Mobile分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 FC27主机/PC；FC26仅历史对照，Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 SBC、Objectives 与 Evolution 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-fc/fc-27"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 FC27主机/PC；FC26仅历史对照，Mobile分开 与 FUT Coins / FC Points；金币与付费点数不互换概念 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 EA SPORTS FC 官方图库做内部说明，明确 既有官方图片资产，沿原出处保留，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 SBC、Objectives 与 Evolution 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Ultimate Team、FUT Coins 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 FC27主机/PC；FC26仅历史对照，Mobile分开 记录玩家问题，将 SBC、Objectives 与 Evolution 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 EA SPORTS FC 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 FUT Coins / FC Points；金币与付费点数不互换概念 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 EA SPORTS FC 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 前锋、中场 及 SBC、Objectives 与 Evolution 列验收目标；交付能力、时效与成本仍须实际核定。"]]}
,"mlb-the-show-26":{"overview":"棒球模拟包含 Diamond Dynasty 卡牌阵容、Road to the Show 生涯和 Franchise 球队经营；同名球员不同卡版不能混同。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选择模式→完成投打与守备对局→获取节目和目标奖励→补强 Diamond Dynasty 阵容或推进生涯；社区市场的买卖报价与实际成交分开看。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。26与25分开；官方文章确认26有WBC内容、Mini-seasons更新，未核活动奖励不写为当前开放。","tips":["〔Hermes经营草稿·待运营确认〕先核对 MLB The Show 26；DD/RTTS/Franchise分别说明，围绕 Diamond Dynasty Programs 与 Collections 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Stubs；不把卡牌、XP与购买货币视为同一资产 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 Diamond Dynasty Programs 与 Collections 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://blog.playstation.com/tachyon/2026/02/1754b1ce345443c95159ace9a2e2e57a82a6c0f8.jpg","https://media.theshow.com/wp-content/uploads/2026/01/27081033/MLBTS26_ANNOUNCE-PINSTRIPES-1024x1024.png","https://media.theshow.com/wp-content/uploads/2026/03/12205858/MLB26-Judge-Walk-Off-16x9-001-BN-1-1024x576.png","https://media.theshow.com/wp-content/uploads/2026/03/12170220/MLBTS26_16x9_PS_XB_NS_4UP_DDE_STE_BEAUTY_SHOT_SOCIAL-21-1024x575.png"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕MLB The Show 26：Stubs；不把卡牌、XP与购买货币视为同一资产。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Stubs；不把卡牌、XP与购买货币视为同一资产 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 MLB The Show 26；DD/RTTS/Franchise分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Diamond Dynasty Programs 与 Collections 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://blog.playstation.com/2026/02/03/mlb-the-show-26-gameplay-revealed/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕MLB The Show 26：先发投手 / 后援投手。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：先发投手 / 后援投手 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 MLB The Show 26；DD/RTTS/Franchise分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Diamond Dynasty Programs 与 Collections 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://blog.playstation.com/2026/02/03/mlb-the-show-26-gameplay-revealed/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕MLB The Show 26：Diamond Dynasty Programs 与 Collections。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：Diamond Dynasty Programs 与 Collections 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 MLB The Show 26；DD/RTTS/Franchise分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Diamond Dynasty Programs 与 Collections 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://blog.playstation.com/2026/02/03/mlb-the-show-26-gameplay-revealed/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕MLB The Show 26：MLB The Show 26；DD/RTTS/Franchise分别说明。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：MLB The Show 26；DD/RTTS/Franchise分别说明 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 MLB The Show 26；DD/RTTS/Franchise分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Diamond Dynasty Programs 与 Collections 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://blog.playstation.com/2026/02/03/mlb-the-show-26-gameplay-revealed/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 MLB The Show 26；DD/RTTS/Franchise分别说明 与 Stubs；不把卡牌、XP与购买货币视为同一资产 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 MLB The Show 26 官方图库做内部说明，明确 MLB26官方宣传图；不是交付截图，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 Diamond Dynasty Programs 与 Collections 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Diamond Dynasty、Stubs 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 MLB The Show 26；DD/RTTS/Franchise分别说明 记录玩家问题，将 Diamond Dynasty Programs 与 Collections 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 MLB The Show 26 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Stubs；不把卡牌、XP与购买货币视为同一资产 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 MLB The Show 26 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 先发投手、后援投手 及 Diamond Dynasty Programs 与 Collections 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"college-football-27":{"overview":"大学橄榄球模拟围绕学校阵容、战术与赛事展开；College Ultimate Team、Dynasty 与个人生涯不能共用一套交易口径。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选学校或模式→熟悉进攻防守战术→打比赛完成目标→积累模式奖励或推进 Dynasty 招募与赛季；CUT卡牌养成与学校真实球员评分分开记录。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。只使用27对应公告；不把Mobile活动、26卡牌或现实球队排名当成27主机卡牌能力。","tips":["〔Hermes经营草稿·待运营确认〕先核对 CFB27主机/PC资料；College Football Mobile独立，围绕 College Ultimate Team、Dynasty与Road to Glory 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 CUT Coins / College Football Points；移动版货币另核 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 College Ultimate Team、Dynasty与Road to Glory 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4032350/c31f57ca043f04e2cdd987cef6773f01675455b7/ss_c31f57ca043f04e2cdd987cef6773f01675455b7.1920x1080.jpg?t=1790875781","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4032350/e873d4faa1ed67d41d9e212e7e4f20d3ed581e7c/ss_e873d4faa1ed67d41d9e212e7e4f20d3ed581e7c.1920x1080.jpg?t=1790875781","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4032350/23049cf2d6ed29b1351528e0b243458b363abf35/ss_23049cf2d6ed29b1351528e0b243458b363abf35.1920x1080.jpg?t=1790875781","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4032350/86b646415b0fa16e6c14b846cf26f2a70e876418/ss_86b646415b0fa16e6c14b846cf26f2a70e876418.1920x1080.jpg?t=1790875781"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕College Football 27：CUT Coins / College Football Points；移动版货币另核。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：CUT Coins / College Football Points；移动版货币另核 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB27主机/PC资料；College Football Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 College Ultimate Team、Dynasty与Road to Glory 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕College Football 27：四分卫 / 接球手。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：四分卫 / 接球手 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB27主机/PC资料；College Football Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 College Ultimate Team、Dynasty与Road to Glory 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕College Football 27：College Ultimate Team、Dynasty与Road to Glory。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：College Ultimate Team、Dynasty与Road to Glory 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB27主机/PC资料；College Football Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 College Ultimate Team、Dynasty与Road to Glory 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕College Football 27：CFB27主机/PC资料；College Football Mobile独立。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：CFB27主机/PC资料；College Football Mobile独立 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB27主机/PC资料；College Football Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 College Ultimate Team、Dynasty与Road to Glory 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 CFB27主机/PC资料；College Football Mobile独立 与 CUT Coins / College Football Points；移动版货币另核 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 College Football 27 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 College Ultimate Team、Dynasty与Road to Glory 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 CUT、Coins 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 CFB27主机/PC资料；College Football Mobile独立 记录玩家问题，将 College Ultimate Team、Dynasty与Road to Glory 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 College Football 27 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 CUT Coins / College Football Points；移动版货币另核 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 College Football 27 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 四分卫、接球手 及 College Ultimate Team、Dynasty与Road to Glory 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"college-football-26":{"overview":"保留26代的大学橄榄球玩法与术语资料，供旧订单和历史内容对照；不把27或Mobile的新机制倒写为26的能力。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"先确认玩家使用26→区分 CUT、Dynasty 与 Road to Glory→按对应模式查奖励与阵容→处理旧版问题；历史版本资料不能作为27商品或现价依据。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。此条只作旧版知识与售后定位；是否仍有在线模式、货源与可售服务须核当前官方状态和原业务配置。","tips":["〔Hermes经营草稿·待运营确认〕先核对 CFB26历史资料条目；不代表当前主推商品，围绕 26版CUT与Dynasty历史资料 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 CFB26 CUT Coins / Points；不与27混池 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 26版CUT与Dynasty历史资料 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://drop-assets.ea.com/images/7lzfTo0q4cnusitIWc0dld/3b1bf7827b1198317ece7828a2726b0a/EA_CFB26_Standard_KeyArt_16-9.jpg","https://drop-assets.ea.com/images/kE5PxYzN3CSpXohORKqeP/138e622067369116404e2a2007a1f514/EAS_CFB26_LOGO_PRIMARY_WHT.png","https://drop-assets.ea.com/images/LzTMQLWJ0pwlWNFRT1y6M/b4dda8b81130dd86dface8a80ab6655f/CFB26_WEB0-DLX-KeyArt_Image_2048x1536.jpg","https://drop-assets.ea.com/images/49urZu0WbVtPItt1ZQTSEY/2e455f46cd0dec868d8c556c8bc3d9ec/CFB26_WEB0-DLX-KeyArt_Image_1536x2048.jpg"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕College Football 26：CFB26 CUT Coins / Points；不与27混池。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：CFB26 CUT Coins / Points；不与27混池 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB26历史资料条目；不代表当前主推商品 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 26版CUT与Dynasty历史资料 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football/college-football-26"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕College Football 26：四分卫 / 接球手。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：四分卫 / 接球手 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB26历史资料条目；不代表当前主推商品 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 26版CUT与Dynasty历史资料 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football/college-football-26"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕College Football 26：26版CUT与Dynasty历史资料。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：26版CUT与Dynasty历史资料 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB26历史资料条目；不代表当前主推商品 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 26版CUT与Dynasty历史资料 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football/college-football-26"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕College Football 26：CFB26历史资料条目；不代表当前主推商品。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：CFB26历史资料条目；不代表当前主推商品 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 CFB26历史资料条目；不代表当前主推商品 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 26版CUT与Dynasty历史资料 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/ea-sports-college-football/college-football-26"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 CFB26历史资料条目；不代表当前主推商品 与 CFB26 CUT Coins / Points；不与27混池 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 College Football 26 官方图库做内部说明，明确 26代官方宣传素材；不代表27代玩法，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 26版CUT与Dynasty历史资料 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 CUT、Coins 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 CFB26历史资料条目；不代表当前主推商品 记录玩家问题，将 26版CUT与Dynasty历史资料 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 College Football 26 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 CFB26 CUT Coins / Points；不与27混池 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 College Football 26 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 四分卫、接球手 及 26版CUT与Dynasty历史资料 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"madden-nfl":{"overview":"NFL橄榄球模拟以战术执行和阵容建设为核心；MUT、Franchise与个人生涯服务不同目标，金币不能被写成全模式通货。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选择MUT或生涯模式→练习进攻防守战术→比赛与目标奖励→补强球员卡、阵型或球队名单→继续赛季；MUT市场与Franchise交易不是同一系统。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。26/27和Mobile分区；官方当前27信息包含Franchise Persona Engine，不能把Mobile促销映射成主机MUT促销。","tips":["〔Hermes经营草稿·待运营确认〕先核对 Madden27为当前资料；Madden26与Mobile分开，围绕 MUT Programs、Challenges与Franchise 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 MUT Coins / Madden Points；训练资源不等于金币 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 MUT Programs、Challenges与Franchise 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3940610/38d51293b4c35649078b98fcfb400136edf1975a/ss_38d51293b4c35649078b98fcfb400136edf1975a.1920x1080.jpg?t=1792087154","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3940610/89514e0259f1e8a7b068158180fec811b9ab87c4/ss_89514e0259f1e8a7b068158180fec811b9ab87c4.1920x1080.jpg?t=1792087154","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3940610/d25b9426498e06f19e9cfe85462627d3cabe3b31/ss_d25b9426498e06f19e9cfe85462627d3cabe3b31.1920x1080.jpg?t=1792087154","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3940610/34588453e785e37518c3e448c91563c25ea0de95/ss_34588453e785e37518c3e448c91563c25ea0de95.1920x1080.jpg?t=1792087154"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Madden NFL：MUT Coins / Madden Points；训练资源不等于金币。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：MUT Coins / Madden Points；训练资源不等于金币 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Madden27为当前资料；Madden26与Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MUT Programs、Challenges与Franchise 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/madden-nfl"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Madden NFL：四分卫 / 跑卫。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：四分卫 / 跑卫 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Madden27为当前资料；Madden26与Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MUT Programs、Challenges与Franchise 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/madden-nfl"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Madden NFL：MUT Programs、Challenges与Franchise。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：MUT Programs、Challenges与Franchise 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Madden27为当前资料；Madden26与Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MUT Programs、Challenges与Franchise 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/madden-nfl"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Madden NFL：Madden27为当前资料；Madden26与Mobile分开。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：Madden27为当前资料；Madden26与Mobile分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Madden27为当前资料；Madden26与Mobile分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MUT Programs、Challenges与Franchise 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ea.com/games/madden-nfl"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 Madden27为当前资料；Madden26与Mobile分开 与 MUT Coins / Madden Points；训练资源不等于金币 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Madden NFL 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 MUT Programs、Challenges与Franchise 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 MUT、Coins 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 Madden27为当前资料；Madden26与Mobile分开 记录玩家问题，将 MUT Programs、Challenges与Franchise 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Madden NFL 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 MUT Coins / Madden Points；训练资源不等于金币 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Madden NFL 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 四分卫、跑卫 及 MUT Programs、Challenges与Franchise 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"nba-2k":{"overview":"篮球模拟把 MyTEAM 卡牌收集、MyCAREER 自建球员与 MyNBA 球队经营分开；MT、VC与球员卡并非同一种资产。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选择模式→进行攻防比赛与目标任务→积累对应奖励→调整MyTEAM卡牌阵容或MyCAREER球员构筑→继续比赛；两个模式的成长和货币分别核对。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。2K26、2K27、Mobile不混写；卡版、主机代际与平台必须明确。","tips":["〔Hermes经营草稿·待运营确认〕先核对 NBA 2K27；2K26与Mobile独立，围绕 MyTEAM阵容与MyCAREER构筑 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 MT / VC；不同模式用途与平台限制分别核实 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 MyTEAM阵容与MyCAREER构筑 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4356430/0202201bff9e57adf4913e9c8a21062c730e0b27/ss_0202201bff9e57adf4913e9c8a21062c730e0b27.1920x1080.jpg?t=1792163139","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4356430/2a04508bf934834c93cfe5c91f27f45d3043a83d/ss_2a04508bf934834c93cfe5c91f27f45d3043a83d.1920x1080.jpg?t=1792163139","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4356430/57773a1574208a10b2a5a12fdf3e0be991461475/ss_57773a1574208a10b2a5a12fdf3e0be991461475.1920x1080.jpg?t=1792163139","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4356430/8650f68a3903425f66263a256aa1e010b2c80334/ss_8650f68a3903425f66263a256aa1e010b2c80334.1920x1080.jpg?t=1792163139"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕NBA 2K：MT / VC；不同模式用途与平台限制分别核实。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：MT / VC；不同模式用途与平台限制分别核实 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 NBA 2K27；2K26与Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MyTEAM阵容与MyCAREER构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://support.nba2k.com/hc/en-us/articles/54276003253907-NBA-2K27-Game-Mode-Breakdown"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕NBA 2K：控卫 / 分卫。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：控卫 / 分卫 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 NBA 2K27；2K26与Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MyTEAM阵容与MyCAREER构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://support.nba2k.com/hc/en-us/articles/54276003253907-NBA-2K27-Game-Mode-Breakdown"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕NBA 2K：MyTEAM阵容与MyCAREER构筑。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：MyTEAM阵容与MyCAREER构筑 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 NBA 2K27；2K26与Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MyTEAM阵容与MyCAREER构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://support.nba2k.com/hc/en-us/articles/54276003253907-NBA-2K27-Game-Mode-Breakdown"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕NBA 2K：NBA 2K27；2K26与Mobile独立。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：NBA 2K27；2K26与Mobile独立 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 NBA 2K27；2K26与Mobile独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 MyTEAM阵容与MyCAREER构筑 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://support.nba2k.com/hc/en-us/articles/54276003253907-NBA-2K27-Game-Mode-Breakdown"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 NBA 2K27；2K26与Mobile独立 与 MT / VC；不同模式用途与平台限制分别核实 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 NBA 2K 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 MyTEAM阵容与MyCAREER构筑 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 MyTEAM、MT 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 NBA 2K27；2K26与Mobile独立 记录玩家问题，将 MyTEAM阵容与MyCAREER构筑 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 NBA 2K 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 MT / VC；不同模式用途与平台限制分别核实 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 NBA 2K 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 控卫、分卫 及 MyTEAM阵容与MyCAREER构筑 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"dark-and-darker":{"overview":"第一人称地牢撤离冒险把PvE、遭遇战和带出战利品结合；角色职业与装备配置影响组队职责，成功撤离才形成有效收获。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"配装并确定队伍分工→进入地牢搜集战利品→处理怪物与其他玩家→寻找撤离路线→带回仓库再配置；失败损失与模式准入条件需要事先说明。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。免费与Legendary资格、Normal与High-Roller的功能不同；补丁会改技能，旧数值不能当当前事实。","tips":["〔Hermes经营草稿·待运营确认〕先核对 当前PC版；Normal与High-Roller分别说明，围绕 地牢撤离、职业组队与仓库管理 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Gold、战利品与付费资格分开；市场权限以当前账号状态为准 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 地牢撤离、职业组队与仓库管理 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2016590/ss_097d49c2dde8a6591353358021ee8b16a0fde989.1920x1080.jpg?t=1791275491","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2016590/ss_c04ed9995586110775b5eaf37ea0a9ba0de37919.1920x1080.jpg?t=1791275491","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2016590/ss_72d5b1c81146bba79b650cb481e26717ddac775f.1920x1080.jpg?t=1791275491","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2016590/ss_4e706a25e26920bcae7b683dcfc9be8d79de4320.1920x1080.jpg?t=1791275491"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Dark and Darker：Gold、战利品与付费资格分开；市场权限以当前账号状态为准。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Gold、战利品与付费资格分开；市场权限以当前账号状态为准 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前PC版；Normal与High-Roller分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 地牢撤离、职业组队与仓库管理 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2016590/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dark and Darker：战士 / 牧师。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：战士 / 牧师 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前PC版；Normal与High-Roller分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 地牢撤离、职业组队与仓库管理 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2016590/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dark and Darker：地牢撤离、职业组队与仓库管理。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：地牢撤离、职业组队与仓库管理 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前PC版；Normal与High-Roller分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 地牢撤离、职业组队与仓库管理 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2016590/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dark and Darker：当前PC版；Normal与High-Roller分别说明。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：当前PC版；Normal与High-Roller分别说明 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前PC版；Normal与High-Roller分别说明 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 地牢撤离、职业组队与仓库管理 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2016590/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 当前PC版；Normal与High-Roller分别说明 与 Gold、战利品与付费资格分开；市场权限以当前账号状态为准 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Dark and Darker 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 地牢撤离、职业组队与仓库管理 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Extraction、Stash 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 当前PC版；Normal与High-Roller分别说明 记录玩家问题，将 地牢撤离、职业组队与仓库管理 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Dark and Darker 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Gold、战利品与付费资格分开；市场权限以当前账号状态为准 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Dark and Darker 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 战士、牧师 及 地牢撤离、职业组队与仓库管理 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"poe1":{"overview":"初代PoE围绕宝石、天赋、装备和地图终局构筑；七个基础职业与各自升华共同影响玩法，独立于PoE2的技能和经济体系。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选职业与联盟→推进剧情→组合技能链接与天赋→进入地图终局→用掉落和通货完善装备；交易前核联盟、专家与自力状态，不在两代游戏间套用配方。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。PoE1/PoE2、联盟/永久、专家/普通分区；升华和制作方案须按当前补丁复核。","tips":["〔Hermes经营草稿·待运营确认〕先核对 PoE1当前联盟/永久；不与PoE2合并，围绕 技能链接、Atlas与装备制作 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Chaos、Divine等通货道具；仓库点数与通货不同 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 技能链接、Atlas与装备制作 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/238960/b8ed545404b1d53fb7db4866beb3eddbfe9fa707/ss_b8ed545404b1d53fb7db4866beb3eddbfe9fa707.1920x1080.jpg?t=1784681738","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/238960/b8b91cace03e20e0a4b80ff5cdeb2a61c617f189/ss_b8b91cace03e20e0a4b80ff5cdeb2a61c617f189.1920x1080.jpg?t=1784681738","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/238960/01a5cd4152b8e2dd0ad7080f3057db146e662cf3/ss_01a5cd4152b8e2dd0ad7080f3057db146e662cf3.1920x1080.jpg?t=1784681738","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/238960/6d65ee65891d3e467ee0318a75db3591329d6ef5/ss_6d65ee65891d3e467ee0318a75db3591329d6ef5.1920x1080.jpg?t=1784681738"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile：Chaos、Divine等通货道具；仓库点数与通货不同。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Chaos、Divine等通货道具；仓库点数与通货不同 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE1当前联盟/永久；不与PoE2合并 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能链接、Atlas与装备制作 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile：野蛮人 / 决斗者。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：野蛮人 / 决斗者 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE1当前联盟/永久；不与PoE2合并 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能链接、Atlas与装备制作 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile：技能链接、Atlas与装备制作。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：技能链接、Atlas与装备制作 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE1当前联盟/永久；不与PoE2合并 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能链接、Atlas与装备制作 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Path of Exile：PoE1当前联盟/永久；不与PoE2合并。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：PoE1当前联盟/永久；不与PoE2合并 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PoE1当前联盟/永久；不与PoE2合并 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能链接、Atlas与装备制作 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.pathofexile.com/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 PoE1当前联盟/永久；不与PoE2合并 与 Chaos、Divine等通货道具；仓库点数与通货不同 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Path of Exile 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 技能链接、Atlas与装备制作 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Chaos Orb、Divine Orb 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 PoE1当前联盟/永久；不与PoE2合并 记录玩家问题，将 技能链接、Atlas与装备制作 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Path of Exile 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Chaos、Divine等通货道具；仓库点数与通货不同 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Path of Exile 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 野蛮人、决斗者 及 技能链接、Atlas与装备制作 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"skull-and-bones":{"overview":"开放世界海战以船只、武器与装备配置为核心；船型承担不同作战职责，船长并没有一套可套用陆地MMO的固定职业。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选择船只和武器→接合同、航行与采集→海战或组队事件→获得资源升级船体与装配→挑战更高目标；先确认船型再谈火力、承伤和协作。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。以下是舰队分工而非角色职业；船只和赛季系统按当前官方说明核对，不沿用旧赛季奖励。","tips":["〔Hermes经营草稿·待运营确认〕先核对 当前Ubisoft海战版；船型与赛季分开，围绕 舰船装配、合同与多人海战 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Silver、Pieces of Eight等资源与付费Gold区分 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 舰船装配、合同与多人海战 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2853730/5f156fae44deaf34b1345b7cb7f91d1706e7cf3d/ss_5f156fae44deaf34b1345b7cb7f91d1706e7cf3d.1920x1080.jpg?t=1792053411","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2853730/8efc9097e810b57225b1d2b987b2d71d15f62a7e/ss_8efc9097e810b57225b1d2b987b2d71d15f62a7e.1920x1080.jpg?t=1792053411","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2853730/af339a1bd87721d3df87c06c16011072bafc0161/ss_af339a1bd87721d3df87c06c16011072bafc0161.1920x1080.jpg?t=1792053411","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2853730/6dbe66790dcabc364e32336442f2e999dc176de5/ss_6dbe66790dcabc364e32336442f2e999dc176de5.1920x1080.jpg?t=1792053411"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Skull and Bones：Silver、Pieces of Eight等资源与付费Gold区分。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Silver、Pieces of Eight等资源与付费Gold区分 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Ubisoft海战版；船型与赛季分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 舰船装配、合同与多人海战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ubisoft.com/en-us/game/skull-and-bones"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Skull and Bones：火力船分工 / 承伤船分工。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：火力船分工 / 承伤船分工 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Ubisoft海战版；船型与赛季分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 舰船装配、合同与多人海战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ubisoft.com/en-us/game/skull-and-bones"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Skull and Bones：舰船装配、合同与多人海战。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：舰船装配、合同与多人海战 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Ubisoft海战版；船型与赛季分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 舰船装配、合同与多人海战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ubisoft.com/en-us/game/skull-and-bones"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Skull and Bones：当前Ubisoft海战版；船型与赛季分开。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：当前Ubisoft海战版；船型与赛季分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Ubisoft海战版；船型与赛季分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 舰船装配、合同与多人海战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.ubisoft.com/en-us/game/skull-and-bones"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 当前Ubisoft海战版；船型与赛季分开 与 Silver、Pieces of Eight等资源与付费Gold区分 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Skull and Bones 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 舰船装配、合同与多人海战 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Ship、Loadout 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 当前Ubisoft海战版；船型与赛季分开 记录玩家问题，将 舰船装配、合同与多人海战 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Skull and Bones 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Silver、Pieces of Eight等资源与付费Gold区分 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Skull and Bones 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 火力船分工、承伤船分工 及 舰船装配、合同与多人海战 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"wow-classic-20":{"overview":"20周年怀旧条目保留最初经典阶段的知识对照；普通周年服后续推进与硬核规则不能混写，当前TBC周年内容已另设条目。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"先识别周年服所处阶段或硬核规则→选职业与阵营→任务、专业和副本成长→获取装备并参与团队→按阶段调整目标；不要把初始阶段当永远不变的现状。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。本条初始经典内容按历史资料理解；普通周年服推进TBC与硬核服的规则分别核对，不套用SoD符文。","tips":["〔Hermes经营草稿·待运营确认〕先核对 20周年初始经典阶段历史资料；TBC周年服另条目，围绕 经典职业、专业、地下城与服务器规则 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 对应世界Gold；经典、TBC与其他版本不混池 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 经典职业、专业、地下城与服务器规则 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/bltdb388a4abd197586/6a86a1886cec0d30e9b13fe8/classic-masthead-lg.png","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/bltd7f3db63b41b3f73/6a86c0659b942ed84ef740cf/classic-bg.png","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt794d272ba7c638d1/6a711695e8b07f4995474a90/classic-desktop-bg.png?format=webply&quality=70","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt9f1437d72a3a229c/6a61156704e9d319b5ade5d8/classic-outro-bg.png"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕WoW Classic 20周年：对应世界Gold；经典、TBC与其他版本不混池。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：对应世界Gold；经典、TBC与其他版本不混池 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 20周年初始经典阶段历史资料；TBC周年服另条目 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 经典职业、专业、地下城与服务器规则 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕WoW Classic 20周年：战士 / 圣骑士。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：战士 / 圣骑士 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 20周年初始经典阶段历史资料；TBC周年服另条目 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 经典职业、专业、地下城与服务器规则 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕WoW Classic 20周年：经典职业、专业、地下城与服务器规则。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：经典职业、专业、地下城与服务器规则 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 20周年初始经典阶段历史资料；TBC周年服另条目 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 经典职业、专业、地下城与服务器规则 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕WoW Classic 20周年：20周年初始经典阶段历史资料；TBC周年服另条目。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：20周年初始经典阶段历史资料；TBC周年服另条目 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 20周年初始经典阶段历史资料；TBC周年服另条目 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 经典职业、专业、地下城与服务器规则 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 20周年初始经典阶段历史资料；TBC周年服另条目 与 对应世界Gold；经典、TBC与其他版本不混池 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 WoW Classic 20周年 官方图库做内部说明，明确 官方Classic系列公共宣传素材，非20周年当前阶段实机或机制证明，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 经典职业、专业、地下城与服务器规则 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Gold、Realm 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 20周年初始经典阶段历史资料；TBC周年服另条目 记录玩家问题，将 经典职业、专业、地下城与服务器规则 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 WoW Classic 20周年 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 对应世界Gold；经典、TBC与其他版本不混池 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 WoW Classic 20周年 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 战士、圣骑士 及 经典职业、专业、地下城与服务器规则 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"wow-tbc-classic-anniversary":{"overview":"燃烧远征周年版延伸外域、血精灵与德莱尼等内容；它与经典阶段、其他怀旧服和Forever分别维护，不能共用阶段或角色进度。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"确认周年版与服务器→角色与专业成长→外域任务和地下城→获取装备与团队协作→参加团本或竞技场；当前开放阶段和资格以周年版官方公告为准。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。TBC周年版与旧TBC发布、SoD、Modern和Forever分开；血精灵/德莱尼及飞行内容以对应版准入核对。","tips":["〔Hermes经营草稿·待运营确认〕先核对 Burning Crusade Classic Anniversary；其他TBC服独立，围绕 Outland、团队副本与Arena 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 周年版对应世界Gold；绑定装备与可交易资源分开 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 Outland、团队副本与Arena 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/bltdb388a4abd197586/6a86a1886cec0d30e9b13fe8/classic-masthead-lg.png","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt9637c72b4c27eb66/6a86c058c751e17dc40c4de7/classic-bcc-bg.png","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt794d272ba7c638d1/6a711695e8b07f4995474a90/classic-desktop-bg.png?format=webply&quality=70","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt9f1437d72a3a229c/6a61156704e9d319b5ade5d8/classic-outro-bg.png"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕TBC Classic Anniversary：周年版对应世界Gold；绑定装备与可交易资源分开。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：周年版对应世界Gold；绑定装备与可交易资源分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Burning Crusade Classic Anniversary；其他TBC服独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Outland、团队副本与Arena 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕TBC Classic Anniversary：战士 / 圣骑士。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：战士 / 圣骑士 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Burning Crusade Classic Anniversary；其他TBC服独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Outland、团队副本与Arena 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕TBC Classic Anniversary：Outland、团队副本与Arena。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：Outland、团队副本与Arena 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Burning Crusade Classic Anniversary；其他TBC服独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Outland、团队副本与Arena 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕TBC Classic Anniversary：Burning Crusade Classic Anniversary；其他TBC服独立。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：Burning Crusade Classic Anniversary；其他TBC服独立 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Burning Crusade Classic Anniversary；其他TBC服独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Outland、团队副本与Arena 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/classic"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 Burning Crusade Classic Anniversary；其他TBC服独立 与 周年版对应世界Gold；绑定装备与可交易资源分开 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 TBC Classic Anniversary 官方图库做内部说明，明确 官方Classic公共宣传图与BCC专区艺术图，非当前团本阶段实机证明，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 Outland、团队副本与Arena 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Gold、Realm 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 Burning Crusade Classic Anniversary；其他TBC服独立 记录玩家问题，将 Outland、团队副本与Arena 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 TBC Classic Anniversary 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 周年版对应世界Gold；绑定装备与可交易资源分开 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 TBC Classic Anniversary 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 战士、圣骑士 及 Outland、团队副本与Arena 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"wow-forever":{"overview":"Forever在经典基础上扩展区域、任务与成长系统，官方列出九职业和Legacy横向成长；不能拿经典1.12技能表当新版本最终配置。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"上线前核官方说明与资格→上线后选择种族职业→任务、专业与副本成长→积累Legacy系统目标→探索新内容；Beta资料与正式服最终技能数值分开标注。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。官方宣布11月4日上线；Skyborne与Zephras Isle需要指定礼包权限，不能因为订阅包含游戏就写成所有可选内容免费。","tips":["〔Hermes经营草稿·待运营确认〕先核对 Forever上线前资料；官方宣布2026-11-04上线，围绕 九职业重制、Legacy与新区域 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 游戏内Gold、订阅与可选官方礼包分开；在线经济待正式环境核实 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 九职业重制、Legacy与新区域 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt4865ad3281f25cb8/6aa09df51deff31ac7439163/Explore_Untold_Stories.jpg","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt491397daad992c6d/6aa09e0ec751e10dc30c50e0/Soak_in_Breathtaking_Expanses.jpg","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt7a58f20dd8f6b2d9/6aa09f1c7ec8fef91000059e/Take_Unknown_Paths.jpg","https://blz-contentstack-images.akamaized.net/v3/assets/blt9c12f249ac15c7ec/blt848d2f0dbc2d2d1e/6aa09dd67ec8fedf4f00059c/Every_Journey_Matters.jpg"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕World of Warcraft: Forever：游戏内Gold、订阅与可选官方礼包分开；在线经济待正式环境核实。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：游戏内Gold、订阅与可选官方礼包分开；在线经济待正式环境核实 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Forever上线前资料；官方宣布2026-11-04上线 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 九职业重制、Legacy与新区域 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/forever/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕World of Warcraft: Forever：战士 / 圣骑士。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：战士 / 圣骑士 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Forever上线前资料；官方宣布2026-11-04上线 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 九职业重制、Legacy与新区域 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/forever/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕World of Warcraft: Forever：九职业重制、Legacy与新区域。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：九职业重制、Legacy与新区域 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Forever上线前资料；官方宣布2026-11-04上线 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 九职业重制、Legacy与新区域 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/forever/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕World of Warcraft: Forever：Forever上线前资料；官方宣布2026-11-04上线。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：Forever上线前资料；官方宣布2026-11-04上线 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Forever上线前资料；官方宣布2026-11-04上线 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 九职业重制、Legacy与新区域 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://worldofwarcraft.blizzard.com/en-us/forever/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 Forever上线前资料；官方宣布2026-11-04上线 与 游戏内Gold、订阅与可选官方礼包分开；在线经济待正式环境核实 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 World of Warcraft: Forever 官方图库做内部说明，明确 官方版本宣传图；不代表实机或全部机制，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 九职业重制、Legacy与新区域 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Gold、Realm 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 Forever上线前资料；官方宣布2026-11-04上线 记录玩家问题，将 九职业重制、Legacy与新区域 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 World of Warcraft: Forever 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 游戏内Gold、订阅与可选官方礼包分开；在线经济待正式环境核实 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 World of Warcraft: Forever 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 战士、圣骑士 及 九职业重制、Legacy与新区域 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"gta6":{"overview":"Rockstar已公开Jason与Lucia及Leonida故事背景，官网列11月19日发售；尚未上线的内容不应写成已验证在线经济与可交付服务。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"上线前以官网角色、地点、平台和预告资料入门→上线后再核实际任务与操作→区分剧情、可选内容和在线服务；GTA Online既有规则不能自动推定为VI规则。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。本轮只做已公布资料；没有把GTA V Online货币、Shark Cards、PC版本或线上模式当VI已确认能力。","tips":["〔Hermes经营草稿·待运营确认〕先核对 GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series，围绕 官方故事、角色、平台与上线节点 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 GTA VI在线货币、玩家交易和第三方交付机制未在本轮核实 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 官方故事、角色、平台与上线节点 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://www.rockstargames.com/VI/_next/static/media/poster_full.0az_iud2g3y4j.jpg?akim=1&imdensity=1&imwidth=1920","https://www.rockstargames.com/VI/_next/static/media/featured.0.fbrrtu5j-9_.jpg?akim=1&imdensity=1&imwidth=1920","https://www.rockstargames.com/VI/_next/static/media/extended-look.0f0-3vo3w9u26.jpg?akim=1&imdensity=1&imwidth=1920","https://www.rockstargames.com/VI/_next/static/media/trailer-2.0l.7aqib91fz6.jpg?akim=1&imdensity=1&imwidth=1920"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Grand Theft Auto VI：GTA VI在线货币、玩家交易和第三方交付机制未在本轮核实。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：GTA VI在线货币、玩家交易和第三方交付机制未在本轮核实 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 官方故事、角色、平台与上线节点 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.rockstargames.com/VI"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Grand Theft Auto VI：Jason角色资料 / Lucia角色资料。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：Jason角色资料 / Lucia角色资料 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 官方故事、角色、平台与上线节点 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.rockstargames.com/VI"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Grand Theft Auto VI：官方故事、角色、平台与上线节点。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：官方故事、角色、平台与上线节点 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 官方故事、角色、平台与上线节点 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.rockstargames.com/VI"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Grand Theft Auto VI：GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 官方故事、角色、平台与上线节点 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.rockstargames.com/VI"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series 与 GTA VI在线货币、玩家交易和第三方交付机制未在本轮核实 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Grand Theft Auto VI 官方图库做内部说明，明确 Rockstar官方宣传图；未上线，不作为在线经济证明，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 官方故事、角色、平台与上线节点 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Jason Duval、Lucia Caminos 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 GTA VI上线前；官网当前列2026-11-19与PS5/Xbox Series 记录玩家问题，将 官方故事、角色、平台与上线节点 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Grand Theft Auto VI 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 GTA VI在线货币、玩家交易和第三方交付机制未在本轮核实 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Grand Theft Auto VI 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 Jason角色资料、Lucia角色资料 及 官方故事、角色、平台与上线节点 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"arena-breakout-infinite":{"overview":"拟真撤离射击围绕搜集、战斗和带出装备展开；角色分工来自装备与队伍协作，不能把其他同名游戏或移动版机制直接套入。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"准备枪械、弹药和医疗→进入地图搜集→判断与其他玩家交战风险→成功撤离带回物资→出售或留作下局配置；资产价值与失败损失共同影响选择。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。以下是战术分工而非官方固定职业；原稿Steam app460930错误，正确Infinite为app2073620。","tips":["〔Hermes经营草稿·待运营确认〕先核对 PC Infinite；移动版Arena Breakout独立，围绕 枪械弹药搭配、地图撤离与仓库周转 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Koen与付费资源分开；市场、绑定与交易规则另核 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 枪械弹药搭配、地图撤离与仓库周转 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2073620/10db71dcb6f3df176d3425ff88dd89c7f2db1ca1/ss_10db71dcb6f3df176d3425ff88dd89c7f2db1ca1.1920x1080.jpg?t=1791983571","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2073620/b992207904414c33d7870b7e4f1ab751ff91f4da/ss_b992207904414c33d7870b7e4f1ab751ff91f4da.1920x1080.jpg?t=1791983571","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2073620/c97f55c6c5b2223ee28e38658ed5e4c0fd8b743c/ss_c97f55c6c5b2223ee28e38658ed5e4c0fd8b743c.1920x1080.jpg?t=1791983571","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2073620/aaa2241d936afa09764ee8091f216aeeb385e500/ss_aaa2241d936afa09764ee8091f216aeeb385e500.1920x1080.jpg?t=1791983571"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Arena Breakout: Infinite：Koen与付费资源分开；市场、绑定与交易规则另核。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Koen与付费资源分开；市场、绑定与交易规则另核 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PC Infinite；移动版Arena Breakout独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 枪械弹药搭配、地图撤离与仓库周转 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2073620/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Arena Breakout: Infinite：突击分工 / 侦察分工。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：突击分工 / 侦察分工 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PC Infinite；移动版Arena Breakout独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 枪械弹药搭配、地图撤离与仓库周转 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2073620/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Arena Breakout: Infinite：枪械弹药搭配、地图撤离与仓库周转。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：枪械弹药搭配、地图撤离与仓库周转 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PC Infinite；移动版Arena Breakout独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 枪械弹药搭配、地图撤离与仓库周转 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2073620/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Arena Breakout: Infinite：PC Infinite；移动版Arena Breakout独立。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：PC Infinite；移动版Arena Breakout独立 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 PC Infinite；移动版Arena Breakout独立 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 枪械弹药搭配、地图撤离与仓库周转 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/2073620/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 PC Infinite；移动版Arena Breakout独立 与 Koen与付费资源分开；市场、绑定与交易规则另核 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Arena Breakout: Infinite 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 枪械弹药搭配、地图撤离与仓库周转 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Koen、Extraction 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 PC Infinite；移动版Arena Breakout独立 记录玩家问题，将 枪械弹药搭配、地图撤离与仓库周转 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Arena Breakout: Infinite 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Koen与付费资源分开；市场、绑定与交易规则另核 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Arena Breakout: Infinite 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 突击分工、侦察分工 及 枪械弹药搭配、地图撤离与仓库周转 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"odin-valhalla-rising":{"overview":"北欧神话开放世界MMORPG结合任务、装备和公会协作；官方商店介绍四个基础职业，后续进阶与地区开放状态需要另核。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选地区与基础职业→推进任务获得装备→按职业方向选择成长目标→参加副本、公会或PvP→继续养成；进阶职业与基础职业不能并列当作同一层级。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。基线只覆盖商店介绍的Warrior、Sorceress、Rogue、Priest；未逐项核地区新增职业，不冒称全地区最终名单。","tips":["〔Hermes经营草稿·待运营确认〕先核对 Global与各地区独立；本轮基础四职业范围，围绕 基础职业、进阶方向与公会副本 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 游戏资源、Diamonds与其他付费资源须按地区核实 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 基础职业、进阶方向与公会副本 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://is1-ssl.mzstatic.com/image/thumb/PurpleSource221/v4/78/8d/4d/788d4d45-63f8-de9e-9805-0c60592b27b6/_U005b_Uc624_Ub518_10_Uc6d4_U005d_Ubb34_Uc2a4_Ud3a0_Ud558_Uc784_EN_2796-1290.jpg/320x480bb.jpg","https://is1-ssl.mzstatic.com/image/thumb/PurpleSource221/v4/4c/77/fc/4c77fcc5-1186-ef38-a2c4-75362df79363/UI_a_2_2796x1290.jpg/320x480bb.jpg","https://is1-ssl.mzstatic.com/image/thumb/PurpleSource221/v4/4b/80/8c/4b808c6e-1a77-d62f-ed7b-b40dbd323ea9/UI_a_3_2796x1290.jpg/320x480bb.jpg","https://is1-ssl.mzstatic.com/image/thumb/PurpleSource211/v4/22/e0/1c/22e01c26-0cea-090a-747c-c85b5f3bd3c4/UI_a_4_2796x1290.jpg/320x480bb.jpg"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕ODIN: Valhalla Rising：游戏资源、Diamonds与其他付费资源须按地区核实。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：游戏资源、Diamonds与其他付费资源须按地区核实 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global与各地区独立；本轮基础四职业范围 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 基础职业、进阶方向与公会副本 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://apps.apple.com/no/iphone/story/id1806563203"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕ODIN: Valhalla Rising：战士 / 女法师。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：战士 / 女法师 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global与各地区独立；本轮基础四职业范围 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 基础职业、进阶方向与公会副本 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://apps.apple.com/no/iphone/story/id1806563203"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕ODIN: Valhalla Rising：基础职业、进阶方向与公会副本。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：基础职业、进阶方向与公会副本 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global与各地区独立；本轮基础四职业范围 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 基础职业、进阶方向与公会副本 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://apps.apple.com/no/iphone/story/id1806563203"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕ODIN: Valhalla Rising：Global与各地区独立；本轮基础四职业范围。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：Global与各地区独立；本轮基础四职业范围 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global与各地区独立；本轮基础四职业范围 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 基础职业、进阶方向与公会副本 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://apps.apple.com/no/iphone/story/id1806563203"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 Global与各地区独立；本轮基础四职业范围 与 游戏资源、Diamonds与其他付费资源须按地区核实 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 ODIN: Valhalla Rising 官方图库做内部说明，明确 官方移动商店素材；不作为PC画质或跨区机制证明，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 基础职业、进阶方向与公会副本 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Warrior、Sorceress 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 Global与各地区独立；本轮基础四职业范围 记录玩家问题，将 基础职业、进阶方向与公会副本 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 ODIN: Valhalla Rising 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 游戏资源、Diamonds与其他付费资源须按地区核实 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 ODIN: Valhalla Rising 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 战士、女法师 及 基础职业、进阶方向与公会副本 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"arc-raiders":{"overview":"多人撤离冒险让玩家在地表搜集资源、对抗ARC机械威胁并返回安全区；原稿把战术分工误写为固定职业，本轮纠正。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"准备武器与补给→前往地表搜集→处理ARC与其他Raider的威胁→选择交战或撤离→带回资源用于工作台和后续配置；撤离路线也是核心玩法。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。以下分工为入门教学判断，不是官方Ranger/Infiltrator/Brute/Hunter职业表；不承诺点对点交付。","tips":["〔Hermes经营草稿·待运营确认〕先核对 ARC Raiders当前版本；Raider构筑不等于固定职业，围绕 搜集撤离、工作台与队伍分工 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 拾取资源、游戏内经济与Raider Tokens分开 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 搜集撤离、工作台与队伍分工 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1808500/1763664f3ea80080867eafa751685b7feec950c8/ss_1763664f3ea80080867eafa751685b7feec950c8.1920x1080.jpg?t=1791401542","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1808500/5188aa2b07920afe9753409ea9fe3d1324cfc294/ss_5188aa2b07920afe9753409ea9fe3d1324cfc294.1920x1080.jpg?t=1791401542","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1808500/155fc161a45949e61f41e473282f9ed7ec221efe/ss_155fc161a45949e61f41e473282f9ed7ec221efe.1920x1080.jpg?t=1791401542","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1808500/cb49dfbcd7175c86e297b35ffc54cf779708f0ae/ss_cb49dfbcd7175c86e297b35ffc54cf779708f0ae.1920x1080.jpg?t=1791401542"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕ARC Raiders：拾取资源、游戏内经济与Raider Tokens分开。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：拾取资源、游戏内经济与Raider Tokens分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 ARC Raiders当前版本；Raider构筑不等于固定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 搜集撤离、工作台与队伍分工 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://arcraiders.com/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕ARC Raiders：侦察分工 / 交战分工。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：侦察分工 / 交战分工 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 ARC Raiders当前版本；Raider构筑不等于固定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 搜集撤离、工作台与队伍分工 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://arcraiders.com/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕ARC Raiders：搜集撤离、工作台与队伍分工。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：搜集撤离、工作台与队伍分工 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 ARC Raiders当前版本；Raider构筑不等于固定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 搜集撤离、工作台与队伍分工 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://arcraiders.com/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕ARC Raiders：ARC Raiders当前版本；Raider构筑不等于固定职业。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：ARC Raiders当前版本；Raider构筑不等于固定职业 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 ARC Raiders当前版本；Raider构筑不等于固定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 搜集撤离、工作台与队伍分工 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://arcraiders.com/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 ARC Raiders当前版本；Raider构筑不等于固定职业 与 拾取资源、游戏内经济与Raider Tokens分开 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 ARC Raiders 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 搜集撤离、工作台与队伍分工 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Raider、ARC 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 ARC Raiders当前版本；Raider构筑不等于固定职业 记录玩家问题，将 搜集撤离、工作台与队伍分工 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 ARC Raiders 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 拾取资源、游戏内经济与Raider Tokens分开 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 ARC Raiders 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 侦察分工、交战分工 及 搜集撤离、工作台与队伍分工 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"runescape":{"overview":"开放技能MMORPG围绕技能、任务、战斗和经济活动成长；RS3与OSRS是不同版本，职业分工来自技能与装备而非固定选职。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选RS3或OSRS→做任务与训练技能→获取资源和装备→进行Boss、生产或其他目标→通过对应市场交换资源；两条线技能、战斗和物价不能混用。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。排除同名Dragonwilds误匹配；Ironman等自力限制与普通账号分开。Jagex规则明确处罚RWT。","tips":["〔Hermes经营草稿·待运营确认〕先核对 RS3与Old School RuneScape两条线；不含Dragonwilds，围绕 技能、任务、Grand Exchange与Boss 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 RS3 GP / OSRS GP独立；Bonds不等于第三方RWT许可 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 技能、任务、Grand Exchange与Boss 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1343400/ss_58ccbf00fac1dfedc85c565ac82a2e325d04441c.1920x1080.jpg?t=1789550446","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1343400/ss_d1df12b95079aa271302db38e39e03ed552ae267.1920x1080.jpg?t=1789550446","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1343400/ss_6e1a3533cc34da2b72c7dec35f7e6a47b351c3c4.1920x1080.jpg?t=1789550446","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1343400/ss_9767437df270c8a146293d000ad95b3b6023b631.1920x1080.jpg?t=1789550446"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕RuneScape：RS3 GP / OSRS GP独立；Bonds不等于第三方RWT许可。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：RS3 GP / OSRS GP独立；Bonds不等于第三方RWT许可 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 RS3与Old School RuneScape两条线；不含Dragonwilds 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能、任务、Grand Exchange与Boss 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://legal.jagex.com/docs/rules/rules-of-runescape"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕RuneScape：近战战斗风格 / 远程战斗风格。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：近战战斗风格 / 远程战斗风格 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 RS3与Old School RuneScape两条线；不含Dragonwilds 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能、任务、Grand Exchange与Boss 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://legal.jagex.com/docs/rules/rules-of-runescape"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕RuneScape：技能、任务、Grand Exchange与Boss。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：技能、任务、Grand Exchange与Boss 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 RS3与Old School RuneScape两条线；不含Dragonwilds 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能、任务、Grand Exchange与Boss 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://legal.jagex.com/docs/rules/rules-of-runescape"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕RuneScape：RS3与Old School RuneScape两条线；不含Dragonwilds。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：RS3与Old School RuneScape两条线；不含Dragonwilds 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 RS3与Old School RuneScape两条线；不含Dragonwilds 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 技能、任务、Grand Exchange与Boss 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://legal.jagex.com/docs/rules/rules-of-runescape"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 RS3与Old School RuneScape两条线；不含Dragonwilds 与 RS3 GP / OSRS GP独立；Bonds不等于第三方RWT许可 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 RuneScape 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 技能、任务、Grand Exchange与Boss 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 GP、RS3 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 RS3与Old School RuneScape两条线；不含Dragonwilds 记录玩家问题，将 技能、任务、Grand Exchange与Boss 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 RuneScape 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 RS3 GP / OSRS GP独立；Bonds不等于第三方RWT许可 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 RuneScape 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 近战战斗风格、远程战斗风格 及 技能、任务、Grand Exchange与Boss 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"black-ops-7":{"overview":"Call of Duty射击包含战役、多人和僵尸等模式；配装与模式职责影响玩法，不能把Warzone或其他代的进度奖励当BO7独有事实。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选模式与配装→参与对局或合作目标→获取武器与模式进度→调整装备、策略和团队职责→继续挑战；战役、多人和僵尸任务不能共用完成条件。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。以下是战术职责而非RPG职业；僵尸、战役、多人、Warzone的规则和解锁分别核对。","tips":["〔Hermes经营草稿·待运营确认〕先核对 BO7；Campaign/Multiplayer/Zombies与Warzone分开，围绕 Multiplayer配装、Zombies与模式目标 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 COD Points、模式资源与经验分开；可共享范围按官方核对 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 Multiplayer配装、Zombies与模式目标 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3606480/10be1d8a9b68f19a7b0321f4adc819374955268d/ss_10be1d8a9b68f19a7b0321f4adc819374955268d.1920x1080.jpg?t=1789747703","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3606480/6781fd040d6b20a45602b316cabc65720ae63d1f/ss_6781fd040d6b20a45602b316cabc65720ae63d1f.1920x1080.jpg?t=1789747703","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3606480/7bce43350428d4b8859481263113e30d169451d9/ss_7bce43350428d4b8859481263113e30d169451d9.1920x1080.jpg?t=1789747703","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3606480/ac2402cb806a974535c32f2f9969f1790d47d039/ss_ac2402cb806a974535c32f2f9969f1790d47d039.1920x1080.jpg?t=1789747703"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Black Ops 7：COD Points、模式资源与经验分开；可共享范围按官方核对。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：COD Points、模式资源与经验分开；可共享范围按官方核对 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 BO7；Campaign/Multiplayer/Zombies与Warzone分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Multiplayer配装、Zombies与模式目标 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.callofduty.com/blackops7"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Black Ops 7：目标分工 / 突破分工。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：目标分工 / 突破分工 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 BO7；Campaign/Multiplayer/Zombies与Warzone分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Multiplayer配装、Zombies与模式目标 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.callofduty.com/blackops7"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Black Ops 7：Multiplayer配装、Zombies与模式目标。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：Multiplayer配装、Zombies与模式目标 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 BO7；Campaign/Multiplayer/Zombies与Warzone分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Multiplayer配装、Zombies与模式目标 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.callofduty.com/blackops7"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Black Ops 7：BO7；Campaign/Multiplayer/Zombies与Warzone分开。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：BO7；Campaign/Multiplayer/Zombies与Warzone分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 BO7；Campaign/Multiplayer/Zombies与Warzone分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Multiplayer配装、Zombies与模式目标 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.callofduty.com/blackops7"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 BO7；Campaign/Multiplayer/Zombies与Warzone分开 与 COD Points、模式资源与经验分开；可共享范围按官方核对 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Black Ops 7 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 Multiplayer配装、Zombies与模式目标 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Multiplayer、Zombies 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 BO7；Campaign/Multiplayer/Zombies与Warzone分开 记录玩家问题，将 Multiplayer配装、Zombies与模式目标 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Black Ops 7 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 COD Points、模式资源与经验分开；可共享范围按官方核对 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Black Ops 7 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 目标分工、突破分工 及 Multiplayer配装、Zombies与模式目标 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"diablo-2-resurrected":{"overview":"经典刷装ARPG保留角色与符文装备成长；Reign of the Warlock已新增第八职业Warlock，旧七职业名单不再覆盖全部版本。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选职业、扩展与规则集→推进剧情和难度→刷取符文与装备→组合技能与符文之语→挑战终局或天梯；扩展权限和天梯限制会改变可用内容。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。D2 Warlock与D4 Warlock不同；本体、LoD和新DLC权限分开，天梯/非天梯与专家/普通分区。","tips":["〔Hermes经营草稿·待运营确认〕先核对 D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开，围绕 符文之语、职业构筑与天梯 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Gold、Runes与装备价值分开；非单一金币定价 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 符文之语、职业构筑与天梯 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2536520/3c2de7da286e32b55999e3728cf6de2e8bdcc322/ss_3c2de7da286e32b55999e3728cf6de2e8bdcc322.1920x1080.jpg?t=1774399170","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2536520/a242137e5b7fc5f5b831b0a34b8b07cb707a35d1/ss_a242137e5b7fc5f5b831b0a34b8b07cb707a35d1.1920x1080.jpg?t=1774399170","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2536520/2ddb9abab8b0b510b94f1ac9b6b750f23fda9f62/ss_2ddb9abab8b0b510b94f1ac9b6b750f23fda9f62.1920x1080.jpg?t=1774399170","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/2536520/11e577e5f73937d6cf9db3fbeecdd8fea75b3cbb/ss_11e577e5f73937d6cf9db3fbeecdd8fea75b3cbb.1920x1080.jpg?t=1774399170"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Diablo II: Resurrected：Gold、Runes与装备价值分开；非单一金币定价。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Gold、Runes与装备价值分开；非单一金币定价 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 符文之语、职业构筑与天梯 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://news.blizzard.com/en-us/article/24243863/rain-annihilation-in-reign-of-the-warlock"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Diablo II: Resurrected：女法师 / 圣骑士。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：女法师 / 圣骑士 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 符文之语、职业构筑与天梯 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://news.blizzard.com/en-us/article/24243863/rain-annihilation-in-reign-of-the-warlock"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Diablo II: Resurrected：符文之语、职业构筑与天梯。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：符文之语、职业构筑与天梯 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 符文之语、职业构筑与天梯 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://news.blizzard.com/en-us/article/24243863/rain-annihilation-in-reign-of-the-warlock"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Diablo II: Resurrected：D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 符文之语、职业构筑与天梯 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://news.blizzard.com/en-us/article/24243863/rain-annihilation-in-reign-of-the-warlock"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开 与 Gold、Runes与装备价值分开；非单一金币定价 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Diablo II: Resurrected 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 符文之语、职业构筑与天梯 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Rune、Runeword 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开 记录玩家问题，将 符文之语、职业构筑与天梯 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Diablo II: Resurrected 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Gold、Runes与装备价值分开；非单一金币定价 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Diablo II: Resurrected 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 女法师、圣骑士 及 符文之语、职业构筑与天梯 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"dune-awakening":{"overview":"沙丘开放世界生存结合探索、建造、制作和RPG技能；五大学派提供不同能力，可以混合学习，不能当作永久互斥职业。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"在Arrakis管理水与补给→探索采集和制作→建造交通与装备→学习学派能力并完成目标→前往更危险区域；单人与多人环境的风险和规则需分别核对。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。Planetologist不在初始创建选项中，需要后续学习；五大学派可混合，不能承诺固定职业套餐。","tips":["〔Hermes经营草稿·待运营确认〕先核对 当前Dune Awakening；学派可混合，不是锁定职业，围绕 水资源、学派、制作与沙漠探索 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Solari、Spice与生存资源分开；不推定所有资源可交易 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 水资源、学派、制作与沙漠探索 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1172710/c4f058fb805eefa9f07f1cb3a695a9534ba1920a/ss_c4f058fb805eefa9f07f1cb3a695a9534ba1920a.1920x1080.jpg?t=1792072152","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1172710/ae8340a47868d75e3d29ee6038eb4159ee13dd5c/ss_ae8340a47868d75e3d29ee6038eb4159ee13dd5c.1920x1080.jpg?t=1792072152","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1172710/ss_8616aceb30a8b01979c16a5aea46f9ef587f7ff3.1920x1080.jpg?t=1792072152","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1172710/45924e55eb2d04831e1e47f96949d6b673790fe4/ss_45924e55eb2d04831e1e47f96949d6b673790fe4.1920x1080.jpg?t=1792072152"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Dune: Awakening：Solari、Spice与生存资源分开；不推定所有资源可交易。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Solari、Spice与生存资源分开；不推定所有资源可交易 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Dune Awakening；学派可混合，不是锁定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 水资源、学派、制作与沙漠探索 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://duneawakening.com/universe-of-dune/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dune: Awakening：剑术大师学派 / 门泰特学派。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：剑术大师学派 / 门泰特学派 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Dune Awakening；学派可混合，不是锁定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 水资源、学派、制作与沙漠探索 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://duneawakening.com/universe-of-dune/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dune: Awakening：水资源、学派、制作与沙漠探索。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：水资源、学派、制作与沙漠探索 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Dune Awakening；学派可混合，不是锁定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 水资源、学派、制作与沙漠探索 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://duneawakening.com/universe-of-dune/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dune: Awakening：当前Dune Awakening；学派可混合，不是锁定职业。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：当前Dune Awakening；学派可混合，不是锁定职业 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前Dune Awakening；学派可混合，不是锁定职业 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 水资源、学派、制作与沙漠探索 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://duneawakening.com/universe-of-dune/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 当前Dune Awakening；学派可混合，不是锁定职业 与 Solari、Spice与生存资源分开；不推定所有资源可交易 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Dune: Awakening 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 水资源、学派、制作与沙漠探索 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Solari、Spice 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 当前Dune Awakening；学派可混合，不是锁定职业 记录玩家问题，将 水资源、学派、制作与沙漠探索 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Dune: Awakening 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Solari、Spice与生存资源分开；不推定所有资源可交易 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Dune: Awakening 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 剑术大师学派、门泰特学派 及 水资源、学派、制作与沙漠探索 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"elden-ring":{"overview":"开放世界动作RPG以探索、战斗和构筑成长为核心；本体出身只是起点，Nightreign的Nightfarer角色属于另一套规则。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选本体出身→探索赐福与区域→用符文成长和调整武器法术→挑战Boss→继续探索；出身不锁死后续构筑，DLC和Nightreign内容不能当同一进度。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。本体原十出身和Tarnished新增Heavy Knight/Idus Knight按版本区分；Nightreign不放进本体职业表。","tips":["〔Hermes经营草稿·待运营确认〕先核对 本体/DLC/Tarnished Edition与Nightreign分区，围绕 出身、武器强化与Boss学习 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Runes为成长资源；装备交易限制与联机条件另核 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 出身、武器强化与Boss学习 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1245620/ss_943bf6fe62352757d9070c1d33e50b92fe8539f1.1920x1080.jpg?t=1790290043","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1245620/ss_dcdac9e4b26ac0ee5248bfd2967d764fd00cdb42.1920x1080.jpg?t=1790290043","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1245620/ss_3c41384a24d86dddd58a8f61db77f9dc0bfda8b5.1920x1080.jpg?t=1790290043","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/1245620/ss_e0316c76f8197405c1312d072b84331dd735d60b.1920x1080.jpg?t=1790290043"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Elden Ring：Runes为成长资源；装备交易限制与联机条件另核。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Runes为成长资源；装备交易限制与联机条件另核 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 本体/DLC/Tarnished Edition与Nightreign分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 出身、武器强化与Boss学习 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.bandainamcoent.com/news/elden-ring-tarnished-edition-now-available-on-nintendo-switch-2"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Elden Ring：流浪骑士 / 观星者。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：流浪骑士 / 观星者 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 本体/DLC/Tarnished Edition与Nightreign分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 出身、武器强化与Boss学习 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.bandainamcoent.com/news/elden-ring-tarnished-edition-now-available-on-nintendo-switch-2"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Elden Ring：出身、武器强化与Boss学习。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：出身、武器强化与Boss学习 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 本体/DLC/Tarnished Edition与Nightreign分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 出身、武器强化与Boss学习 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.bandainamcoent.com/news/elden-ring-tarnished-edition-now-available-on-nintendo-switch-2"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Elden Ring：本体/DLC/Tarnished Edition与Nightreign分区。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：本体/DLC/Tarnished Edition与Nightreign分区 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 本体/DLC/Tarnished Edition与Nightreign分区 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 出身、武器强化与Boss学习 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.bandainamcoent.com/news/elden-ring-tarnished-edition-now-available-on-nintendo-switch-2"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 本体/DLC/Tarnished Edition与Nightreign分区 与 Runes为成长资源；装备交易限制与联机条件另核 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Elden Ring 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 出身、武器强化与Boss学习 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Rune、Site of Grace 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 本体/DLC/Tarnished Edition与Nightreign分区 记录玩家问题，将 出身、武器强化与Boss学习 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Elden Ring 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Runes为成长资源；装备交易限制与联机条件另核 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Elden Ring 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 流浪骑士、观星者 及 出身、武器强化与Boss学习 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"helldivers-2":{"overview":"合作射击通过任务目标、团队火力和战备配置完成银河战争行动；没有固定职业，分工由武器、护甲和Stratagem组合形成。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选择任务与战备→空降执行目标→应对敌人与友军火力→完成撤离→用奖励解锁和调整装备；任务成功、样本带出与个人解锁不是完全同一件事。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。以下为团队配置分工，不是官方职业；Warbond内容与购买资格按当前平台商店核对。","tips":["〔Hermes经营草稿·待运营确认〕先核对 当前HD2；Warbond与平台权限按官方分别核对，围绕 Stratagem、任务目标与Warbond 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Super Credits、Medals、Samples与Requisition分别说明 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 Stratagem、任务目标与Warbond 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/553850/aed08979e15f54798f287dd8820fb5838476b5fa/ss_aed08979e15f54798f287dd8820fb5838476b5fa.1920x1080.jpg?t=1792487611","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/553850/71ef7c65fcf63ff974ce42150190c0420c66c72b/ss_71ef7c65fcf63ff974ce42150190c0420c66c72b.1920x1080.jpg?t=1792487611","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/553850/6c8b61a7c63479b6f526d285af6687a362d5d7ae/ss_6c8b61a7c63479b6f526d285af6687a362d5d7ae.1920x1080.jpg?t=1792487611","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/553850/ss_0c79f56fc7be1bd0102f2ca1c92c8f0900daf4fb.1920x1080.jpg?t=1792487611"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Helldivers 2：Super Credits、Medals、Samples与Requisition分别说明。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Super Credits、Medals、Samples与Requisition分别说明 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前HD2；Warbond与平台权限按官方分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Stratagem、任务目标与Warbond 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.playstation.com/en-us/games/helldivers-2/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Helldivers 2：反重甲分工 / 清群分工。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：反重甲分工 / 清群分工 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前HD2；Warbond与平台权限按官方分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Stratagem、任务目标与Warbond 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.playstation.com/en-us/games/helldivers-2/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Helldivers 2：Stratagem、任务目标与Warbond。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：Stratagem、任务目标与Warbond 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前HD2；Warbond与平台权限按官方分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Stratagem、任务目标与Warbond 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.playstation.com/en-us/games/helldivers-2/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Helldivers 2：当前HD2；Warbond与平台权限按官方分别核对。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：当前HD2；Warbond与平台权限按官方分别核对 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前HD2；Warbond与平台权限按官方分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 Stratagem、任务目标与Warbond 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.playstation.com/en-us/games/helldivers-2/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 当前HD2；Warbond与平台权限按官方分别核对 与 Super Credits、Medals、Samples与Requisition分别说明 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Helldivers 2 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 Stratagem、任务目标与Warbond 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Stratagem、Warbond 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 当前HD2；Warbond与平台权限按官方分别核对 记录玩家问题，将 Stratagem、任务目标与Warbond 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Helldivers 2 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Super Credits、Medals、Samples与Requisition分别说明 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Helldivers 2 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 反重甲分工、清群分工 及 Stratagem、任务目标与Warbond 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"legend-of-ymir":{"overview":"北欧神话MMORPG以角色技能、装备、公会和跨服战为主要方向；原稿通用Ymir职业命名并非官方名单，本轮改用官方英文名称。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选地区和职业→任务与装备成长→熟悉技能链和战斗操作→参加副本或公会目标→进入跨服竞争；服务器战与官方YMIR Cup赛事需分别标注。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。官方页面出现Berserker、Volva、Skald、Archer、Warlord、Rune Fighter；具体地区上线与技能另核。","tips":["〔Hermes经营草稿·待运营确认〕先核对 Global YMIR；地区、职业与区块链功能分别核对，围绕 职业成长、公会、Server Battle与YMIR Cup 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 游戏货币、付费资源与链上资产不可混称；地区准入另核 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 职业成长、公会、Server Battle与YMIR Cup 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4172530/3525f7e8d86a7175c84adc8feb3f1897f1ccdfaa/ss_3525f7e8d86a7175c84adc8feb3f1897f1ccdfaa.1920x1080.jpg?t=1785718813","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4172530/12cdde21b92599439b2267e1fb5e5de55ac08144/ss_12cdde21b92599439b2267e1fb5e5de55ac08144.1920x1080.jpg?t=1785718813","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4172530/0f6a0bb76e8b7aebe6e0ff2196921752e70e6c89/ss_0f6a0bb76e8b7aebe6e0ff2196921752e70e6c89.1920x1080.jpg?t=1785718813","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4172530/1085803032fbab80b089729bac27959cf17ca788/ss_1085803032fbab80b089729bac27959cf17ca788.1920x1080.jpg?t=1785718813"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Legend of YMIR：游戏货币、付费资源与链上资产不可混称；地区准入另核。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：游戏货币、付费资源与链上资产不可混称；地区准入另核 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global YMIR；地区、职业与区块链功能分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业成长、公会、Server Battle与YMIR Cup 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.legendofymir.com/en/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Legend of YMIR：狂战士 / 女巫。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：狂战士 / 女巫 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global YMIR；地区、职业与区块链功能分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业成长、公会、Server Battle与YMIR Cup 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.legendofymir.com/en/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Legend of YMIR：职业成长、公会、Server Battle与YMIR Cup。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：职业成长、公会、Server Battle与YMIR Cup 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global YMIR；地区、职业与区块链功能分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业成长、公会、Server Battle与YMIR Cup 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.legendofymir.com/en/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Legend of YMIR：Global YMIR；地区、职业与区块链功能分别核对。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：Global YMIR；地区、职业与区块链功能分别核对 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global YMIR；地区、职业与区块链功能分别核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业成长、公会、Server Battle与YMIR Cup 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://www.legendofymir.com/en/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 Global YMIR；地区、职业与区块链功能分别核对 与 游戏货币、付费资源与链上资产不可混称；地区准入另核 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Legend of YMIR 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 职业成长、公会、Server Battle与YMIR Cup 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Berserker、Volva 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 Global YMIR；地区、职业与区块链功能分别核对 记录玩家问题，将 职业成长、公会、Server Battle与YMIR Cup 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Legend of YMIR 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 游戏货币、付费资源与链上资产不可混称；地区准入另核 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Legend of YMIR 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 狂战士、女巫 及 职业成长、公会、Server Battle与YMIR Cup 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"mistfall-hunter":{"overview":"第三人称PvPvE撤离ARPG通过战斗、搜集与撤离带回战利品；官方商店说明六职业和双武器姿态，未核名单不补造职业名。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"配技能、天赋和装备→进入雾区搜集→与怪物或其他猎人战斗→寻找Returner Woodling撤离→用带回资源调整配置；死亡损失与撤离成功要区分。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。本轮只核到商店六职业数量，未取得全部官方英文名单；下列为玩法分工而非六职业替代名单。","tips":["〔Hermes经营草稿·待运营确认〕先核对 当前正式商店版；六职业细项按客户端核对，围绕 双武器姿态、天赋与撤离路线 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Fate Coins为外观购买货币；战利品与成长资源另算 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 双武器姿态、天赋与撤离路线 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3282300/455a804ad45e893722873124528ff3f532f93d34/ss_455a804ad45e893722873124528ff3f532f93d34.1920x1080.jpg?t=1791518110","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3282300/67991aaa843eb21e90333df5383d83767fc7ffa8/ss_67991aaa843eb21e90333df5383d83767fc7ffa8.1920x1080.jpg?t=1791518110","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3282300/6eeb95c08d367e5c439f38c4ea7fd90eaa8d07e0/ss_6eeb95c08d367e5c439f38c4ea7fd90eaa8d07e0.1920x1080.jpg?t=1791518110","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/3282300/22febb6fbbffff8e4c05145d242c9d30b0838e9f/ss_22febb6fbbffff8e4c05145d242c9d30b0838e9f.1920x1080.jpg?t=1791518110"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Mistfall Hunter：Fate Coins为外观购买货币；战利品与成长资源另算。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Fate Coins为外观购买货币；战利品与成长资源另算 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前正式商店版；六职业细项按客户端核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 双武器姿态、天赋与撤离路线 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/3282300/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Mistfall Hunter：近战玩法分工 / 远程玩法分工。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：近战玩法分工 / 远程玩法分工 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前正式商店版；六职业细项按客户端核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 双武器姿态、天赋与撤离路线 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/3282300/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Mistfall Hunter：双武器姿态、天赋与撤离路线。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：双武器姿态、天赋与撤离路线 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前正式商店版；六职业细项按客户端核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 双武器姿态、天赋与撤离路线 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/3282300/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Mistfall Hunter：当前正式商店版；六职业细项按客户端核对。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：当前正式商店版；六职业细项按客户端核对 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 当前正式商店版；六职业细项按客户端核对 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 双武器姿态、天赋与撤离路线 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://store.steampowered.com/app/3282300/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 当前正式商店版；六职业细项按客户端核对 与 Fate Coins为外观购买货币；战利品与成长资源另算 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Mistfall Hunter 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 双武器姿态、天赋与撤离路线 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Gyldhunter、Gyldenmist 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 当前正式商店版；六职业细项按客户端核对 记录玩家问题，将 双武器姿态、天赋与撤离路线 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Mistfall Hunter 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Fate Coins为外观购买货币；战利品与成长资源另算 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Mistfall Hunter 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 近战玩法分工、远程玩法分工 及 双武器姿态、天赋与撤离路线 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"raven-2":{"overview":"Netmarble黑暗奇幻MMORPG以任务、角色养成和公会战斗展开；官方职业页面与移动商店为本轮资料源，不把同名其他游戏混入。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"选地区与职业→推进任务并获取装备→配置角色能力→参与副本、公会与战斗目标→持续养成；跨区服务、付费物与可交易装备的限制须分别核对。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。Global官网本次列十职业，含Warlord与Gunslingers；地区权限、技能与平衡另核，不把旧六职业名单当当前完整列表。","tips":["〔Hermes经营草稿·待运营确认〕先核对 Global RAVEN2；地区与新增职业分开，围绕 职业、任务、公会与装备养成 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 Gold、Crystal等名称和用途须以对应地区客户端为准 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 职业、任务、公会与装备养成 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://is1-ssl.mzstatic.com/image/thumb/PurpleSource221/v4/cd/17/c6/cd17c62f-ad3e-853a-ec35-c1b200cf730c/260910__Ub808_Uc774_Ube102_0916_Uc5c5_Ub370_Uc774_Ud2b8__Uba54_Ud0c0_Ub370_Uc774_Ud130_2208x1242_EN.jpg/406x228bb.jpg","https://is1-ssl.mzstatic.com/image/thumb/PurpleSource211/v4/7e/21/f0/7e21f066-ea46-cc16-a008-9f12e63f1bc7/250717__Ub808_Uc774_Ube102_2_IOS_2208x1242_en.jpg/406x228bb.jpg","https://is1-ssl.mzstatic.com/image/thumb/PurpleSource211/v4/c5/bc/92/c5bc923b-7a5c-9361-b29c-b2b929443468/250717__Ub808_Uc774_Ube102_4_IOS_2208x1242_en.jpg/406x228bb.jpg","https://is1-ssl.mzstatic.com/image/thumb/PurpleSource211/v4/fb/c2/ef/fbc2efdf-9006-a893-45a1-0b4282edaa5a/250717__Ub808_Uc774_Ube102_3_IOS_2208x1242_en.jpg/406x228bb.jpg"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕RAVEN2：Gold、Crystal等名称和用途须以对应地区客户端为准。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：Gold、Crystal等名称和用途须以对应地区客户端为准 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global RAVEN2；地区与新增职业分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业、任务、公会与装备养成 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://raven2w.netmarble.com/en/game/class"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕RAVEN2：战将 / 枪手。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：战将 / 枪手 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global RAVEN2；地区与新增职业分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业、任务、公会与装备养成 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://raven2w.netmarble.com/en/game/class"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕RAVEN2：职业、任务、公会与装备养成。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：职业、任务、公会与装备养成 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global RAVEN2；地区与新增职业分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业、任务、公会与装备养成 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://raven2w.netmarble.com/en/game/class"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕RAVEN2：Global RAVEN2；地区与新增职业分开。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：Global RAVEN2；地区与新增职业分开 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Global RAVEN2；地区与新增职业分开 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 职业、任务、公会与装备养成 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://raven2w.netmarble.com/en/game/class"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 Global RAVEN2；地区与新增职业分开 与 Gold、Crystal等名称和用途须以对应地区客户端为准 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 RAVEN2 官方图库做内部说明，明确 官方移动商店素材；不作为PC画质或跨区机制证明，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 职业、任务、公会与装备养成 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Berserker、Vanguard 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 Global RAVEN2；地区与新增职业分开 记录玩家问题，将 职业、任务、公会与装备养成 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 RAVEN2 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 Gold、Crystal等名称和用途须以对应地区客户端为准 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 RAVEN2 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 战将、枪手 及 职业、任务、公会与装备养成 列验收目标；交付能力、时效与成本仍须实际核定。"]]},"dreadmyst":{"overview":"独立引擎的在线奇幻RPG采用锁定目标战斗与四职业，包含副本和PvP；Steam页标明已停售，不能继续描述为正常商店销售。 本页按模式、地区和版本核对资料，经营需求只作判断，实际成交与可售范围仍以现有业务证据为准。","core":"从官方渠道核当前可用客户端→选职业、属性与能力→任务和副本获取装备→调整混合能力构筑→挑战PvE或竞技场；获取渠道与运行状态必须先确认。 先认清角色、装备或阵容的用途，再看成长资源如何消耗；付费内容与玩家间交易不是同一机制，不能用商城存在推定现金交易获准。官网四职业为Paladin、Mage、Ranger、Cleric；商店停售不等于已确认服务器关闭，二者不能混称。","tips":["〔Hermes经营草稿·待运营确认〕先核对 Dreadmyst官网版；Steam当前标注停售，围绕 四职业、混合能力与地牢挑战 分类资料；旧版与新版本不能共用卡牌、技能或交付描述。","〔Hermes经营草稿·待运营确认〕把 游戏内资源与装备；本轮未核可交易货币体系 分开解释；只在已确认的现有服务范围内处理需求，不把攻略建议变成新业务规则。","〔Hermes经营草稿·待运营确认〕用官方公告核对 四职业、混合能力与地牢挑战 的变化；没有新事实时保留本静态基线，截图出处见玩法说明。"],"gallery":["https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4241850/1726b7ac80adf48295aedd52549579d9aeac8ca7/ss_1726b7ac80adf48295aedd52549579d9aeac8ca7.1920x1080.jpg?t=1771953204","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4241850/04c1e65692c792210cbd763654cf1f51d4ccd56e/ss_04c1e65692c792210cbd763654cf1f51d4ccd56e.1920x1080.jpg?t=1771953204","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4241850/2b05ace5590512b19347c463bb66ab958ce5d4c2/ss_2b05ace5590512b19347c463bb66ab958ce5d4c2.1920x1080.jpg?t=1771953204","https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/4241850/124a9cfa6be66d0776c043ebaedc66893ff8f202/ss_124a9cfa6be66d0776c043ebaedc66893ff8f202.1920x1080.jpg?t=1771953204"],"biz":[{"name":"货币与材料","star":3,"type":"需求研究","focus":true,"desc":"〔Hermes经营草稿·待运营确认〕Dreadmyst：游戏内资源与装备；本轮未核可交易货币体系。区分获得、消耗、绑定与流通；付费货币不等于可交付金币。","why":"判断：游戏内资源与装备；本轮未核可交易货币体系 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Dreadmyst官网版；Steam当前标注停售 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 四职业、混合能力与地牢挑战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://dreadmyst.com/"]]},{"name":"装备与阵容","star":3,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dreadmyst：圣骑士 / 法师。先按模式、卡版或装备条件匹配用途，检查是否可交易。","why":"判断：圣骑士 / 法师 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Dreadmyst官网版；Steam当前标注停售 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 四职业、混合能力与地牢挑战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://dreadmyst.com/"]]},{"name":"成长与进度","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dreadmyst：四职业、混合能力与地牢挑战。将目标拆成可核验里程碑；账号共享与代练限制须查对应官方条款。","why":"判断：四职业、混合能力与地牢挑战 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Dreadmyst官网版；Steam当前标注停售 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 四职业、混合能力与地牢挑战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://dreadmyst.com/"]]},{"name":"版本与服务说明","star":2,"type":"需求研究","focus":false,"desc":"〔Hermes经营草稿·待运营确认〕Dreadmyst：Dreadmyst官网版；Steam当前标注停售。先解释版本差异和售后边界，未上线与旧版不作当前可售承诺。","why":"判断：Dreadmyst官网版；Steam当前标注停售 会影响玩家选择；尚无本轮订单与供给证据证明需求规模。","how":"记录玩家的 Dreadmyst官网版；Steam当前标注停售 与明确目标，核官方规则和原有货架，再评估是否有已获准服务承接。","eff":"判断/待验证：未取本游戏有效成本、实际成交及同口径竞品，不给销量、毛利、价格或流水排序。","opt":"有真实样本后复盘 四职业、混合能力与地牢挑战 对需求的影响；不因热度或本草稿自动调价、上架。","cmp":[["官方入口","规则与内容事实源；商城价不等于本站成本","事实核验"]],"refs":[["官方原文","资料来源","https://dreadmyst.com/"]]}],"dept":[["产品","〔Hermes经营草稿·待运营确认〕整理 Dreadmyst官网版；Steam当前标注停售 与 游戏内资源与装备；本轮未核可交易货币体系 的现有商品说明；缺少可交付证据的条目只保留需求研究。"],["设计","〔Hermes经营草稿·待运营确认〕用 Dreadmyst 官方图库做内部说明，明确 开发者在Steam商店公开的截图；具体平台与版本见商店，不用不同版本画面证明当前能力。"],["引流","〔Hermes经营草稿·待运营确认〕围绕 四职业、混合能力与地牢挑战 写版本分区的入门内容，先解决术语与玩法问题，不编造搜索量。"],["投放","〔Hermes经营草稿·待运营确认〕先用 Paladin、Mage 区分玩家意图；预算和素材须沿原审批与平台规则。"],["私域","〔Hermes经营草稿·待运营确认〕按 Dreadmyst官网版；Steam当前标注停售 记录玩家问题，将 四职业、混合能力与地牢挑战 变更做本地知识更新，不自动发送群消息。"],["邮件","〔Hermes经营草稿·待运营确认〕整理 Dreadmyst 的版本差异与常见疑问；实际邮件发送仍按已有授权，不把本草稿当发送指令。"],["广告","〔Hermes经营草稿·待运营确认〕核 游戏内资源与装备；本轮未核可交易货币体系 的用词和规则，移除防封、官方授权及未经证实的价格优势承诺。"],["技术","〔Hermes经营草稿·待运营确认〕确保 Dreadmyst 的游戏key、来源日期和版本一致；沿现有CI、备份和受控发布，不新增业务writer。"],["生产","〔Hermes经营草稿·待运营确认〕按 圣骑士、法师 及 四职业、混合能力与地牢挑战 列验收目标；交付能力、时效与成本仍须实际核定。"]]}};
const PLAYBOOK_DEFAULT={
  overview:"游戏经营总览：围绕发行节点推进操作，抢先/上线窗口最需要押注。",
  core:"（待补充该游戏的基础介绍与核心玩法）。",
  tips:["卡准每个节点的前后 72 小时做动作","上线首周是流量与变现高峰，提前备货备素材"],
  biz:[
    {name:"账号交易",star:5,type:"B2C",desc:"高客单核心盘，按进度分级建账号SKU",refs:[["IGGM","B2C","IGGM: 区服×职业细分"],["PlayerAuctions","C2C","PlayerAuctions: 大额保险+仲裁"]]},
    {name:"金币",star:4,type:"B2C",desc:"主力品类，抢先/上线双红利期冲量",refs:[["U7BUY","B2C","U7BUY: 金币店铺SEO词库全"],["IGGM","B2C","IGGM: 多区服金币"]]},
    {name:"道具",star:4,type:"B2C",desc:"分细类：钥匙/强化/材料，先上高流通类",refs:[["Eldorado","C2C","Eldorado: 物品/钥匙C2C"],["PlayerAuctions","C2C","PlayerAuctions: 买家保障"]]},
    {name:"代练",star:3,type:"B2C",desc:"等级/主线单，抢首月升级潮",refs:[["SkyCoach","B2C","SkyCoach: 落地页转化强"]]},
    {name:"代充",star:3,type:"B2C",desc:"会员/点卡白名单渠道，复购稳",refs:[["SEAGM","B2C","SEAGM: 点卡/充值渠道商"]]},
    {name:"账号租赁",star:2,type:"B2C",desc:"低价体验号引流，轻量试水",refs:[["PlayerAuctions","C2C","PlayerAuctions: 信任体系"]]},
    {name:"陪玩",star:1,type:"B2C",desc:"门槛高暂缓",refs:[["BoostHive","B2C","BoostHive: 陪玩/代练队列"]]}
  ],
  dept:[
    ["产品","详情页首屏推'抢先期套装'，核心服务做独立落地页"],
    ["设计","突出战斗/职业视觉+倒计时紧迫感+买家信任图标"],
    ["引流","SEO 分类高意图词文章(指南/值得买/职业推荐)带 CTA"],
    ["投放","SEM 高意向服务词，素材=动作+价格锚点，负词rich"],
    ["私域","建开服情报群，抢先期日报播官方节点"],
    ["邮件","上线前7/3/当天三封，含专属码促点击"],
    ["广告","游戏内喊话用服务文案引导(Quna会员)规避硬广"],
    ["技术","做开服监控/比价/SEO落地页生成器提速"],
    ["生产","脚本打金先评估封号，稳定后再脚本化"],
    ["客服","话术库建'以官方结算为准'兜底，不承诺封保"],
    ["供给","Discord卖货圈/U7BUY批发商/工会，分4型先试单"],
    ["发货","订单半自动发货：金币到账/账号秒发/代练施工状态"]
  ],
  tools:[[]],
  wikis:[[]]
};

function pbook(g){
  const base=PLAYBOOK[g.key]||PLAYBOOK_DEFAULT;
  // 合并该游戏的工具/Wiki站点（发布包攻略数据），按访问量降序；同名站点以 MAP（带visits）优先
  const tm=gameGuideData?.tools[g.key];
  if(tm&&(tm.tools||tm.wikis)){
    const nameSet=arr=>new Set((arr||[]).map(t=>t&&t.name));
    const addUnique=(base,items)=>{
      const names=nameSet(base);const out=(base||[]).slice();
      (items||[]).forEach(t=>{
        if(t&&t.name&&!names.has(t.name)){out.push(t);names.add(t.name);}
        else if(t&&t.name&&names.has(t.name)){ // 合并 visits 字段到原同名
          const i=out.findIndex(x=>x&&x.name===t.name);
          if(i>=0)out[i]=Object.assign({},out[i],t);
        }
      });
      return out;
    };
    return Object.assign({},base,{tools:addUnique(base.tools,tm.tools),wikis:addUnique(base.wikis,tm.wikis)});
  }
  return base;
}

/* 每款游戏的主题配色（统一色系，避免杂乱） */
const GAME_THEME={
  aion2:{id:"aion2",c1:"#0e7bd1",c2:"#7a3df0",grad:"linear-gradient(135deg,#0e7bd1,#4da3ff 55%,#7a3df0)",
    glow:"rgba(14,123,209,.35)",
    fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_a" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4da3ff"/><stop offset="1" stop-color="#7a3df0"/></linearGradient></defs>
      <ellipse cx="100" cy="108" rx="46" ry="20" fill="none" stroke="#4da3ff" stroke-width="2" opacity=".5"/>
      <circle cx="100" cy="88" r="30" fill="none" stroke="url(#fg_a)" stroke-width="3.5"/>
      <path d="M100 58 L112 74 L100 70 L88 74 Z" fill="#9bd2ff"/>
      <path d="M74 96 Q60 96 54 84 Q66 80 76 84 Z" fill="#4da3ff" opacity=".85"/>
      <path d="M126 96 Q140 96 146 84 Q134 80 124 84 Z" fill="#7a3df0" opacity=".85"/>
      </svg>`},
  poe2:{id:"poe2",c1:"#c22a1e",c2:"#e0a33b",grad:"linear-gradient(135deg,#8a1e12,#c22a1e 50%,#e0a33b)",
    glow:"rgba(194,42,30,.35)",
    fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_p" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e0a33b"/><stop offset="1" stop-color="#c22a1e"/></linearGradient></defs>
      <circle cx="100" cy="92" r="34" stroke="url(#fg_p)" stroke-width="3" fill="none"/>
      <circle cx="100" cy="92" r="16" fill="#e0a33b" opacity=".6"/>
      <path d="M100 38 Q118 62 108 82 L92 82 Q82 62 100 38 Z" fill="#c22a1e" opacity=".9"/>
      <path d="M66 108 Q46 118 42 132 Q60 128 68 116 Z" fill="#c22a1e"/>
      <path d="M134 108 Q154 118 158 132 Q140 128 132 116 Z" fill="#e0a33b" opacity=".8"/>
      </svg>`},
  diablo4:{id:"diablo4",c1:"#a1241b",c2:"#6b1d63",grad:"linear-gradient(135deg,#5c0f17,#a1241b 55%,#6b1d63)",
    glow:"rgba(161,36,27,.38)",
    fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_d" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e63a2e"/><stop offset="1" stop-color="#6b1d63"/></linearGradient></defs>
      <path d="M100 46 L108 66 L132 60 L116 82 L142 92 L112 98 L120 124 L94 106 L82 132 L76 102 L50 108 L72 86 L58 64 L84 72 Z" fill="url(#fg_d)" opacity=".85"/>
      <circle cx="100" cy="140" r="14" fill="none" stroke="#e63a2e" stroke-width="2.5" opacity=".6"/>
      </svg>`},
  "ea-sports-fc":{id:"fc27",c1:"#0a9e5c",c2:"#1d5fbf",grad:"linear-gradient(135deg,#0a9e5c,#17c47a 50%,#1d5fbf)",
    glow:"rgba(10,158,92,.35)",
    fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_f" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1d5fbf"/><stop offset="1" stop-color="#0a9e5c"/></linearGradient></defs>
      <polygon points="100,54 130,78 120,118 100,140 80,118 70,78" fill="none" stroke="url(#fg_f)" stroke-width="3"/>
      <circle cx="100" cy="98" r="16" fill="#0a9e5c" opacity=".75"/>
      </svg>`},
  "mlb-the-show-26":{id:"mlb",c1:"#0a3d91",c2:"#c8102e",grad:"linear-gradient(135deg,#0a3d91,#1559c9 50%,#c8102e)",glow:"rgba(10,61,145,.35)",
     fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_m" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1559c9"/><stop offset="1" stop-color="#c8102e"/></linearGradient></defs><circle cx="100" cy="100" r="44" fill="none" stroke="url(#fg_m)" stroke-width="3"/><line x1="100" y1="56" x2="100" y2="144" stroke="url(#fg_m)" stroke-width="2" opacity=".7"/><circle cx="100" cy="100" r="6" fill="#c8102e"/></svg>`},
  "arc-raiders":{id:"arc",c1:"#ff6b1a",c2:"#1a1a2e",grad:"linear-gradient(135deg,#ff6b1a,#ffa94d 50%,#1a1a2e)",glow:"rgba(255,107,26,.4)",
     fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_r" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffa94d"/><stop offset="1" stop-color="#ff6b1a"/></linearGradient></defs><path d="M100 46 Q118 70 104 92 L132 84 L120 108 L148 118 L116 128 L108 152 L92 126 L66 142 L74 110 L48 108 L78 92 L72 66 Q88 52 100 46 Z" fill="url(#fg_r)" opacity=".85"/></svg>`},
  "runescape":{id:"rs",c1:"#8a6d1f",c2:"#c8a53c",grad:"linear-gradient(135deg,#6b5518,#8a6d1f 50%,#c8a53c)",glow:"rgba(138,109,31,.4)",
     fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_rs" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c8a53c"/><stop offset="1" stop-color="#8a6d1f"/></linearGradient></defs><path d="M100 40 L120 70 L158 60 L136 92 L162 118 L120 112 L110 142 L78 118 L42 126 L64 96 L38 68 L84 72 Z" fill="url(#fg_rs)" opacity=".9"/><path d="M84 88 L116 88 L100 112 Z" fill="#f0d878"/></svg>`},
  "poe1":{id:"poe1",c1:"#7a1510",c2:"#b8860b",grad:"linear-gradient(135deg,#550e0a,#7a1510 55%,#b8860b)",glow:"rgba(122,21,16,.4)",
     fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_p1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#b8860b"/><stop offset="1" stop-color="#7a1510"/></linearGradient></defs><path d="M100 50 L150 88 L124 150 L76 150 L50 88 Z" fill="none" stroke="url(#fg_p1)" stroke-width="3.5"/><circle cx="100" cy="102" r="17" fill="#b8860b" opacity=".65"/></svg>`},
  "dark-and-darker":{id:"dnd",c1:"#5c3a86",c2:"#0d1016",grad:"linear-gradient(135deg,#7a4fb3,#5c3a86 55%,#0d1016)",glow:"rgba(92,58,134,.4)",
     fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_dd" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#a06bdb"/><stop offset="1" stop-color="#3a2654"/></linearGradient></defs><path d="M100 44 Q122 62 132 92 Q124 122 100 140 Q76 122 68 92 Q78 62 100 44 Z" fill="none" stroke="url(#fg_dd)" stroke-width="3"/><path d="M100 88 L100 112 M88 98 L112 98" stroke="url(#fg_dd)" stroke-width="3" stroke-linecap="round"/><circle cx="100" cy="148" r="8" fill="none" stroke="#a06bdb" stroke-width="2"/></svg>`},
  "college-football-27":{id:"cfb",c1:"#0072ce",c2:"#0b8a3a",grad:"linear-gradient(135deg,#0072ce,#2f9be0 50%,#0b8a3a)",glow:"rgba(0,114,206,.35)",
     fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_cfb" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2f9be0"/><stop offset="1" stop-color="#0b8a3a"/></linearGradient></defs><ellipse cx="100" cy="100" rx="58" ry="32" fill="none" stroke="url(#fg_cfb)" stroke-width="3"/><path d="M56 78 L144 78 M56 122 L144 122" stroke="#2f9be0" stroke-width="2.5" stroke-dasharray="4 6"/><path d="M100 56 L100 144" stroke="#0b8a3a" stroke-width="2"/></svg>`},
  "madden-nfl":{id:"madden",c1:"#003594",c2:"#a5acaf",grad:"linear-gradient(135deg,#003594,#0b53c8 55%,#a5acaf)",glow:"rgba(0,53,148,.4)",
     fig:`<svg viewBox="0 0 200 200" class="gv-fig"><defs><linearGradient id="fg_mn" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#6fa3e8"/><stop offset="1" stop-color="#003594"/></linearGradient></defs><path d="M70 60 Q100 46 130 60 Q142 100 122 130 Q100 146 78 130 Q58 100 70 60 Z" fill="none" stroke="url(#fg_mn)" stroke-width="3"/><ellipse cx="100" cy="100" rx="30" ry="20" fill="none" stroke="#a5acaf" stroke-width="2"/><line x1="100" y1="80" x2="100" y2="120" stroke="#a5acaf" stroke-width="2"/></svg>`},
  _default:{id:"gv",c1:"#0071e3",c2:"#7a3df0",grad:"linear-gradient(135deg,#0071e3,#4da3ff 55%,#7a3df0)",glow:"rgba(0,113,227,.3)",fig:""}
};

function gvTodayMark(){
  const p=new Intl.DateTimeFormat("en-CA",{timeZone:TZ_CN,year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date()).split("-");
  return p[0]+"-"+p[1]+"-"+p[2];
}
/* ===== 游戏阶段看板（三正交轴 · 嵌套甘特 · 六字段卡片） ===== */
function pbFlatten(pb){
  const out=[];
  (pb.timeline||[]).forEach(function(s){
    const row={id:s.id,cat:s.primary_category,sub:s.secondary_category,th:s.title_human,raw:s.title_raw,
      start:s.start,end:s.end,status:s.status,gran:s.granularity,cred:s.credibility,
      prods:s.impact_products||[],dir:s.impact_direction||"",action:s.action||"",source:s.source||"",note:s.note||"",lvl:1};
    out.push(row);
    (s.nested||[]).forEach(function(n){
      out.push({id:n.id,cat:n.primary_category,sub:n.secondary_category,th:n.title_human,raw:n.title_raw,
        start:n.start,end:n.end,status:n.status,gran:n.granularity,cred:n.credibility,
        prods:n.impact_products||[],dir:n.impact_direction||"",action:n.action||"",source:n.source||"",note:n.note||"",lvl:2,parent:s.id});
    });
  });
  return out;
}
function pbDeriveStatus(item,now){
  if(item.status)return item.status;
  const st=item.start?new Date(item.start):null,en=item.end?new Date(item.end):null;
  if(st&&now<st)return "待跟进";
  if(en&&now>en)return "已完成";
  if(st&&(!en||(now>=st&&now<=en)))return "进行中";
  return "待跟进";
}
function pbFmtDT(iso){
  if(!iso)return "待定";
  const d=new Date(iso);
  if(isNaN(d))return iso;
  const p=n=>String(n).padStart(2,"0");
  return d.getFullYear()+"-"+p(d.getMonth()+1)+"-"+p(d.getDate())+" "+p(d.getHours())+":"+p(d.getMinutes());
}
function pbFmtDay(iso){
  if(!iso)return "待定";
  const d=new Date(iso);if(isNaN(d))return iso;
  const p=n=>String(n).padStart(2,"0");
  return (d.getMonth()+1)+"-"+p(d.getDate());
}
function pbProductIcons(prods){
  const map={"FC Coins":"🪙","成品账号":"🎫","代练":"⚡","代练 / 代刷":"⚡","FC Points 代充":"💳","代充":"💳"};
  return (prods||[]).map(function(p){return (map[p]||"📦")+" "+esc(p);}).join("　")||"—";
}
function pbStatusKey(st){
  if(/进行中/.test(st))return "live";
  if(/待跟进|待/.test(st))return "watch";
  if(/过期/.test(st))return "expired";
  return "done";
}
function renderPhaseboard(pb){
  if(!pb)return "";
  const now=new Date();
  const items=pbFlatten(pb).map(function(it){it._stk=pbStatusKey(pbDeriveStatus(it,now));it._s=new Date(it.start);it._e=it.end?new Date(it.end):null;return it;});
  const b=pb.current_stage_banner||{};
  const banner=[
    "当前阶段："+(b.season||"—")+(b.week?("（第 "+b.week+" 周）"):""),
    "最近大活动："+(b.latest_promo||"—")+(b.promo_status?("（"+b.promo_status+"）"):""),
    "本周节奏："+(b.weekly_rhythm||"—"),
    "需求："+(b.demand||"—"),"风险："+(b.risk||"—"),"建议动作："+(b.action||"—")
  ].join("　｜　");

  // 轴1 三个分类
  const cats=[["版本·赛季","🛠"],["活动·卡池","🔥"],["赛事·竞技","🏆"]];
  // 周节奏也归入“赛事/活动”卡片展示
  const rhythm=(pb.weekly_rhythm||[]).map(function(r){
    const isComp=/赛事/.test(r.category),clk=isComp?"pb-c-comp":"pb-c-promo";
    return `<div class="pb-rhythm-item ${clk}"><span class="pb-rhythm-w">${esc(r.weekday)}</span><span class="pb-rhythm-e">${esc(r.event)}</span><span class="pb-rhythm-d">${esc(r.detail||"")}</span></div>`;
  }).join("");

  // 嵌套甘特：时间范围覆盖所有有日期的事件
  const dated=items.filter(function(it){return !isNaN(it._s);});
  let gantt="";
  if(dated.length){
    let minT=Math.min.apply(null,dated.map(function(it){return it._s.getTime();}));
    const ended=dated.filter(function(it){return it._e;});
    let maxT=Math.max.apply(null,dated.map(function(it){return it._e?it._e.getTime():it._s.getTime()+14*86400000;}));
    if(maxT<=minT)maxT=minT+14*86400000;
    const span=maxT-minT;
    const pct=function(t){return ((t-minT)/span*100);};
    // 赛季长条（lvl1）
    const seasons=items.filter(function(it){return it.lvl===1&&!isNaN(it._s);});
    const promos=items.filter(function(it){return it.lvl===2&&!isNaN(it._s);});
    const bar=function(it,isNested){
      const x1=pct(it._s.getTime());
      let x2,w,openEnd=false;
      if(it._e){x2=pct(it._e.getTime());w=Math.max(x2-x1,1.5);}else{w=Math.max(100-x1,6);openEnd=true;}
      const cmap={live:"g-live",watch:"g-watch",done:"g-done",expired:"g-expired"}[it._stk]||"g-watch";
      const kind=it.lvl===2?"g-promo":(/赛季/.test(it.sub)?"g-season":"g-tu");
      return `<div class="g-bar ${kind} ${cmap}${openEnd?" g-open":""}" style="left:${x1.toFixed(2)}%;width:${w.toFixed(2)}%" title="${esc(it.th)}｜${pbFmtDay(it.start)} → ${it.end?pbFmtDay(it.end):"待定"}">${w>10?esc(it.th):""}</div>`;
    };
    const seasonBars=seasons.map(function(it){return bar(it,false);}).join("");
    const promoBars=promos.map(function(it){return bar(it,true);}).join("");
    // 今天竖线
    const nowT=now.getTime();let todayLine="";
    if(nowT>=minT&&nowT<=maxT){todayLine=`<div class="g-today" style="left:${pct(nowT).toFixed(2)}%"><span>今天</span></div>`;}
    // 刻度
    const ticks=[];const N=6;
    for(let i=0;i<=N;i++){const t=new Date(minT+span*i/N);ticks.push(`<span style="left:${(i/N*100).toFixed(2)}%">${pbFmtDay(t.toISOString())}</span>`);}
    gantt=`<div class="pb-gantt">
      <div class="pb-gantt-row pb-g-season">${seasonBars}</div>
      <div class="pb-gantt-row pb-g-promo">${promoBars}${todayLine}</div>
      <div class="pb-gantt-axis">${ticks.join("")}</div>
    </div>`;
  }

  // 六字段卡片（含二级筛选，默认全部，按状态/分类响应）
  function card(it){
    const dirMap={"↑↑":"d-up2","↑":"d-up","→":"d-flat","⚠":"d-risk"};
    const stMap={live:"s-live",watch:"s-watch",done:"s-done",expired:"s-expired"};
    const kindCls=it.lvl===2?"pb-c-nested":"pb-c-top";
    const credColor=/🟢/.test(it.cred)?"cr-green":/🟡/.test(it.cred)?"cr-yellow":/🟠/.test(it.cred)?"cr-orange":"cr-gray";
    const riskMark=/封号|买金|打击/.test((it.action+" "+it.note))?"<span class=\"pb-c-riskflag\">⚠ 合规敏感</span>":"";
    return `<article class="pb-card ${kindCls}" data-cat="${esc(it.cat)}" data-st="${it._stk}">
      <header class="pb-c-h">
        <span class="pb-c-status ${stMap[it._stk]||''}">${esc(pbDeriveStatus(it,now))}</span>
        <span class="pb-c-cat">${esc(it.cat)} · ${esc(it.sub)}</span>${riskMark}
      </header>
      <div class="pb-c-title">${esc(it.th)}</div>
      <div class="pb-c-raw">${esc(it.raw)}</div>
      <div class="pb-c-period"><i>🕐</i>${pbFmtDT(it.start)} <b>→</b> ${it.end?pbFmtDT(it.end):"待定"}</div>
      <div class="pb-c-impact">
        <span class="pb-c-prods">${pbProductIcons(it.prods)}</span>
        <span class="pb-c-dir ${dirMap[it.dir]||''}">${esc(it.dir)}</span>
      </div>
      <div class="pb-c-action"><i>🎯</i><span>${esc(it.action)}</span></div>
      ${it.note?`<div class="pb-c-note">📝 ${esc(it.note)}</div>`:""}
      <div class="pb-c-cred ${credColor}">${esc(it.cred)}${it.source?(" · "+esc(it.source)):""}</div>
    </article>`;
  }
  const cards=items.map(card).join("");

  return `<div class="pb-wrap" data-pb="1">
    <div class="pb-banner">${esc(banner)}</div>
    <div class="pb-axis1">
      <span class="pb-ax-lb">轴1 · 内容类型</span>
      ${cats.map(function(c,i){return `<span class="pb-a1 ${i===0?"on":""}" data-a1="${esc(c[0])}"><i>${c[1]}</i>${esc(c[0])}</span>`;}).join("")}
    </div>
    <div class="pb-axis2">
      <span class="pb-ax-lb">轴2 · 生命周期</span>
      <span class="pb-a2 on" data-a2="all">全部</span>
      <span class="pb-a2" data-a2="live">🟢 进行中</span>
      <span class="pb-a2" data-a2="watch">🔵 待跟进</span>
      <span class="pb-a2" data-a2="done">⚪ 已完成</span>
    </div>
    ${gantt}
    <div class="pb-rhythm-h">🔁 每周固定节奏</div>
    <div class="pb-rhythm">${rhythm}</div>
    <div class="pb-cards-h">📇 事件卡片 <span class="pb-cards-sub">点击上方两轴筛选</span></div>
    <div class="pb-cards">${cards}<div class="pb-empty2" style="display:none">该筛选下暂无事件</div></div>
  </div>`;
}
function pbApplyFilter(host){
  const a1=host.querySelector(".pb-a1.on");
  const a2=host.querySelector(".pb-a2.on");
  const cat=a1?a1.getAttribute("data-a1"):"all";
  const life=a2?a2.getAttribute("data-a2"):"all";
  let shown=0;
  host.querySelectorAll(".pb-card").forEach(function(c){
    const okCat=(cat==="all"||c.getAttribute("data-cat")===cat);
    const okLife=(life==="all"||c.getAttribute("data-st")===life);
    const show=okCat&&okLife;
    c.style.display=show?"":"none";
    if(show)shown++;
  });
  const empty=host.querySelector(".pb-empty2");
  if(empty)empty.style.display=shown?"none":"";
}
function gvNodeHtml(g,ev){
  const st=evStatus(ev),self=ev._isRange;
  const tgt=evTarget(ev,st);
  // 进行中或已结束节点的日期卡统一展示"开始日"，避免 live 区间被 evTarget(结束日+1) 顶到后一天，
  // 与真正的下一个 upcoming 节点日期撞车（例：AION2 9/30 抢先体验到 10/5 全球上线前，第一条应显示 09/30）。
  const showDay=(st==="live"||st==="done")&&ev._startUTC?ev._startUTC:tgt;
  const cpd=cnPad(showDay);
  const stTxt={"done":"已完成","live":"进行中","upcoming":"待跟进"}[st];
  const cdDesc=st==="live"?(self?"距结束":"距结束"):"距开始";
  const gvnCd=st!=="done"?`<div class="gvn-cd ${st==="live"?"gvn-cd-live":"gvn-cd-count"}">
    <span class="gvn-cd-lbl">${st==="live"?"⏳ 进行中":"🔻 待跟进"}</span>
    ${st==="upcoming"?`<span class="gvn-cd-txt" data-gvn="${tgt.toISOString()}">${gdText(tgt)}</span>`:""}
  </div>`:"";
  return `<div class="gv-node ${st==="live"?"gvn-live":""}" data-g="${g._id}" data-e="${ev._id}">
    <div class="gvn-date">
      <div class="gvn-md ${st==="upcoming"?"cd-red":""}">${cpd.md}</div>
      <div class="gvn-my">${cpd.year}</div>
      <div class="gvn-week">${cnWeekday(showDay)}</div>
    </div>
    <div style="flex:1;min-width:0">
      <div class="gvn-badges"><span class="gvn-type">${esc(ev.type||"节点")}</span><span class="tier-badge tier-${esc(g.tier)}">${esc(g.tier)}</span><span class="group-badge g-${esc(g.group)}">${esc(g.group)}</span><span style="font-size:10px;color:var(--tx2);margin-left:auto">${stTxt}${ev.estimated?" · 估算":""}</span></div>
      <div class="gvn-title">${esc(ev.title)}</div>
      ${ev.detail?`<div class="gvn-desc">${esc(ev.detail)}</div>`:""}
      <div class="gvn-desc">⏰ 北京时间 <b>${cnDateStr(showDay)} ${bjHM(showDay)}</b>${self?" 至 "+cnDateStr(ev._endUTC):""}</div>
      ${gvnCd}
      ${ev.focus?`<details class="gvn-focus" ${ev.focus_open?"open":""}><summary><span class="gf-arr">▶</span> 🎯 此刻经营重点 · 点击展开了解
      </summary><div class="gf-body">${ev.focus}</div></details>`:""}
      ${ev.trade?`<details class="gvn-focus gvn-trade" ${ev.trade_open?"open":""}><summary><span class="gf-arr">▶</span> 💰 交易玩法看点 · 点击展开
      </summary><div class="gf-body">${ev.trade}</div></details>`:""}
      ${ev.note?`<div class="gvn-note">${ev.note}</div>`:""}
    </div>
  </div>`;
}
function gdText(tgt){
  const diff=tgt.getTime()-Date.now();
  if(diff<=0)return "即将开始";
  const d=Math.floor(diff/MS_DAY),h=Math.floor(diff%MS_DAY/3600000);
  return `还有 ${d} 天 ${h} 小时`;
}
function gvLv3(g,ev){
  const pb=pbook(g);
  return `<div class="gv-lv3">
    <div class="gv-lv3-title">🎯 「${esc(ev.title)}」针对性打法</div>
    ${(pb.tips||[]).map(t=>`<span class="gv-pill">${esc(t)}</span>`).join("")}
    <div style="margin-top:8px;font-size:11.5px;color:var(--tx2)">💡 关联分类：下方【运营 / 产品 / 市场 / SEO / SEM】tab 中与此节点相关的条目可优先执行。</div>
  </div>`;
}
/* 攻略指南渲染：pane= play玩法 / terms术语 / eco经济 / ops运营 */
function gvClassCard(list){
  return list.map(c=>{
    const star="★".repeat(c.diff||0)+"☆".repeat(Math.max(0,5-(c.diff||0)));
    const core=(c.core||[]).map(x=>`<span class="gvgc-tag">${esc(x)}</span>`).join("");
    const skills=(c.skills||[]).map(x=>x&&x[0]?`<div class="gvgc-sk"><b>${esc(x[0])}</b><span>${esc(x[1]||"")}</span></div>`:"").join("");
    const passives=(c.passive||[]).map(p=>`<span class="gvgc-pv">${esc(p)}</span>`).join("");
    const loop=(c.loop||[]).map((p,i)=>`<div class="gvgc-loop-i"><i>${i+1}</i><span>${esc(p)}</span></div>`).join("");
    const gear=(c.gear||[]).map(g=>g&&g[0]?`<div class="gvgc-gear"><b>${esc(g[0])}</b><span>${esc(g[1]||"")}</span></div>`:"").join("");
    const build=(c.build||[]).map(p=>`<div class="gvgc-pt">${esc(p)}</div>`).join("");
    const aud=(c.aud||[]).map(p=>`<div class="gvgc-pt">${esc(p)}</div>`).join("");
    return `<div class="gvgc" id="gvgc-${esc(c.en||"")}">
      <div class="gvgc-h"><span class="gvgc-e">${esc(c.e||"")}</span><div class="gvgc-ti"><b>${esc(c.cn||"")}</b><i>${esc(c.en||"")}</i></div><div class="gvgc-diff" title="上手难度">${star}</div></div>
      <div class="gvgc-role">${esc(c.role||"")}</div>
      ${core?`<div class="gvgc-b"><div class="gvgc-ch">🎯 核心机制</div><div class="gvgc-tags">${core}</div></div>`:""}
      <div class="gvgc-grid">
        ${skills?`<div class="gvgc-b"><div class="gvgc-ch">⚔️ 技能与专精</div>${skills}</div>`:""}
        ${loop?`<div class="gvgc-b"><div class="gvgc-ch">🔁 核心循环</div><div class="gvgc-loop">${loop}</div></div>`:""}
        ${gear?`<div class="gvgc-b"><div class="gvgc-ch">⚙️ 装备词条</div>${gear}</div>`:""}
        ${build?`<div class="gvgc-b"><div class="gvgc-ch">🌱 主属性·养成</div>${build}</div>`:""}
        ${passives?`<div class="gvgc-b"><div class="gvgc-ch">🛡️ 关键被动</div><div class="gvgc-pvs">${passives}</div></div>`:""}
        ${aud?`<div class="gvgc-b"><div class="gvgc-ch">👥 适合人群·运营落点</div>${aud}</div>`:""}
      </div>
    </div>`;
  }).join("");
}
function gvClassGuide(list){
  if(!list||!list.length)return "";
  const tabs=list.map((c,i)=>`<span class="gv-cls-tab ${i===0?"on":""}" data-cat="${esc(c.en||"")}"><i class="gv-cls-ic">${esc(c.e||"")}</i>${esc(c.cn||c.en||"")}</span>`).join("");
  const bodies=list.map((c,i)=>{
    const star="★".repeat(c.diff||0)+"☆".repeat(Math.max(0,5-(c.diff||0)));
    const tags=arr=>`<div class="gvgc-tags">${(arr||[]).map(x=>`<span class="gvgc-tag">${esc(x)}</span>`).join("")}</div>`;
    const pts=arr=>{return (arr||[]).map(p=>`<div class="gvgc-pt">${esc(p)}</div>`).join("");};
    const skills=(c.skills||[]).map(x=>x&&x.n?`<div class="gvgc-sk"><b>${esc(x.n)}${x.lv?`<em>${esc(x.lv)}</em>`:""}</b><span>${esc(x.d||"")}${x.spec?` <i class="gvgc-spec">专精 ${esc(x.spec)}</i>`:""}</span></div>`:"").join("");
    const gear=Object.keys(c.gear||{}).filter(k=>c.gear[k]).map(k=>`<div class="gvgc-gear"><b>${esc(k)}</b><span>${esc(Array.isArray(c.gear[k])?c.gear[k].join("；"):c.gear[k])}</span></div>`).join("");
    const loop=(c.loop||[]).map((p,i)=>`<div class="gvgc-loop-i"><i>${i+1}</i><span>${esc(p)}</span></div>`).join("");
    const arc=(c.arcana||[]).map(p=>`<div class="gvgc-pt">${esc(p)}</div>`).join("");
    const au=(c.aud||[]).map(p=>`<div class="gvgc-pt">${esc(p)}</div>`).join("");
    const secs=(title,body)=>body?`<div class="gvgc-b"><div class="gvgc-ch">${title}</div>${body}</div>`:"";
    return `<div class="gv-cat${i===0?" on":""}" data-cat="${esc(c.en||"")}">
      <div class="gvgc">
        <div class="gvgc-h"><span class="gvgc-e">${esc(c.e||"")}</span><div class="gvgc-ti"><b>${esc(c.cn||"")}</b><i>${esc(c.en||"")}</i></div><div class="gvgc-diff" title="上手难度">${star}</div></div>
        <div class="gvgc-role">${esc(c.role||"")}</div>
        ${secs("📌 职业介绍", c.intro?`<div class="gvgc-pt">${esc(c.intro)}</div>`:"")}
        ${secs("🎯 核心机制", tags(c.core))}
        ${secs("💪 优势", pts(c.str))}
        ${secs("⚠️ 短板", pts(c.weak))}
        ${secs("📊 属性优先级", pts(c.stat))}
        ${secs("⚙️ 装备词条", gear)}
        ${secs("⚔️ 技能与专精", skills)}
        ${secs("🛡️ 被动 / 烙印", c.passive&&c.passive.length?`<div class="gvgc-pvs">${c.passive.map(p=>`<span class="gvgc-pv">${esc(p)}</span>`).join("")}</div>`+(c.stigma&&c.stigma.length?`<div class="gvgc-pts" style="margin-top:8px">${c.stigma.map(p=>`<div class="gvgc-pt">${esc(p)}</div>`).join("")}</div>`:""):"")}
        ${secs("🔁 核心循环", loop?`<div class="gvgc-loop">${loop}</div>`:"")}
        ${secs("👥 适合人群·运营落点", au)}
        ${secs("🌱 养成方向", pts(c.build))}
        ${secs("🔮 秘术 Arcana", arc)}
        ${secs("🐾 宠物", c.pet&&c.pet.length?`<div class="gvgc-pts">${c.pet.map(p=>`<div class="gvgc-pt">${esc(p)}</div>`).join("")}</div>`:"")}
        ${secs("🕊 翅膀/称号", c.wing&&c.wing.length?pts(c.wing):"")}
        ${c.tip?`<div class="gvgc-b gvgc-tip"><div class="gvgc-ch">💡 小贴士</div><div class="gvgc-pt">${esc(c.tip)}</div></div>`:""}
      </div>
    </div>`;
  }).join("");
  return `<div class="gv-lv1-title">🧭 职业介绍 <span class="gvt">${list.length}大职业 · 二级切换</span></div>
    <div class="gv-clstab">${tabs}</div>
    <div class="gv-clspane">${bodies}</div>`;
}
function gvGuideBlk(arr){
  return (arr||[]).map(it=>`<div class="gvg-item"><div class="gvg-h">${esc(it[0])}</div>${Array.isArray(it[1])?`<div class="gvg-pts">${it[1].map(p=>`<div class="gvg-pt">${esc(p)}</div>`).join("")}</div>`:`<div class="gvg-d">${esc(it[1])}</div>`}</div>`).join("");
}
function gvGuideSeg(g,gd,pane){
  if(!gd)return "";
  if(pane==="play"){
    const cls=(gd.classes&&gd.classes.length)?`<div class="gvg-cls">${gvClassCard(gd.classes)}</div>`:"";
    return `<div class="gv-lv1-title">🎮 游戏怎么玩 <span class="gvt">快速上手</span></div>${cls}<div class="gvg-stack">${gvGuideBlk(gd.play)}</div>`;
  }
  if(pane==="terms"){
    const ts=(gd.terms||[]);
    // 深度术语：三元组 [术语,释义,{k,intro,pts,seo,ads,faq}]
    const hasDeep=ts.some(t=>t&&t.length>=3);
    let body;
    const gsStar="<span class=\"gs-stars\">★★★★★</span>";
    const gsBadge="<span class=\"gs-badge\">重点词汇</span>";
    const gsCard=t=>{
      if(!t||!t[0])return "";
      const d=(t.length>=3&&t[2])?t[2]:{};
      const name=esc(t[0]);
      const tags=(d.k||[]).map(x=>`<span class="gs-tag">${esc(x)}</span>`).join("");
      const sum=esc(d.intro||t[1]||"");
      const col=(ic,title,arr)=>(arr&&arr.length)?`<div class="gs-c"><div class="gs-ch">【${ic}】${title}</div>${arr.map(p=>`<p>${esc(p)}</p>`).join("")}</div>`:"";
      const cols=[col("📌","关键要点",d.pts),col("🔎","运营落点",d.seo),col("🏷️","投放参考",d.ads),col("🎧","客服话术",d.faq)].join("");
      return `<div class="gs-term"><span class="gs-side"></span><div class="gs-top"><b class="gs-name">${name}</b>${gsStar}${tags}${gsBadge}</div><div class="gs-sum">${sum}</div>${cols?`<div class="gs-cols">${cols}</div>`:""}</div>`;
    };
    if(hasDeep){
      body=ts.map(t=>gsCard(t)).join("");
    } else {
      body=ts.map(t=>(t&&t[0])?`<div class="gs-term"><span class="gs-side"></span><div class="gs-top"><b class="gs-name">${esc(t[0])}</b>${gsStar}${gsBadge}</div><div class="gs-sum">${esc(t[1]||"")}</div></div>`:"").join("");
    }
    return `<div class="gv-lv1-title">📖 术语速记 <span class="gvt">SEO/投放/客服必懂</span></div>${body?`<div class="gs-stack">${body}</div>`:`<div class="gv-empty">暂无术语</div>`}`;
  }
  if(pane==="eco")return `<div class="gv-lv1-title">💰 金币与卡经济 <span class="gvt">交易玩法</span></div><div class="gvg-stack">${gvGuideBlk(gd.eco)}</div>`;
  if(pane==="ops")return `<div class="gv-lv1-title">🚀 运营&FAQ <span class="gvt">各部门落地</span></div><div class="gvg-stack">${gvGuideBlk(gd.ops)}</div>`;
  return "";
}
function gvRender(g){
  const pb=pbook(g);
  const th=GAME_THEME[g.key]||GAME_THEME._default;
  const now=gvTodayMark();
  const heroImg=(pb.gallery&&pb.gallery[0])||g.cover_url;
  const hero=heroImg?`style="background-image:url('${esc(heroImg)}')"`:"";
  // 节点排序：时间升序为主轴；同时间优先主事件(上线/开售/正式)在前、跟进(估算/删档/问题)在后
  const evPrio=ev=>{const e=ev.estimated?2:0;const t=(ev.type||"");return e+(/上线|开售|开服|发售|测试|公测|抢先/.test(t)?0:1)*0.5;};
  const nodes=(g.events||[]).slice().sort((a,b)=>{const as=a._startUTC?a._startUTC.getTime():NaN,bs=b._startUTC?b._startUTC.getTime():NaN;if(!isNaN(as)&&!isNaN(bs)){if(as===bs)return evPrio(a)-evPrio(b);return as-bs;}const ad=a._start||a.date||"",bd=b._start||b.date||"";return ad<bd?-1:ad>bd?1:0;});
  // 时间轴按状态分tab：进行中=未结束(live+upcoming)，已完成=done；每组内严格时间序
  const tlGroups={live:[],done:[]};
  nodes.forEach(ev=>{const st=evStatus(ev);(st==="done"?tlGroups.done:tlGroups.live).push(ev);});

  const tlDef="live";
  const tlPane=(st)=>{
    const arr=tlGroups[st]||[];
    return `<div class="gv-tl-pane ${st===tlDef?"on":""}" data-tl="${st}">${arr.length?arr.map(ev=>gvNodeHtml(g,ev)).join(""):`<div class="gv-empty">暂无可展示节点</div>`}</div>`;
  };
  const tlTabs=[["live","🔴 进行中",st=>tlGroups.live.length],["done","✅ 已完成",st=>tlGroups.done.length]];
  const nodesHtml=`<div class="gv-tl">
    <div class="gv-tl-tabs">${tlTabs.map(([key,label])=>`<span class="gv-tl-tab ${key===tlDef?"on":""}" data-tl="${key}"><i class="gv-tl-ic">${label[0]}</i><b class="gv-tl-lb">${label.slice(1)}</b><em class="gv-tl-c">${tlGroups[key].length}</em></span>`).join("")}</div>
    <div class="gv-tl-body">${tlPane("live")}${tlPane("done")}</div>
  </div>`;
  const phaseHtml=window.FS_GAME_DAILY_MODE==="history"&&g.phaseboard?renderPhaseboard(g.phaseboard):"";
  const calendar=g.activity_calendar;
  const calendarHtml=calendar?`<section aria-label="FC27活动日历"><div class="gv-lv1-title">📅 FC27 活动日历</div><p>${esc(calendar.source)}。${esc(calendar.source_note)}</p><div class="gvg-stack">${gvGuideBlk(calendar.events.map(r=>[r[0]+" · "+r[1],r[2]+" 至 "+r[3]+"｜"+r[4]+"｜"+r[5]+"（原表标注）｜市场等级："+"★".repeat(r[7])+"☆".repeat(5-r[7])+"。"+r[6]]))}</div></section>`:"";
  const timelineHtml=dailyIntelHtml(g)+calendarHtml+(phaseHtml||nodesHtml);
// 二级：主营矩阵（星级5最高，按重点降序）
  const starHtml=n=>{const on=n,off=5-n;let s="";for(let i=0;i<5;i++)s+=i<on?'<span class="st on">★</span>':'<span class="st">☆</span>';return s;};
  // 横向作战室（5星重点）：为什么→怎么做→效果→优化→对比→参考
  const wmr=l=>`<div class="wm-l"><b>${l[0]}</b><span>${l[1]}</span></div>`;
  const focusB=(pb.biz||[]).filter(b=>(b.star||0)>=5).sort((a,b)=>(b.star||0)-(a.star||0)).map(b=>{
    const cmpHtml=(b.cmp||[]).map(c=>`<div class="wc-row"><span class="wc-n">${esc(c[0])}</span><span class="wc-d">${esc(c[1])}</span><span class="wc-tag ${c[2]==="优势"?"wc-win":c[2]==="借鉴"?"wc-br":"wc-mid"}">${esc(c[2])}</span></div>`).join("");
    const cmpWrap=cmpHtml?`<div class="wm-block"><div class="wm-t">⚖️ 对标与参考</div><div class="wc-wrap">${cmpHtml}</div></div>`:"";
    const refHtml=(b.refs||[]).map(r=>`<div class="gv-ref"><span class="grf-n">${esc(r[0])}</span><span class="grf-tag ${(r[1]||"").toLowerCase()==="c2c"?"ct-c":"ct-b"}">${esc(r[1]||"")}</span><span class="grf-s">${esc(r[2]||"")}</span></div>`).join("");
    return `<div class="gv-warroom">
      <div class="gv-wh">
        <div class="gv-wh-l"><div class="gv-biz-head">${esc(b.name)}</div><div class="gv-biz-star">${starHtml(b.star||0)}</div></div>
        <span class="gv-biz-type">${esc(b.type||"")}</span>
        <span class="gv-focus">🎯 重点作战方向</span>
      </div>
      <div class="gv-wp">${esc(b.desc||"")}</div>
      <div class="gv-wm">
        ${wmr(["🎯 为什么做",b.why||""])}
        ${wmr(["🛠 怎么做",b.how||""])}
        ${wmr(["📈 效果预期",b.eff||""])}
        ${wmr(["⚙ 持续优化",b.opt||""])}
      </div>
      <div class="gv-wm2">${cmpWrap}${refHtml?`<div class="wm-block"><div class="wm-t">🔗 同行网站参考</div><div class="gv-refs">${refHtml}</div></div>`:""}</div>
    </div>`;
  }).join("");
  const bizHtml=(pb.biz||[]).filter(b=>(b.star||0)<5).slice().sort((a,b)=>(b.star||0)-(a.star||0)).map(b=>{
    const refs=(b.refs||[]).map(r=>`<div class="gv-ref"><span class="grf-n">${esc(r[0])}</span><span class="grf-tag ${(r[1]||"").toLowerCase()==="c2c"?"ct-c":"ct-b"}">${esc(r[1]||"")}</span><span class="grf-s">${esc(r[2]||"")}</span></div>`).join("");
    return `<div class="gv-biz"><div class="gv-biz-top"><div class="gv-biz-head">${esc(b.name)}</div><div class="gv-biz-star">${starHtml(b.star||0)}</div><span class="gv-biz-type">${esc(b.type||"")}</span></div><div class="gv-biz-pri">${esc(b.desc||"")}</div>${refs?`<div class="gv-refs">${refs}</div>`:""}</div>`;
  }).join("");
  // 二级：增值「摇钱树」方向
  const bonusHtml=pb.bonus?`<div class="gv-bonus">
    <div class="gv-bonus-h"><span class="gv-bonus-ic">💎</span><div><div class="gv-bonus-t">${esc(pb.bonus.title)}</div><div class="gv-bonus-s">${esc(pb.bonus.desc)}</div></div></div>
    <div class="gv-bonus-grid">${(pb.bonus.items||[]).map((b,i)=>`<div class="gv-bonus-item">
      <div class="gv-bonus-n"><span class="gv-bonus-no">${String(i+1).padStart(2,"0")}</span><span class="gv-bonus-i">${b.i}</span></div>
      <div class="gv-bonus-name">${esc(b.n)}</div>
      <div class="gv-bonus-h2">${esc(b.h)}</div>
      <div class="gv-bonus-d">${esc(b.d)}</div>
    </div>`).join("")}</div>
  </div>`:"";
  // 三级：部门矩阵（等字数排版）
  const deptHtml=(pb.dept||[]).map((d,i)=>`<div class="gv-dept"><div class="gv-dept-h"><span class="gv-dept-idx">${String(i+1).padStart(2,"0")}</span>${esc(d[0])}</div><div class="gv-dept-s">${esc(d[1])}</div></div>`).join("");
  // 四级：横向大卡，工具 / Wiki 分开（访问量按 visit 数值降序）
  const gvFmtVis=v=>{const n=+v;if(!n)return"";return n>=1e6?(n/1e6).toFixed(1).replace(/\.0$/,"")+"M":n>=1e3?(n/1e3).toFixed(1).replace(/\.0$/,"")+"K":""+n};
  const toolCard=t=>{
    const hostSafe=t.host||urlLabel(t.url);
    const vis=t.visits?`<span class="gv-tc-vis" title="月访问量">▸${gvFmtVis(t.visits)}</span>`:"";
    return `<div class="gv-toolrow">
      <div class="gv-tr-img" style="background-image:url('${esc(t.img||"")}')"></div>
      <div class="gv-tr-body">
        <div class="gv-tcname">${esc(t.name)}${vis}<span class="gv-tchost">${esc(hostSafe)}</span><span class="gv-tc-tag">${esc(t.tag||"工具")}</span></div>
        <div class="gv-tct">${esc(t.title||"")}</div>
        <div class="gv-tcst">${esc(t.sub||"")}</div>
        <div class="gv-tr-points">${(t.points||[]).map(p=>`<div class="gv-tr-pt">${esc(p)}</div>`).join("")}</div>
        ${t.url?`<a class="src-link" href="${esc(t.url)}" target="_blank" rel="noopener">🔗 访问 ${esc(t.name)}</a>`:""}
      </div>
    </div>`;
  };
  const srtArr=a=>(a||[]).filter(t=>t&&t.name).sort((x,y)=>(+y.visits||0)-(+x.visits||0));
  const toolHtml=srtArr(pb.tools).map(toolCard).join("");
  const wikiHtml=srtArr(pb.wikis).map(toolCard).join("");
  const deptCt=pb.dept?pb.dept.length:0;
  const gd=gameGuideData?.guide[g.key];
  const guideHtml=(gd&&Object.keys(gd).some(k=>(gd[k]&&gd[k].length)))?"1":"";
  const clsHtml=(gd&&gd.clsDocs&&gd.clsDocs.length)?"1":"";
  const platHtml=g.platform_pricing?(()=>{
    const pp=g.platform_pricing;
    const chips=(g.platforms||[]).map(x=>`<span class="gv-plat-chip">${esc(x)}</span>`).join("");
    const rows=(pp.rows||[]).map(r=>{
      const free=(r.price||"").indexOf("免费")===0;
      return `<tr><td class="pp">${esc(r.p)}</td><td class="pr${free?" free":""}">${esc(r.price)}</td></tr>`;
    }).join("");
    return `<div class="gv-plat">
      <div class="gv-plat-list">${chips}</div>
      <table class="gv-price"><tbody>${rows}</tbody></table>
      ${pp.note?`<div class="gv-plat-note"><b>说明：</b>${esc(pp.note)}</div>`:""}
    </div>`;
  })():"";
  return `<div class="gv" data-theme="${esc(th.id)}" style="--g-a:${th.c1};--g-b:${th.c2};--g-grad:${th.grad};--g-glow:${th.glow}">
    <div class="gv-hero" ${hero}>
      <div class="gv-hero-veil"></div>
      <div class="gv-hero-char">${th.fig||""}</div>
      <button class="gv-close">✕</button>
    <div class="gvh">
      <div style="flex:1;min-width:0">
        <div class="gvh-badge tier-${esc(g.tier)}" style="display:inline-block">${esc(g.tier)} 级 · ${esc(g.group)}运营组</div>
        <div class="gvh-title">${esc(g.name_cn||g.name_en)}</div>
        <div class="gvh-sub">${esc(g.name_en)} · 负责人 ${esc(g.owner)} · ${esc(g.publisher||g.developer||"")}</div>
      </div>
      <div class="gvh-badge" style="background:var(--s)">内部数据 · 禁转载</div>
    </div>
  </div>
  <div class="gv-nav">
    <span class="gv-tab on" data-lv="ov"><i class="gv-tab-n">01</i><i class="gv-tab-ic">📊</i>游戏概览</span>
    <span class="gv-tab" data-lv="biz"><i class="gv-tab-n">02</i><i class="gv-tab-ic">🎯</i>经营倾向</span>
    <span class="gv-tab" data-lv="intel"><i class="gv-tab-n">03</i><i class="gv-tab-ic">📡</i>导入情报</span>
    <span class="gv-tab" data-lv="tool"><i class="gv-tab-n">04</i><i class="gv-tab-ic">🧰</i>工具 WIKI</span>
    ${clsHtml?`<span class="gv-tab" data-lv="cls"><i class="gv-tab-n">05</i><i class="gv-tab-ic">🧭</i>职业介绍</span>`:""}${guideHtml?`<span class="gv-tab" data-lv="play"><i class="gv-tab-n">06</i><i class="gv-tab-ic">🎮</i>玩法上手</span>
    <span class="gv-tab" data-lv="terms"><i class="gv-tab-n">07</i><i class="gv-tab-ic">📖</i>术语速记</span>
    <span class="gv-tab" data-lv="eco"><i class="gv-tab-n">08</i><i class="gv-tab-ic">💰</i>金币经济</span>
    <span class="gv-tab" data-lv="ops"><i class="gv-tab-n">09</i><i class="gv-tab-ic">🚀</i>运营落地</span>`:""}
    <span class="gv-tab" data-lv="dept"><i class="gv-tab-n">10</i><i class="gv-tab-ic">🤝</i>关联部门</span>
  </div>
  <div class="gv-body">
    <!-- 一级：运营概览 + 基础介绍&核心玩法 + 时间轴 -->
    <div data-pane="ov">
      <div class="gv-sec"><span class="gs-ico">📌</span><span class="gs-txt"><span class="gs-name">运营概览</span><span class="gvt">一级</span></span></div>
      <div class="gv-topline">
        <div class="gv-info"><div class="k">当前日期</div><div class="v">${now}</div></div>
        <div class="gv-info"><div class="k">级别</div><div class="v">${esc(g.tier)}</div></div>
        <div class="gv-info"><div class="k">可经营服务</div><div class="v" style="font-size:12px">${esc((g.key_services||(g.services||[]).join("、")||"—"))}</div></div>
        <div class="gv-info"><div class="k">运营组</div><div class="v">${esc(g.group)} · ${esc(g.owner)}</div></div>
      </div>
      <div class="gv-sec"><span class="gs-ico">🎮</span><span class="gs-txt"><span class="gs-name">支持平台与购买价格</span><span class="gvt">美区参考价</span></span></div>
      ${platHtml}
      <div class="gv-sec"><span class="gs-ico">🧠</span><span class="gs-txt"><span class="gs-name">基础介绍与核心玩法</span><span class="gvt">一级</span></span></div>
      <div class="gv-core">${esc((pb.core&&!/待补充该游戏/.test(pb.core))?pb.core:(g.intro||"—"))}</div>
      ${(pb.gallery||[]).length?`<div class="gv-gallery">${pb.gallery.map(u=>`<img class="gv-gi" src="${esc(u)}" alt="official art" loading="lazy" onerror="this.style.display='none'">`).join("")}</div>`:""}
      ${(pb.tips||[]).map(t=>`<span class="gv-pill">${esc(t)}</span>`).join("")}
      <div class="gv-sec"><span class="gs-ico">⏱</span><span class="gs-txt"><span class="gs-name">关键时间轴</span><span class="gvt">${phaseHtml?"三轴筛选 · 点击节点看阶段":"点击节点看阶段"}</span></span></div>
      ${timelineHtml}
    </div>
    <!-- 二级：经营打法 -->
    <div data-pane="biz" style="display:none">
      <div class="gv-lv1-title">🛒 主营经营打法 <span class="gvt">二级 · MMOEXP 七大品类</span></div>
      ${gvLvBanner(pb,1)}
      ${focusB?`<div class="gv-focuswrap">${focusB}</div>`:""}
      ${bonusHtml}
      <div class="gv-bizgrid">${bizHtml}</div>
    </div>
    <!-- 导入情报 -->
    <div data-pane="intel" style="display:none"><div class="gv-guide">${gvIntelSeg(g)}</div></div>
    <!-- 三级：部门覆盖 -->
    <div data-pane="dept" style="display:none">
      <div class="gv-lv1-title">🏢 部门经营覆盖 <span class="gvt">三级 · ${deptCt} 个部门</span></div>
      ${gvLvBanner(pb,2)}
      <div class="gv-deptgrid">${deptHtml}</div>
    </div>
    <!-- 四级：工具&Wiki 分开 -->
    <div data-pane="tool" style="display:none">
      <div class="gv-lv1-title">🧰 工具 WIKI <span class="gvt">四级 · 外部站点资源</span></div>
      ${gvLvBanner(pb,3)}
      ${(toolHtml||wikiHtml)?`<div class="gv-tooltab">
        <span class="gv-tt on" data-w="tool">⚙ 工具 <em class="gv-tt-c">${(pb.tools||[]).filter(t=>t&&t.name).length}</em></span>
        <span class="gv-tt" data-w="wiki">📖 WIKI <em class="gv-tt-c">${(pb.wikis||[]).filter(t=>t&&t.name).length}</em></span>
      </div>
      <div class="gv-ttpanel on" data-w="tool">${toolHtml?`<div class="gv-toolstack">${toolHtml}</div>`:`<div class="gv-empty">暂无工具资源，待补充</div>`}</div>
      <div class="gv-ttpanel" data-w="wiki">${wikiHtml?`<div class="gv-toolstack">${wikiHtml}</div>`:`<div class="gv-empty">暂无 Wiki 资源，待补充</div>`}</div>`:""}
    </div>
    <!-- 职业介绍：六大职业中文攻略（仅游戏有 clsDocs 数据时显示） -->
    <div data-pane="cls" style="display:none">${clsHtml?`<div class="gv-guide">${gvClassGuide(gd.clsDocs)}</div>`:""}</div>
    <!-- 五级：攻略指南（玩法/术语/经济/运营 四类，仅游戏有 guide 数据时显示） -->
    <div data-pane="play" style="display:none">${guideHtml?`<div class="gv-guide">${gvGuideSeg(g,gd,"play")}</div>`:""}</div>
    <div data-pane="terms" style="display:none">${guideHtml?`<div class="gv-guide">${gvGuideSeg(g,gd,"terms")}</div>`:""}</div>
    <div data-pane="eco" style="display:none">${guideHtml?`<div class="gv-guide">${gvGuideSeg(g,gd,"eco")}</div>`:""}</div>
    <div data-pane="ops" style="display:none">${guideHtml?`<div class="gv-guide">${gvGuideSeg(g,gd,"ops")}</div>`:""}</div>
  </div>`;
}
function gvLvBanner(pb,idx){
  const imgs=(pb.gallery||pb.art||[]).filter(Boolean);
  // 各级 banner 优先用专门的宽幅 banner 图（gallery[1]，人物完整），避免 cover 裁切头脚
  let img="";
  if(/wide/i.test(imgs[1]||""))img=imgs[1];
  else{const pos=(idx>=0&&idx<imgs.length)?idx:(imgs.length?0:-1);img=pos>=0?imgs[pos]:"";}
  if(!img)return "";
  const tag=["","二级 · 经营打法","三级 · 部门覆盖","四级 · 工具WIKI"][idx]||"";
  return `<div class="gv-lvbanner" style="background-image:url('${esc(img)}')"><span class="gv-lvbt">${esc(tag)}</span></div>`;
}
function urlLabel(u){try{const h=new URL(u);return h.hostname.replace(/^www\./,"");}catch(e){return u;}}

/* ===== 导入情报 · 横版 Tab 渲染 ===== */
function kwHighlight(txt,kwMap){
  if(!txt)return "";
  let s=String(txt);
  // 按模块维度关键词高亮：kw 词 → 强调色
  (kwMap||[]).forEach(function(kw){
    if(!kw.w)return;
    const cls=kw.cls||"kw";
    const re=new RegExp("("+kw.w.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")+")","g");
    s=s.replace(re,"<b class='"+cls+"'>$1</b>");
  });
  return s;
}
const AION2BRIEF={"updated":"2026-09-30 13:30","mode":"manual","note":"全球版抢先体验开跑日实况：09-30 抢先体验(Founder) 开跑，10-05 免费上线，关键期重点追踪","cats":[{"code":"version","name":"版本动态","ic":"🛠️","tag":["抢先体验","正式上线","版本资料片"],"tagT":"gray","items":["全球版抢先体验(Advanced Access) 9月30日 13:00 UTC 开跑，限创始人包玩家，提前5天入场","正式免费上线定档 10月5日 13:00 UTC（Steam / NC PURPLE 双端，10 种语言）","美洲/欧洲/亚洲服务器分批部署，阵营各服独立且与敌对阵营服配对（深渊跨服）","此前 9月17-18 发售规模测试(Launch Scale Test)已结束，37级封顶·12小时PVE，数据已删档不继承","Steam 锁国区需境外账号，社区已出汉化包；客户端约65GB，预下载已开放"],"tm":["09-30","10-05","09-30","09-18","09-30"]},{"code":"market","name":"金币经济","ic":"💰","tag":["闭环框架","产出消耗","双货币","会员门槛"],"tagT":"gray","note":"MMOEXP 视角：从货币源头到变现终端的关键期经济闭环分析（全球版上线 09-30/10-05）","items":["金币经济已升级为闭环分析框架（4 大维度），供全岗位从经营视角读懂 Eternal Aion 2 生态","2026-10-22 静态对照：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"tm":["09-30","10-22 静态对照"],"framework":{"headline":{"ic":"💰","t":"Kinah 经济闭环分析框架 · 货币源头→变现终端","s":"面向全公司岗位：运营盯周期·客服盯风险·销售盯货源·市场盯节奏·管理盯回报"},"dims":[{"eid":"1","ic":"🏭","grp":"产出与消耗","tag":"产出效率 × 回收机制","judge":"核心研判：币价取决于'印钞机'与'回收站'的相对强度，产出硬上限+高额回收=BV(币值)稳定，反之则通胀崩盘","points":["<b>产出端(印钞机)：<\/b>摸排脚本/人工刷币效率天花板——日常任务、副本、野外精英怪的 Kinah 产出排序","<b>硬性上限：<\/b>验证是否存在每日疲劳值/单账号产出限制/LP 血色疲劳，直接决定工作室单号最大产能","<b>消耗端(回收站)：<\/b>紧盯 AION2 是否延续传送费/买药/装备强化/魔石镶嵌刚性消耗，及新增的技能学习费/重置费","<b>回收强度：<\/b>系统是否设高额且不可免除的回收机制(交易税/拍卖手续费/强涨概率坑)，这是维持货源价格的关键阀门"],"mm":"MMOEXP 动作：开服第1周实测单号产币上限 → 反推 Kinah 合理售假与成本线 → 命中'硬上限+强回收'则作长线屯货"},{"eid":"2","ic":"🔁","grp":"双货币交互","tag":"Quna ↔ Kinah 壁垒","judge":"核心研判：Quna 与 Kinah 能否官方互换、有无限价，决定利润模型是'贩币'还是'做硬通货代理'","points":["<b>官方交易所：<\/b>验证玩家能否直接用 Quna 购买他人 Kinah，官方是否设价格上下限/手续费","<b>硬通货媒介：<\/b>若 Kinah 直售受限，寻找 Quna 可购、又能高价转手换 Kinah 的道具(强化石/双倍经验卡/稀有材料)","<b>套利窗口：<\/b>测算 Quna→硬通货→Kinah 的兑换损耗率，低于 3% 则是稳定现金流入口","<b>变现终端：<\/b>打通'Kinah→账号/道具→现金'的 MMOEXP 全链路，确定主推品类"],"mm":"MMOEXP 动作：首周实测官方汇率+硬通货转手率 → 锁定最优'变现媒介' → 资金沉淀在保值道具而非裸金币"},{"eid":"3","ic":"🛡️","grp":"会员/拍卖行前置","tag":"白嫖玩家压力测试","judge":"核心研判：'非充值会员能否用拍卖行'是生死线——若交易被锁在会员后，全产业链必须切'全会员号'运作，成本骤升","points":["<b>门槛测试：<\/b>实测白嫖号能否用拍卖行/Market；不能交易或税率畸高，则产业必须转全会员号","<b>会员成本：<\/b>$15/月 Special Quai 订阅，解锁拍卖行/个人交易/Quna兑换/远程仓库","<b>回本周期：<\/b>测算单号会员卡成本需几天产出 Kinah 抹平；抹平>7天 → 项目风险极高，利润被固定成本吞噬","<b>创始人包红利：<\/b>首波含 30 天会员，是首批号主窗口期，需据此设计'会员号=供货主通道'策略"],"mm":"MMOEXP 动作：48h 内完成会员/白嫖号成本·回本建模 → 决定账号矩阵是否'全员会员化' → 回本>7天即降级投入"},{"eid":"4","ic":"⚔️","grp":"阵营战与刚需","tag":"PvP 消耗 × 赛季经济","judge":"核心研判：天魔大战是资源最快消耗点，战争 + 赛季是金币/代练需求的双爆发引擎(MMOEXP 核心业务)","points":["<b>战备风向标：<\/b>阵营战前夕锁定药水/卷轴/复活道具/强化石的刚需，预测价格高点提前囤货","<b>奖励绑定：<\/b>确认阵营战奖励是否绑定防具/武器；若绑定，玩家追求极致属性 → 赛季初金币+代练需求爆发","<b>深渊空战：<\/b>AION2 核心玩法(深渊/跨服要塞战)是消耗与引流双重引擎，开服即测热度","<b>赛季节奏：<\/b>版本竞速/赛季经济周期决定'卖币'与'卖代练'的窗口期错峰"],"mm":"MMOEXP 动作：锁定首轮阵营战时间点 → 提前2周囤战备/金币 → 赛季初主推'金币+代练+装备'组合包冲量"}],"warn":{"t":"⚠ 风险红线（编辑部快查）","content":["会员门槛若锁定拍卖行 → 全产业链'会员号化'，单号固定成本吃掉利润，回本>7天需降级投入","官方严打 RMT(虚拟机/同步器/多号) + 同IP多号风控 → 批量号存在封号归零风险，务必隔离","韩服'商店卖属性道具'争议 → 全球版付费设计未定，若照搬将压缩白嫖流量与币价","服务器稳定性(炸服/排队)未验证 → 开服前2周暂不大额屯货，防归零"]}}},{"code":"kol_social","name":"KOL社媒","ic":"📺","tag":["Twitch主播","YouTube","Reddit","X"],"tagT":"gray","items":["NC 官宣 'WAR FOR ATREIA' 创作者赛事(9/22)，围绕 10-05 上线做体育式选秀/组队，两周赛期引流","全球版测试口碑两极：画面/飞行/捏脸获赞(MMO第一梯队)，任务重复/付费设计/稳定性遭吐槽","社区热议：65GB 仅12小时测试被调侃'大型Demo'；正式服会否照搬韩服'商店卖属性'三问","主播开荒/阵营选号/深渊空战内容成关注焦点，YouTube 教程产量随上线升温","负面热词：排队崩溃、付费模式悬念、国服缺席(不与全球版同步)"],"tm":["09-22","09-30","09-29","09-25","09-30"]},{"code":"seo","name":"SEO情报","ic":"🚀","tag":["搜索趋势","关键词排名","竞品SEO"],"tagT":"gray","items":["'AION2 / 永恒之塔2 / 抢先体验 / 上线' 相关搜索热度随 09-30/10-05 节点显著抬升","竞品词：Kinah/金币/代练/会员 关键词竞争度上升，关注排名占位","NC 官网与 Steam 商店页为核心权威入口，官方资讯页为版本词第一来源","三问词(能否玩到/锁区/国服)带来长尾流量，攻略站可借势"],"tm":["09-28","09-30","09-30","09-27"]},{"code":"content","name":"内容攻略","ic":"🧩","tag":["职业攻略","流派构建","刷金路线"],"tagT":"gray","items":["全球版首发 8 大职业(剑星/杀星/弓星/魔道星/治愈星等)，职业/阵营差异为攻略核心","自由飞行+水陆空无缝切换为特色卖点，刷金路线/阵营选号攻略需求旺","8月科隆展/TGS 2026 试玩内容发酵，职业强度榜单与开荒路线内容走热","角色编辑器口碑(MMO第一梯队)催生捏脸/外观类攻略需求"],"tm":["09-30","09-29","08-21","08-24"]},{"code":"esports","name":"电竞赛事","ic":"🏆","tag":["创作者赛事","世界首杀","版本竞速"],"tagT":"gray","items":["NC 'WAR FOR ATREIA' 创作者赛事(10-05上线期)以选秀/战队形式两周比拼，为曝光主阵地","深渊空战/跨服要塞战为核心竞技点，世界首杀/阵营战竞速话题待开服放大","官方直播团队推进上线护航，创作者对冲催生观赛流量","暂无官方正规电竞联赛体系，仍以创作者生态+内部赛事为主"],"tm":["10-05","09-30","09-30","09-30"]},{"code":"exploit","name":"漏洞预警","ic":"⚠️","tag":["刷金漏洞","作弊外挂","封号潮"],"tagT":"gray","note":"官方对RMT打击严，多号/同步器/挂机刷金为风控重点","items":["官方明令打击现实货币交易(RMT)：虚拟机、同步器、挂机刷小号均为重点打击对象","同IP多号易触发风控，账号业务注意批量注册/换绑风险红线","韩服曾现'商店卖属性道具'争议，全球版付费设计成关注焦点，留意是否照搬","测试期爆发服务器稳定性问题(炸服/掉线/排队)，正式服开服稳定性待验证"],"tm":["09-30","09-28","09-30","09-25"]}]};
const WOWFOREVERBRIEF={"updated":"2026-10-05 16:30","mode":"manual","note":"《魔兽世界：永恒》全球上线关键期（11/4 PST = 北京 11/5 07:00），紧盯首发热度、四种规则集生态、金币账号行情与天裔精灵/传承系统内容","cats":[
 {"code":"version","name":"版本动态","ic":"🛠️","tag":["全球上线","Beta","规则集"],"tagT":"gray","items":[
  "《魔兽世界：永恒》11月4日 15:00 PST 全球上线（北京时间 11/5 07:00），含于现有订阅/游戏时间，无需单独购买",
  "公开 Beta 9/17–10/21 已结束，购买指定组合包可得资格，反馈用于首发准备",
  "首发提供 Normal / PvP / Roleplaying 三种规则集，Hardcore 硬核规则集上线后加入",
  "全新永久版 Azeroth 在重制经典魔兽基础上续写，等级上限 60 起步并持续演进",
  "新增天裔精灵(Skyborne)种族与传承(Legacy)系统，微风光之岛为 1–12 级起始区"
 ],"tm":["10-05","10-21","10-05","10-05","09-25"]},
 {"code":"market","name":"金币/行情","ic":"💰","tag":["新服经济","账号","代练"],"tagT":"gray","items":[
  "首发为全新永久世界，金币经济从零起步，开服初期物资稀缺、币价波动剧烈，是建仓黄金窗口",
  "代练与升级需求在开服首周集中爆发，供应稀缺、溢价空间大",
  "天裔精灵新种族带动升级与起号需求，传承(Legacy)系统提升长期留存与复购",
  "订阅制门槛（需游戏时间/月卡）天然过滤部分用户，付费玩家消费意愿与客单价较高"
 ],"tm":["10-05","10-05","10-05","10-05"]},
 {"code":"kol_social","name":"KOL社媒","ic":"📺","tag":["主播","UGC","舆情"],"tagT":"gray","items":[
  "BlizzCon 2026 官方面板集中公布玩法，主流魔兽主播 Alpha/Beta 试玩内容已在 Twitch/YouTube 铺开",
  "官方 Podcast 与开发者问答持续释放新种族、新地图信息，创作者 UGC 产量稳步上升",
  "社区对永久版 + 四种规则集（尤其 Hardcore）期待与争议并存，舆情以正向为主",
  "需盯防首发日服务器排队、登录问题引发的负向舆情节奏"
 ],"tm":["09-25","10-05","10-05","10-05"]},
 {"code":"seo","name":"SEO情报","ic":"🚀","tag":["搜索趋势","关键词","竞品"],"tagT":"gray","items":[
  "\"wow forever\" 相关搜索量随上线临近持续走高，上线前是关键词占位的最后窗口",
  "永久版/新种族/规则集相关长尾词竞争尚未饱和，利于落地页与攻略页卡位",
  "需检测竞品在 wow forever 词条上的 SEO 占位与投放动作"
 ],"tm":["10-05","10-05","10-05"]},
 {"code":"content","name":"内容攻略","ic":"🧩","tag":["天裔精灵","传承","规则集"],"tagT":"gray","items":[
  "天裔精灵(Skyborne)种族详解与起始区（微风光之岛）攻略需求集中",
  "传承(Legacy)系统机制解析与长期养成路线是开服后核心内容点",
  "四种规则集（Normal/PvP/RP/Hardcore）选择指南与职业推荐内容流量高"
 ],"tm":["10-05","10-05","10-05"]},
 {"code":"esports","name":"电竞赛事","ic":"🏆","tag":["首杀","竞速","社区活动"],"tagT":"gray","items":[
  "官方以玩法规则与社区活动为主，暂无独立电竞联赛排期",
  "首发期团本首杀、升级竞速与 Hardcore 生存挑战会带来明显流量峰值",
  "头部主播竞速/首杀事件可作为内容与账号需求的流量锚点"
 ],"tm":["10-05","10-05","10-05"]},
 {"code":"exploit","name":"漏洞预警","ic":"⚠️","tag":["脚本","外挂","封号"],"tagT":"gray","items":[
  "开服首日需预警刷金脚本、自动化机器人对新服经济的冲击",
  "Hardcore 规则集对外挂/作弊管控最严，连带账号封禁风险高，货源需严格审核",
  "盯防暴雪首轮封号潮与账号冻结通报，提前备好赔付/补货 SOP"
 ],"tm":["10-05","10-05","10-05"]}
]};
const MAPLESTORYBRIEF={"updated":"2026-10-22 04:42 UTC","mode":"manual","note":"Classic World 10/21 开服 + 正式服 11 月 v272 双线；两服共用账号与 NX，但进度、经济与职业体系不互通","cats":[{"code":"version","name":"版本动态","ic":"🛠️","tag":["Classic 开服","v272","KMS 领先"],"tagT":"gray","items":["Classic World 10/21 18:00 UTC 全球开服：Lv100 封顶、四职业两转十条分支、六个 Boss（Nexon Grand Launch Release Notes，10-21）","创始人通道 10/06 开放，创始人包 10/14 23:59 PDT 停售；道具须 11/30 23:59 UTC 前领取（Nexon FAQ）","GMS 当前 v271（芙莉莲联动）；v272 为 11 月主版本，PTS 10/29-11/01，正式日期未公布（Nexon News，10-07）","Classic 的 Forgotten Hollow 区域 11 月开放（Release Notes，10-21）","KMS 已到 1.2.419（10/02 全职业平衡与新强化系统），版本节奏领先全球服，可作前瞻信号（Orange Mushroom，10-15）"],"tm":["10-21","10-21","10-07","10-21","10-15"]},{"code":"market","name":"金币/行情","ic":"💰","tag":["Meso","Classic","Heroic/Interactive"],"tagT":"gray","items":["Classic 经济从零重建：只有 Meso 与 NX/Leaf Points，没有可引用的官方价格指数；第三方挂单仅作报价观察，不能当成交价，摆摊机制和成交采样待游戏内验证（判断，待核）","G2G 已单开 MapleStory Classic World Mesos 类目，说明第三方报价已形成；本轮未取价，不作价格结论（10-22 核）","正式服 Meso 需求锚定 Star Force（消耗 Meso）与潜能；Heroic 服不可跨账号交易，只有代练与账号需求（官方说明）","NX 为两服共享余额；Maple Points 不跨到 Classic，Leaf Points 是 Classic 现金货币（Nexon FAQ）"],"tm":["10-21","10-22","10-22","10-21"]},{"code":"kol_social","name":"KOL社媒","ic":"📺","tag":["开服直播","怀旧","社区"],"tagT":"gray","items":["官方开服预告片与 10/17 MapleStory Fest 带来创作者回流，Classic 实况与怀旧内容集中上线（Nexon 官方）","Twitch/YouTube 以 Lv1-100 实况、二转选择与 Boss 首杀为主；具体观看数据本轮未取，不做排序","Discord/Reddit 是 Classic 主要讨论场，RMT 与封号通报扩散快，负面舆情会直接影响成交（社区观察）"],"tm":["10-21","10-22","10-22"]},{"code":"seo","name":"SEO情报","ic":"🚀","tag":["双词簇","Classic","内容缺口"],"tagT":"gray","items":["关键词分两簇：classic world（mesos/builds/Lv100/boss/pq）与正式服（maplestory mesos/legion/link skill/star force），落地页不可共用","Classic 首月竞品以攻略与经济解读内容为主（IGGM 已连发多篇），交易词竞争仍在早期（判断）","缺口：未取得关键词量级工具回执，本轮不排优先级；建议下一轮用同一工具对两簇各取 20 词"],"tm":["10-22","10-22","10-22"]},{"code":"content","name":"内容攻略","ic":"🧩","tag":["二转","六 Boss","HEXA"],"tagT":"gray","items":["Classic 需求集中：Lv1-100 练级路线、二转分支怎么选、六个 Boss 打法、Kerning PQ、Crafting/Citizenship","正式服需求：v272 前瞻、HEXA 六转、Legion/Link 养成、周 Boss 与 Star Force 成本","缺口：当前上线版没有三转（三转仅存在于早期 CoT2 测试数据），官方未公布三转与新区域时间表，攻略不要提前写三转内容"],"tm":["10-21","10-22","10-21"]},{"code":"esports","name":"电竞赛事","ic":"🏆","tag":["不适用","社区竞速"],"tagT":"gray","items":["不适用：官方站未见 MapleStory 电竞联赛板块，本维度按“无电竞”处理，不硬凑赛事（判断）","可替代观察：Boss 首杀、升级竞速与版本活动挑战，可作为内容与投放节点，但不是官方赛事"],"tm":["10-22","10-22"]},{"code":"exploit","name":"漏洞预警","ic":"⚠️","tag":["RMT 封禁","交易锁","反外挂"],"tagT":"gray","items":["官方明确 GMS 与 Classic 为同一账号、同一处罚标准，一封两服，换服不能规避（Nexon Maple Memo）","新账号交易受限：角色达 Lv15 后 24 小时才开放全部交易，批量小号走量会被卡在交易锁上（Release Notes，10-21）","社区通报开服前已有 RMT 永久封禁批次，具体数字来自社区转述、未见官方公告列明，标待核","官方上线 Lie Detector/Truth Booth 反异常行为；脚本多开与站内喊话是主要触发点（Release Notes）"],"tm":["10-21","10-21","10-22","10-21"]}]};
const GTA6BRIEF={"updated":"2026-10-05 16:30","mode":"manual","note":"《侠盗猎车手6》主机首发节点（11/19，仅 PS5/Xbox），首发以账号观察为主；真正的金币/Online 经济窗口在 2027 PC 版上线之后","cats":[
 {"code":"version","name":"版本动态","ic":"🛠️","tag":["发售","主机","PC版"],"tagT":"gray","items":[
  "《侠盗猎车手6》定档 11月19日，首发仅登 PS5 / Xbox Series X|S，各地零点解锁，预载 11/12",
  "标准版 $79.99、终极版 $99.99，预购已开启，实体版仅含数字兑换码",
  "PC 版预计 2027 年推出，暂无官方确切日期",
  "此前已两次延期（2025→2026/5/26→11/19），官方近一个月多次重申准时、延期概率低"
 ],"tm":["10-05","10-05","10-05","10-05"]},
 {"code":"market","name":"金币/行情","ic":"💰","tag":["账号","观察","Online"],"tagT":"gray","items":[
  "主机单机首发期无金币生态，我们以主机账号（预购/终极版）观察与小规模交付为主",
  "首发期主机账号、首发资格类需求短期升温，需关注主机账号交付合规性",
  "真正的虚拟货币/Online 经济窗口预计在 PC 版与 GTA Online 内容成型后（2027）",
  "当前阶段标记观察位，控制备货与资源投入，避免单机档期压货"
 ],"tm":["10-05","10-05","10-05","10-05"]},
 {"code":"kol_social","name":"KOL社媒","ic":"📺","tag":["话题","主播","UGC"],"tagT":"gray","items":[
  "GTA6 是全球级话题，Game Informer 封面（14 页专题/12 张截图）与 LOVE 杂志专题持续放量",
  "Rockstar 8/27 放出 Extended Look 实机，首发前主播与创作者讨论热度极高",
  "官方原声专辑 11/19 发布，营销节奏进入发售前冲刺",
  "社区对配置、解锁时差、跳票传闻讨论密集，话题流量可作为引流抓手"
 ],"tm":["09-29","08-27","09-17","10-05"]},
 {"code":"seo","name":"SEO情报","ic":"🚀","tag":["搜索趋势","关键词","主机"],"tagT":"gray","items":[
  "\"gta 6\" 全球搜索量长期高位，发售前后将达峰值，是泛游戏流量的最大窗口",
  "主机账号、预购、解锁时间等长尾词可提前布局落地页占位",
  "PC 版相关词条（gta 6 pc）已有持续搜索，可提前为 2027 窗口养页面权重"
 ],"tm":["10-05","10-05","10-05"]},
 {"code":"content","name":"内容攻略","ic":"🧩","tag":["上手","地图","双主角"],"tagT":"gray","items":[
  "首发期上手指南、双主角（杰森/露西亚）切换与主线攻略需求集中",
  "利奥尼达州/罪恶都市地图探索与收集要素内容流量高",
  "主机解锁时差、预载与版本区别（标准/终极）指南是发售前热点"
 ],"tm":["10-05","10-05","10-05"]},
 {"code":"esports","name":"电竞赛事","ic":"🏆","tag":["Online","竞速","社区活动"],"tagT":"gray","items":[
  "单机主线暂无电竞赛事，竞技性内容以 GTA Online 与社区竞速/挑战为主",
  "首发期速通、挑战类主播内容会带来阶段性话题流量",
  "后续 Online 模式的竞技/经营活动值得在 PC 版窗口前持续观察"
 ],"tm":["10-05","10-05","10-05"]},
 {"code":"exploit","name":"漏洞预警","ic":"⚠️","tag":["主机账号","防盗","Online"],"tagT":"gray","items":[
  "主机首发期主要风险在主机账号来源安全与防盗/找回纠纷，货源需严格审核",
  "账号交付需留存凭证，规避买家恶意拒付与账号找回风险",
  "GTA Online 上线后的刷钱漏洞、外挂与封禁连坐是后续重点，现阶段保持跟踪"
 ],"tm":["10-05","10-05","10-05"]}
]};
const GAMEBRIEFS={
 "wow-forever":WOWFOREVERBRIEF,
 "maplestory":MAPLESTORYBRIEF,
 "gta6":GTA6BRIEF
};
const SA_INTEL={
  "mlb-the-show-26":{note:"Diamond Dynasty卡牌经济为运维核心，紧盯 Stubs 行情、赛季球员池更新与本作发售节点。",grp:"球类",items:{
    "version":["MLB 26 版本更新/赛季内容补丁", "Diamond Dynasty 赛季球员池更新", "服务器维护窗口"],
    "market":["Stubs(金币)行情与走势", "球员卡市场峰值/低谷", "比赛日促活与卡包活动"],
    "kol_social":["主流主播开包/阵容趋势", "YouTube创作者攻略产量", "Reddit/论坛社区舆情正负", "官方社媒账号动态"],
    "seo":["游戏+金币/代练关键词搜索趋势", "竞品SEO排名与占位检测", "电商平台关键词竞争度"],
    "content":["DD阵容/RTTS生涯攻略产出", "赛事联动内容热度"],
    "esports":["官方电竞赛事日程", "战队/选手转会动态", "赛事奖金与流量节点"],
    "exploit":["刷币漏洞与作弊外挂预警", "封号潮与交易风控红线", "账号冻结/Nerf 惩罚通报"],
  },
    "data": {"note": "本数据为线上公开资讯综合汇总，聚焦 Diamond Dynasty 卡牌经济与赛季内容。", "data": {"version": [{"items": ["8th Inning XP Path 开放，新增 Negro Leagues 系列 Mule Suttles 与 Finest Arrieta 等 99 卡", "09-30"], "n": "2026-09-25 official update"}, {"items": ["周末经典赛 Weekend Classic 7 上线，奖励含 Finest Babe Ruth / HoF Campanella 等 99 卡", "09-30"]}, {"items": ["September Spotlight – Drop 3 上线，新增 Brandon Lowe / Rhett Lowder / Pavin Smith 等 Topps Now 卡", "09-25"]}, {"items": ["Chase Pack 28 上架，核心卡 Finest Larry Walker (99 OVR, COL)", "09-25"]}], "market": [{"items": ["September Spotlight Drop 2 双倍经验周进行中，鼓励 Stubs 消耗与卡包开包上量", "09-25"]}, {"items": ["社区全垒打挑战超额达标（5630万本垒打），免费 Tier1-3 奖励包开放领取至 10/9", "09-25"]}, {"items": ["市场常见 Stubs 第三方交易与赛季球员池更替，需关注卡价波动风险", "09-25"]}], "kol_social": [{"items": ["官方 8th Inning 更新公告获社区高热度，主播集中开包 Finest/Chase 卡", "09-25"]}, {"items": ["U4GM 等平台发布 September Spotlight Drop 2 攻略与 Stubs 购买建议", "09-24"]}, {"items": ["社区对双倍经验周 + 新卡池讨论活跃，YouTube 攻略生产上量", "09-22"]}], "seo": [{"items": ["「MLB The Show 26 Stubs」「MLB 26 cards」等英文搜索词随新卡池上架走热", "09-25"]}, {"items": ["竞品站点（U4GM/XboxDynasty 等）围绕卡包与程序制作 SEO 内容", "09-24"]}, {"items": ["官方 theshow.com 新闻页为新卡池主要流量入口", "09-25"]}], "content": [{"items": ["8th Inning XP Path 解锁流程与 BOSS 选择攻略", "09-25"]}, {"items": ["Weekend Classic 7 高分段排位冲榜与奖池攻略", "09-25"]}, {"items": ["Cornerstone Andrew McCutchen 程序 Moments/Missions 指南", "09-25"]}], "esports": [{"items": ["Weekend Classic 7 在线排位赛（Ranked 1v1）开跑，按联赛分段匹配", "09-25"]}, {"items": ["Weekend Classic 排行榜冠军奖励 Finest Babe Ruth 争夺中", "09-25"]}], "exploit": [{"items": ["Switch 版 Ver1.018 修复 RTTS 袖子无法卸下等 Bug", "09-15"]}, {"items": ["Ver1.017 修复追求完美主球场黑屏、XP 轮盘银奖显示异常等已知问题", "09-05"]}, {"items": ["官方持续玩家外貌/球员模型更新，需警惕外挂与代练风控", "09-25"]}]}}},
  "college-football-27":{note:"首登PC/手机窗口，关注CF27早期市场与NIL机制带来的玩家流入。",grp:"球类",items:{
    "version":["CF27版本更新与补丁", "发售窗口与抢先体验节点"],
    "market":["Coins行情", "新人玩家流入带来的金币需求"],
    "kol_social":["主流主播开包/阵容趋势", "YouTube创作者攻略产量", "Reddit/论坛社区舆情正负", "官方社媒账号动态"],
    "seo":["游戏+金币/代练关键词搜索趋势", "竞品SEO排名与占位检测", "电商平台关键词竞争度"],
    "content":["Dynasty蓝本/阵容攻略产出", "NIL机制讨论热度"],
    "esports":["官方电竞赛事日程", "战队/选手转会动态", "赛事奖金与流量节点"],
    "exploit":["刷币漏洞与作弊外挂预警", "封号潮与交易风控红线", "账号冻结/Nerf 惩罚通报"],
  }},
  "college-football-26":{"note":"CF26为上一代年货，监控需求以承接CF27导流为核心。","grp":"球类","items":{"version":["CF26补丁与服务器状态","2026-10-22 静态对照：此条只作旧版知识与售后定位；是否仍有在线模式、货源与可售服务须核当前官方状态和原业务配置。"],"market":["Coins行情与价格","2026-10-22 静态对照：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["主流主播开包/阵容趋势","YouTube创作者攻略产量","Reddit/论坛社区舆情正负","官方社媒账号动态"],"seo":["游戏+金币/代练关键词搜索趋势","竞品SEO排名与占位检测","电商平台关键词竞争度"],"content":["CF26阵容/模式攻略","2026-10-22 静态对照：静态入门：先确认玩家使用26→区分 CUT、Dynasty 与 Road to Glory→按对应模式查奖励与阵容→处理旧版问题；历史版本资料不能作为27商品或现价依据。"],"esports":["官方电竞赛事日程","战队/选手转会动态","赛事奖金与流量节点"],"exploit":["刷币漏洞与作弊外挂预警","封号潮与交易风控红线","账号冻结/Nerf 惩罚通报"]}},
  "madden-nfl":{"note":"MUT卡牌经济为核心，紧盯MUT金币行情、MUT内容更新与赛季球员卡释放。","grp":"球类","items":{"version":["Madden NFL 27版本更新","MUT内容与卡牌释放"],"market":["MUT金币行情","球员卡价值波动"],"kol_social":["主流主播开包/阵容趋势","YouTube创作者攻略产量","Reddit/论坛社区舆情正负","官方社媒账号动态"],"seo":["游戏+金币/代练关键词搜索趋势","竞品SEO排名与占位检测","电商平台关键词竞争度"],"content":["MUT阵容/战术攻略","2026-10-22 静态对照：静态入门：选择MUT或生涯模式→练习进攻防守战术→比赛与目标奖励→补强球员卡、阵型或球队名单→继续赛季；MUT市场与Franchise交易不是同一系统。"],"esports":["官方电竞赛事日程","战队/选手转会动态","赛事奖金与流量节点"],"exploit":["刷币漏洞与作弊外挂预警","封号潮与交易风控红线","账号冻结/Nerf 惩罚通报"]}},
  "aion2":{note:"全球免费版上线关键期，紧盯抢先体验/上线节点、Kinah首月红利与会员经济。",grp:"RPG",items:{
    "version":["抢先体验09-30 开跑动态", "正式上线 10-05 节点", "后续版本/赛季规划公告"],
    "market":["Kinah行情与汇率", "会员订阅($15/月)经济影响", "竞品/代充定价"],
    "kol_social":["主播开荒/流派趋势", "YouTube创作者Build产量", "社区舆情与口碑走向"],
    "seo":["游戏+通货/代练关键词搜索趋势", "竞品SEO排名与占位", "攻略站流量关键词竞争"],
    "content":["8大职业攻略与阵营玩法产出", "深渊空战/PvP内容热度"],
    "esports":["世界首杀/竞速赛事动态", "版本竞速排名与战队", "赛事流量节点"],
    "exploit":["刷金漏洞与复制Bug预警", "作弊外挂与封号潮", "RMT/交易风控红线通报"],
  }},
  "diablo4":{note:"赛季制为核心，紧盯每赛季开荒窗口、Gold行情与代练需求峰值。",grp:"RPG",items:{
    "version":["当前赛季S15及后续赛季开幕", "赛季补丁/热修", "资料片内容更新"],
    "market":["游戏内Gold行情", "赛季初代练(boosting)需求峰值", "装备/符文物价"],
    "kol_social":["主播开荒/流派趋势", "YouTube创作者Build产量", "社区舆情与口碑走向"],
    "seo":["游戏+通货/代练关键词搜索趋势", "竞品SEO排名与占位", "攻略站流量关键词竞争"],
    "content":["赛季流派构建/刷金攻略", "开荒路线UGC热度"],
    "esports":["世界首杀/竞速赛事动态", "版本竞速排名与战队", "赛事流量节点"],
    "exploit":["刷金漏洞与复制Bug预警", "作弊外挂与封号潮", "RMT/交易风控红线通报"],
  },
    "data": {"note": "本数据为线上公开资讯综合汇总，聚焦 S15 赛季经济与内容。", "data": {"version": [{"items": ["S15「地狱遗赠」赛季 09-16 上线，同时开启全平台免费畅玩窗口（国服本体限时免费领取）", "09-30"]}, {"items": ["S15 开服遭遇服务器延迟与登录问题，官方发布 Hotfix 1(3.2.1) 并补偿，SSF单机模式暂未开放", "09-16"]}, {"items": ["神树赠礼活动开启，提供赛季内奖励", "09-25"]}, {"items": ["S15 首发延期后已正式开放，补丁与热修持续跟进", "09-19"]}], "market": [{"items": ["国服《暗黑4》本体限时免费领取（原价128元，永久入库），新玩家涌入带动开荒代练需求", "09-16"]}, {"items": ["S15 新赛季开荒期，Gold/材料物价与代练（boosting）需求进入峰值窗口", "09-16"]}, {"items": ["限时折扣活动进入最后1天，关注购买与充值窗口", "09-24"]}], "kol_social": [{"items": ["暴雪官宣《暗黑》系列玩家破 1.3 亿，S15 上线话题领跑", "09-13"]}, {"items": ["马斯克自曝打进《暗黑4》硬核模式前 50 名，带动社区讨论", "09-20"]}, {"items": ["S15 全职业强度锐评、术士炽焰尖啸最强构建等 UGC 热传", "09-15"]}, {"items": ["《暗黑4》x《毁灭战士》联动内容返场", "09-22"]}], "seo": [{"items": ["「暗黑破坏神4 S15」「暗黑4 免费领取」等关键词 9 月中旬搜索激增", "09-18"]}, {"items": ["17173/游民星空等中文站 S15 开荒与避坑攻略集中发布，抢占搜素入口", "09-17"]}, {"items": ["英文站「Diablo 4 Season 15」「best build」检索走高", "09-16"]}], "content": [{"items": ["S15 开荒玩法分析、七大避坑点汇总（17173）", "09-19"]}, {"items": ["S15 术士（炽焰尖啸）最强构建与实战解析", "09-23"]}, {"items": ["S15 回归暗黑1/2/3 代内容，莉亚/凯恩回归联动玩法受关注", "09-16"]}, {"items": ["《暗黑5》公布（2029 春）后 4 代停止资料片但赛季不停更", "09-29"]}], "esports": [{"items": ["S15 赛季开荒竞速与世界首杀竞争成为社区关注焦点", "09-19"]}, {"items": ["《暗黑5》公布（2029 春），4 代竞技/竞速生态维持赛季制", "09-13"]}], "exploit": [{"items": ["S15 开服 3 小时遭遇登录高峰致延迟，官方登出补偿并调查 SSF 禁用原因", "09-19"]}, {"items": ["S15 SSF 单人自给模式暂不可用，官方持续调查中", "09-16"]}, {"items": ["暴雪整治《魔兽世界：无限》脚本，反外挂力度升级（暗黑同类风险提示）", "09-28"]}]}}},
  "poe2":{note:"临时联赛制紧盯每次联赛开幕经济重置，Divine/Exalted通货为本服现金属性。",grp:"RPG",items:{
    "version":["当前联赛及后续赛季开幕", "1.0 正式版 (2026-12-11) 倒计时", "联赛补丁/热修"],
    "market":["Divine/Exalted通货行情", "联赛初经济红利窗口", "装备/暗金物价"],
    "kol_social":["主播开荒/流派趋势", "YouTube创作者Build产量", "社区舆情与口碑走向"],
    "seo":["游戏+通货/代练关键词搜索趋势", "竞品SEO排名与占位", "攻略站流量关键词竞争"],
    "content":["联赛Build构建/刷图路线攻略", "开荒陪玩需求热度"],
    "esports":["世界首杀/竞速赛事动态", "版本竞速排名与战队", "赛事流量节点"],
    "exploit":["刷金漏洞与复制Bug预警", "作弊外挂与封号潮", "RMT/交易风控红线通报"],
  },
    "data": {"note": "本数据为线上公开资讯综合汇总，聚焦 1.0 正式版与联赛赛季。", "data": {"version": [{"items": ["《流放之路2》1.0 正式版定于 12 月 11 日全平台免费发布，新增 Duelist（剑士）职业与剩余剧情章节", "09-30"]}, {"items": ["1.0 版本代号回归，官网开启免费发布注册（至 12/10），注册人数解锁奖励", "09-22"]}, {"items": ["Forbidden Rites 0.5.5 事件联赛与补丁更新，新增 Fragment Tab 商店道具", "09-03"]}, {"items": ["当前 0.5.x 临时联赛（Runes of Aldur 赛季制）进行中，经济重置与新品频繁", "09-03"]}], "market": [{"items": ["Divine/Exalted 通货在本服具现金属性，联赛初经济红利窗口随新赛季开启", "09-30"]}, {"items": ["1.0 正式版 12/11 免费发布，新玩家涌入将为通货与代练需求带来增量预期", "09-26"]}, {"items": ["新 Fragment Tab 上架商店，碎片储存功能开售", "09-03"]}], "kol_social": [{"items": ["gamescom 2026 上 1.0 发布日期与 Duelist 预告片公开，社区与主播高度关注", "08-26"]}, {"items": ["GGG Live 直播与 ExileCon 预选赛带来新主播流量", "08-28"]}, {"items": ["官方陆续发布 Return of the Ancients 内容 Q&A、Twitch Drops 激活观看热度", "05-29"]}], "seo": [{"items": ["「Path of Exile 2」搜索量随 1.0 发布日期公布走高，官网注册页为主要流量点", "09-30"]}, {"items": ["「poe2 build」「poe2 currency」等攻略与通货关键词竞争持续", "09-22"]}, {"items": ["1.0 Duelist 新职业预览带动英文内容站 SEO 上新", "08-26"]}], "content": [{"items": ["Duelist 剑士职业前瞻与 Sword/Shield 战斗机制解析", "08-26"]}, {"items": ["Return of the Ancients 版本 Build 指南与装备流派发布", "05-29"]}, {"items": ["Forbidden Rites 事件联赛玩法与任务攻略", "09-03"]}], "esports": [{"items": ["ExileCon 预选赛（Qualifier #2/#3）推进，围绕 1.0 大版本竞速", "08-28"]}, {"items": ["GGG Live 官方直播展示新内容，为 1.0 蓄势", "08-28"]}], "exploit": [{"items": ["新版本持续进行刷金/复制漏洞与作弊外挂封禁治理（公告披露）", "09-30"]}, {"items": ["0.5.x 赛季常见 RMT/交易风控红线通报，需关注通胀风险", "09-22"]}]}}},
  "dark-and-darker":{"note":"PvPvE撤离玩法，决胜地牢硬核受众，紧盯赛季重置与Artifact装备行情。","grp":"RPG","items":{"version":["赛季重置节点","版本平衡补丁"],"market":["金币/Artifact装备行情","代练(冒险等级)需求"],"kol_social":["主播开荒/流派趋势","YouTube创作者Build产量","社区舆情与口碑走向"],"seo":["游戏+通货/代练关键词搜索趋势","竞品SEO排名与占位","攻略站流量关键词竞争"],"content":["地牢BD/撤离路线攻略","2026-10-22 静态对照：静态入门：配装并确定队伍分工→进入地牢搜集战利品→处理怪物与其他玩家→寻找撤离路线→带回仓库再配置；失败损失与模式准入条件需要事先说明。"],"esports":["世界首杀/竞速赛事动态","版本竞速排名与战队","赛事流量节点"],"exploit":["刷金漏洞与复制Bug预警","作弊外挂与封号潮","RMT/交易风控红线通报"]}},
  "poe1":{"note":"经典13周联赛制，紧盯每季经济重置与通货行情。","grp":"RPG","items":{"version":["挑战联赛开幕","赛季补丁"],"market":["通货(Exalted/Divine)行情","赛季初经济红利"],"kol_social":["主播开荒/流派趋势","YouTube创作者Build产量","社区舆情与口碑走向"],"seo":["游戏+通货/代练关键词搜索趋势","竞品SEO排名与占位","攻略站流量关键词竞争"],"content":["联赛Build/刷图攻略","2026-10-22 静态对照：静态入门：选职业与联盟→推进剧情→组合技能链接与天赋→进入地图终局→用掉落和通货完善装备；交易前核联盟、专家与自力状态，不在两代游戏间套用配方。"],"esports":["世界首杀/竞速赛事动态","版本竞速排名与战队","赛事流量节点"],"exploit":["刷金漏洞与复制Bug预警","作弊外挂与封号潮","RMT/交易风控红线通报"]}},
  "skull-and-bones":{"note":"海战赛季制，紧盯银币行情与赛季船只/装备更新。","grp":"RPG","items":{"version":["赛季更新","造船/装备内容"],"market":["银币(Pieces of Eight)行情","赛季精通代练需求"],"kol_social":["主播开荒/流派趋势","YouTube创作者Build产量","社区舆情与口碑走向"],"seo":["游戏+通货/代练关键词搜索趋势","竞品SEO排名与占位","攻略站流量关键词竞争"],"content":["造船流/海战攻略","2026-10-22 静态对照：静态入门：选择船只和武器→接合同、航行与采集→海战或组队事件→获得资源升级船体与装配→挑战更高目标；先确认船型再谈火力、承伤和协作。"],"esports":["世界首杀/竞速赛事动态","版本竞速排名与战队","赛事流量节点"],"exploit":["刷金漏洞与复制Bug预警","作弊外挂与封号潮","RMT/交易风控红线通报"]}},
  "arc-raiders":{"note":"撤离射击新作，正式版不删档，紧盯装备物流与Raider Tokens充值窗口。","grp":"综合","items":{"version":["正式版发布节点","重大内容更新(撤离图/机械威胁)"],"market":["装备带出/账号行情","Raider Tokens充值"],"kol_social":["主流主播直播/内容趋势","创作者UGC产量","社区正负向舆情"],"seo":["游戏+账号/代练/充值关键词趋势","竞品SEO与占位检测","流量关键词竞争度"],"content":["撤离路线/装备搭配攻略","2026-10-22 静态对照：静态入门：准备武器与补给→前往地表搜集→处理ARC与其他Raider的威胁→选择交战或撤离→带回资源用于工作台和后续配置；撤离路线也是核心玩法。"],"esports":["电竞赛事日程与战队动态","赛事流量峰值"],"exploit":["盗号/作弊/外挂预警","封号潮与风控红线","账号冻结Nerf通报"]},"data":{"note":"本数据为线上公开资讯综合汇总，聚焦 Frozen Trail 大版本与装备运输。","data":{"version":[{"items":["Frozen Trail 大版本定于 10 月 8 日上线，为发售后最大更新（新地图/新ARC威胁/高级挑战）","09-30"]},{"items":["Store Update 1.48.0 已推送；此前商店更新持续稳定迭代（1.47/1.46/1.44）","09-29"]},{"items":["官方 09-23 发布 Frozen Trail First Look，预告 10/8 内容亮点","09-24"]}],"market":[{"items":["Reward Passes 新成长机制公布，将改变玩家充值/进度获取模式","09-28"]},{"items":["PvE Toggle 测试中，PvPvE 生态与装备带出（extraction）玩法将成为装备/账号行情核心","09-30"]},{"items":["Raider Tokens 与商店充值窗口持续开放，关注新版本拉动需求","09-29"]}],"kol_social":[{"items":["Frozen Trail 预告与 First Look 视频、trailer 带动主播与创作者内容","09-24"]},{"items":["Embark Studios 官方新闻与 Dev Blog 为社区信息主源","09-23"]},{"items":["发售后持续修复匹配/反作弊/稳定性，口碑稳步建立","09-30"]}],"seo":[{"items":["「ARC Raiders」「ARC Raiders update」搜索量随 Frozen Trail 预告走高","09-24"]},{"items":["Steam/Epic/PS5/Xbox/GFN 多平台商店页为主要转化入口","09-30"]}],"content":[{"items":["Frozen Trail 新地图 Shani（冻土定居点，立体探索与上下双线威胁）内容预告","09-23"]},{"items":["新 ARC Operation 高级挑战（面向资深玩家，强调决策/配合/风险）解析","09-23"]},{"items":["Outpost 基地扩展、技能树与 Raider Decks 调整深入解析（更深成长系统）","09-23"]},{"items":["学术/爱好者 2.6/4.0 电竞暂无官方赛事，多以 gamescom 等线下展示为主","09-30"]}],"esports":[{"items":["官方以线下展示与创作者活动为主，暂无独立电竞联赛排期","09-30"]},{"items":["Trials 赛季机制提供赛季内排名与竞技内容","09-30"]}],"exploit":[{"items":["官方更新反作弊（Anti-Cheat Update），增强公平性治理","09-30"]},{"items":["近期对破解/作弊自适应修复与公平治理动作持续","09-30"]}]}}},
  "runescape":{note:"双线运营，紧盯RS3/OSRS双线更新、Leagues联赛与GP行情。",grp:"综合",items:{
    "version":["RS3/OSRS版本更新", "Leagues联赛日程"],
    "market":["GP金币行情", "账号/会员(Bond)行情"],
    "kol_social":["主流主播直播/内容趋势", "创作者UGC产量", "社区正负向舆情"],
    "seo":["游戏+账号/代练/充值关键词趋势", "竞品SEO与占位检测", "流量关键词竞争度"],
    "content":["技能/任务/团本攻略", "Leagues玩法热度"],
    "esports":["电竞赛事日程与战队动态", "赛事流量峰值"],
    "exploit":["盗号/作弊/外挂预警", "封号潮与风控红线", "账号冻结Nerf通报"],
  },
    "data": {"note": "本数据为线上公开资讯综合汇总，聚焦 RS3/OSRS 双线与联赛。", "data": {"version": [{"items": ["OSRS Leagues VI「恶魔契约」4/15 已上线运行至 6/10，全新技能树/回响Boss/40点契约预算", "04-15"]}, {"items": ["RS3 2026 路线图落地，重头为移除 Treasure Hunter（MTX抽奖）与核心系统重做，迎接25周年", "01-26"]}, {"items": ["OSRS 后续内容预告：The Fractured Archive 团本（late 2026）、Blood Moon Rises 大师任务", "04-15"]}], "market": [{"items": ["OSRS Leagues VI 上线当日同时在线破 15 万，创近年峰值带动会员续订与GP需求", "04-16"]}, {"items": ["Leagues 采用独立经济与全新角色，赛季奖品（纹章/皮肤）可转回主服", "04-15"]}, {"items": ["RS3 移除 Treasure Hunter 后逐步退出付费购金生态，主服 GP 行情受关注", "01-26"]}], "kol_social": [{"items": ["Leagues VI 上线当日同时在线超 15 万，Twitch 热度一度进前 10", "04-16"]}, {"items": ["社区对全新 Pacts 技能树与 Varlamore 开局高度讨论，UGC 攻略密集", "04-16"]}, {"items": ["Jagex 开发者称 Demonic Pacts 为最强机制大改，社区整体偏正面", "04-16"]}], "seo": [{"items": ["「OSRS Leagues VI」「Demonic Pacts」等英文词搜索峰值极高", "04-16"]}, {"items": ["osrs.wiki/攻略站 Leagues VI 任务表/工具/计算器流量爆增", "05-01"]}], "content": [{"items": ["Leagues VI Demonic Pacts 完整指南（Pacts/区域/Echo Bosses/奖杯）", "05-01"]}, {"items": ["Pact 技能树 130+ 节点与 40 点预算配装攻略", "05-01"]}, {"items": ["Varlamore 新开场区域与回响 Boss 攻略", "04-15"]}], "esports": [{"items": ["官方以 Leagues 赛季排名与社区竞速为主，无独立电竞联赛", "04-16"]}, {"items": ["Leagues 赛季内任务/竞技驱动高投入玩法", "04-15"]}], "exploit": [{"items": ["Leagues VI 发布后两轮补丁重平衡（4/23 加成+10%精准、4/29 修复毒飞镖/弹药）", "04-29"]}, {"items": ["官方对作弊/脚本/MTA 持续治理，Leagues 专属服务器独立运营控制风险", "04-16"]}]}}},
   "wow-forever":{note:"新永久版Azeroth上线关键期，紧盯首发热度、四种规则集生态、金币/账号行情与天裔精灵/传承系统内容。",grp:"综合",items:{
    "version":["全球上线与首发预热", "规则集生态/服务器线路", "Beta反馈与发售节点"],
    "market":["金币行情", "账号/代充订阅行情", "首发人口带动的服务需求"],
    "kol_social":["主流主播直播/内容趋势", "创作者UGC产量", "社区正负向舆情"],
    "seo":["wow forever相关搜索趋势", "竞品SEO与占位检测", "流量关键词竞争度"],
    "content":["天裔精灵/传承系统攻略", "上手教程与职业推荐"],
    "esports":["电竞/竞速/首杀活动", "赛事流量峰值"],
    "exploit":["作弊/脚本/外挂预警", "封号潮与风控红线", "账号冻结通报"],
  },
    "data": {"note": "本数据为线上公开资讯综合汇总，聚焦《魔兽世界：永恒》首发与上线节点（2026-11-04）。", "data": {"version": [{"items": ["《魔兽世界：永恒》全球正式上线 2026-11-04 15:00 PST（北京时间 11/5 07:00），含于现有订阅/游戏时间", "09-30"]}, {"items": ["公测 Beta 9/17 开跑（至 10/21），购买指定组合包可得测试资格，反馈用于上线准备", "09-18"]}, {"items": ["四种开放规则集：Normal/PvP/Roleplaying/Hardcore，硬核规则上线后陆续加入", "09-20"]}], "market": [{"items": ["首发为新服生态，金币/道具经济从零起步，前期代练/保底/账号需求高、供应稀缺", "09-30"]}, {"items": ["天裔精灵新种族带动全新起始体验与升级服务需求", "09-25"]}, {"items": ["传承(Legacy)系统为全账号进度，软性提升玩家留存与长期消费", "09-24"]}], "kol_social": [{"items": ["BlizzCon 2026 现场公布天裔精灵种族与传承系统，社区讨论与期待度高", "09-25"]}, {"items": ["官方首期《永恒》Podcast 上线，含规则集/种族/职业组合解读", "09-26"]}, {"items": ["Alpha/Beta 阶段主播试玩带动早期热度与内容产出", "09-22"]}], "seo": [{"items": ["「wow forever」「world of warcraft forever」英语搜索热度自 Beta 起快速增长", "09-22"]}, {"items": ["上线前为关键词布局窗口期：forever gold/account/boost 等长尾词待占位", "09-30"]}], "content": [{"items": ["天裔精灵(Skyborne)种族详解与微风光之岛 1-12 级起始体验攻略", "09-25"]}, {"items": ["传承(Legacy)系统全账号进度机制说明", "09-24"]}, {"items": ["四种规则集选择指南与各服生态对比", "09-20"]}], "esports": [{"items": ["官方以玩法规则与社区活动为主，暂无独立电竞联赛排期", "09-30"]}, {"items": ["上线首发期以竞速/首杀类社区活动为主", "09-25"]}], "exploit": [{"items": ["上线首发期需警惕首日脚本/外挂与代练机器人，官方四规则隔离降低串扰风险", "09-30"]}, {"items": ["Hardcore 规则为死亡即删，外挂/代练风险管控严格，需强调合规服务", "09-25"]}]}}},
 "black-ops-7":{"note":"COD赛季制，紧盯排位/迷彩代练需求与CP点充值窗口。","grp":"综合","items":{"version":["赛季更新与战区内容","2026-10-22 静态对照：以下是战术职责而非RPG职业；僵尸、战役、多人、Warzone的规则和解锁分别核对。"],"market":["CP点充值行情","代练(排位/迷彩)需求"],"kol_social":["主流主播直播/内容趋势","创作者UGC产量","社区正负向舆情"],"seo":["游戏+账号/代练/充值关键词趋势","竞品SEO与占位检测","流量关键词竞争度"],"content":["枪械/僵尸彩蛋攻略","2026-10-22 静态对照：静态入门：选模式与配装→参与对局或合作目标→获取武器与模式进度→调整装备、策略和团队职责→继续挑战；战役、多人和僵尸任务不能共用完成条件。"],"esports":["电竞赛事日程与战队动态","赛事流量峰值"],"exploit":["盗号/作弊/外挂预警","封号潮与风控红线","账号冻结Nerf通报"]}},
"nba-2k":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"球类","items":{"version":["2026-10-22 基线：NBA 2K27；2K26与Mobile独立","2026-10-22 基线：2K26、2K27、Mobile不混写；卡版、主机代际与平台必须明确。"],"market":["2026-10-22 基线：MT / VC；不同模式用途与平台限制分别核实","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 MyTEAM阵容与MyCAREER构筑 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：NBA 2K MyTEAM guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：篮球模拟把 MyTEAM 卡牌收集、MyCAREER 自建球员与 MyNBA 球队经营分开；MT、VC与球员卡并非同一种资产。","2026-10-22 基线：静态入门：选择模式→进行攻防比赛与目标任务→积累对应奖励→调整MyTEAM卡牌阵容或MyCAREER球员构筑→继续比赛；两个模式的成长和货币分别核对。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：MyTEAM阵容与MyCAREER构筑 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"wow-classic-20":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：20周年初始经典阶段历史资料；TBC周年服另条目","2026-10-22 基线：本条初始经典内容按历史资料理解；普通周年服推进TBC与硬核服的规则分别核对，不套用SoD符文。"],"market":["2026-10-22 基线：对应世界Gold；经典、TBC与其他版本不混池","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 经典职业、专业、地下城与服务器规则 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：WoW Classic 20周年 Gold guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：20周年怀旧条目保留最初经典阶段的知识对照；普通周年服后续推进与硬核规则不能混写，当前TBC周年内容已另设条目。","2026-10-22 基线：静态入门：先识别周年服所处阶段或硬核规则→选职业与阵营→任务、专业和副本成长→获取装备并参与团队→按阶段调整目标；不要把初始阶段当永远不变的现状。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：经典职业、专业、地下城与服务器规则 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"wow-tbc-classic-anniversary":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：Burning Crusade Classic Anniversary；其他TBC服独立","2026-10-22 基线：TBC周年版与旧TBC发布、SoD、Modern和Forever分开；血精灵/德莱尼及飞行内容以对应版准入核对。"],"market":["2026-10-22 基线：周年版对应世界Gold；绑定装备与可交易资源分开","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 Outland、团队副本与Arena 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：TBC Classic Anniversary Gold guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：燃烧远征周年版延伸外域、血精灵与德莱尼等内容；它与经典阶段、其他怀旧服和Forever分别维护，不能共用阶段或角色进度。","2026-10-22 基线：静态入门：确认周年版与服务器→角色与专业成长→外域任务和地下城→获取装备与团队协作→参加团本或竞技场；当前开放阶段和资格以周年版官方公告为准。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：Outland、团队副本与Arena 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"arena-breakout-infinite":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"RPG","items":{"version":["2026-10-22 基线：PC Infinite；移动版Arena Breakout独立","2026-10-22 基线：以下是战术分工而非官方固定职业；原稿Steam app460930错误，正确Infinite为app2073620。"],"market":["2026-10-22 基线：Koen与付费资源分开；市场、绑定与交易规则另核","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 枪械弹药搭配、地图撤离与仓库周转 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Arena Breakout: Infinite Koen guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：拟真撤离射击围绕搜集、战斗和带出装备展开；角色分工来自装备与队伍协作，不能把其他同名游戏或移动版机制直接套入。","2026-10-22 基线：静态入门：准备枪械、弹药和医疗→进入地图搜集→判断与其他玩家交战风险→成功撤离带回物资→出售或留作下局配置；资产价值与失败损失共同影响选择。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：枪械弹药搭配、地图撤离与仓库周转 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"odin-valhalla-rising":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"RPG","items":{"version":["2026-10-22 基线：Global与各地区独立；本轮基础四职业范围","2026-10-22 基线：基线只覆盖商店介绍的Warrior、Sorceress、Rogue、Priest；未逐项核地区新增职业，不冒称全地区最终名单。"],"market":["2026-10-22 基线：游戏资源、Diamonds与其他付费资源须按地区核实","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 基础职业、进阶方向与公会副本 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：ODIN: Valhalla Rising Warrior guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：北欧神话开放世界MMORPG结合任务、装备和公会协作；官方商店介绍四个基础职业，后续进阶与地区开放状态需要另核。","2026-10-22 基线：静态入门：选地区与基础职业→推进任务获得装备→按职业方向选择成长目标→参加副本、公会或PvP→继续养成；进阶职业与基础职业不能并列当作同一层级。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：基础职业、进阶方向与公会副本 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"diablo-2-resurrected":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：D2R本体/LoD/Reign of the Warlock；天梯与非天梯分开","2026-10-22 基线：D2 Warlock与D4 Warlock不同；本体、LoD和新DLC权限分开，天梯/非天梯与专家/普通分区。"],"market":["2026-10-22 基线：Gold、Runes与装备价值分开；非单一金币定价","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 符文之语、职业构筑与天梯 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Diablo II: Resurrected Rune guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：经典刷装ARPG保留角色与符文装备成长；Reign of the Warlock已新增第八职业Warlock，旧七职业名单不再覆盖全部版本。","2026-10-22 基线：静态入门：选职业、扩展与规则集→推进剧情和难度→刷取符文与装备→组合技能与符文之语→挑战终局或天梯；扩展权限和天梯限制会改变可用内容。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：符文之语、职业构筑与天梯 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"dune-awakening":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：当前Dune Awakening；学派可混合，不是锁定职业","2026-10-22 基线：Planetologist不在初始创建选项中，需要后续学习；五大学派可混合，不能承诺固定职业套餐。"],"market":["2026-10-22 基线：Solari、Spice与生存资源分开；不推定所有资源可交易","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 水资源、学派、制作与沙漠探索 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Dune: Awakening Solari guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：沙丘开放世界生存结合探索、建造、制作和RPG技能；五大学派提供不同能力，可以混合学习，不能当作永久互斥职业。","2026-10-22 基线：静态入门：在Arrakis管理水与补给→探索采集和制作→建造交通与装备→学习学派能力并完成目标→前往更危险区域；单人与多人环境的风险和规则需分别核对。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：水资源、学派、制作与沙漠探索 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"elden-ring":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：本体/DLC/Tarnished Edition与Nightreign分区","2026-10-22 基线：本体原十出身和Tarnished新增Heavy Knight/Idus Knight按版本区分；Nightreign不放进本体职业表。"],"market":["2026-10-22 基线：Runes为成长资源；装备交易限制与联机条件另核","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 出身、武器强化与Boss学习 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Elden Ring Rune guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：开放世界动作RPG以探索、战斗和构筑成长为核心；本体出身只是起点，Nightreign的Nightfarer角色属于另一套规则。","2026-10-22 基线：静态入门：选本体出身→探索赐福与区域→用符文成长和调整武器法术→挑战Boss→继续探索；出身不锁死后续构筑，DLC和Nightreign内容不能当同一进度。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：出身、武器强化与Boss学习 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"helldivers-2":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：当前HD2；Warbond与平台权限按官方分别核对","2026-10-22 基线：以下为团队配置分工，不是官方职业；Warbond内容与购买资格按当前平台商店核对。"],"market":["2026-10-22 基线：Super Credits、Medals、Samples与Requisition分别说明","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 Stratagem、任务目标与Warbond 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Helldivers 2 Stratagem guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：合作射击通过任务目标、团队火力和战备配置完成银河战争行动；没有固定职业，分工由武器、护甲和Stratagem组合形成。","2026-10-22 基线：静态入门：选择任务与战备→空降执行目标→应对敌人与友军火力→完成撤离→用奖励解锁和调整装备；任务成功、样本带出与个人解锁不是完全同一件事。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：Stratagem、任务目标与Warbond 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"legend-of-ymir":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：Global YMIR；地区、职业与区块链功能分别核对","2026-10-22 基线：官方页面出现Berserker、Volva、Skald、Archer、Warlord、Rune Fighter；具体地区上线与技能另核。"],"market":["2026-10-22 基线：游戏货币、付费资源与链上资产不可混称；地区准入另核","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 职业成长、公会、Server Battle与YMIR Cup 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Legend of YMIR Berserker guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：北欧神话MMORPG以角色技能、装备、公会和跨服战为主要方向；原稿通用Ymir职业命名并非官方名单，本轮改用官方英文名称。","2026-10-22 基线：静态入门：选地区和职业→任务与装备成长→熟悉技能链和战斗操作→参加副本或公会目标→进入跨服竞争；服务器战与官方YMIR Cup赛事需分别标注。"],"esports":["2026-10-22 基线：官方商店说明YMIR Cup与Server Battle；本轮未核当前届次、赛程、奖金或资格，不填具体数。","2026-10-22 基线：替代观察：职业成长、公会、Server Battle与YMIR Cup 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"mistfall-hunter":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：当前正式商店版；六职业细项按客户端核对","2026-10-22 基线：本轮只核到商店六职业数量，未取得全部官方英文名单；下列为玩法分工而非六职业替代名单。"],"market":["2026-10-22 基线：Fate Coins为外观购买货币；战利品与成长资源另算","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 双武器姿态、天赋与撤离路线 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Mistfall Hunter Gyldhunter guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：第三人称PvPvE撤离ARPG通过战斗、搜集与撤离带回战利品；官方商店说明六职业和双武器姿态，未核名单不补造职业名。","2026-10-22 基线：静态入门：配技能、天赋和装备→进入雾区搜集→与怪物或其他猎人战斗→寻找Returner Woodling撤离→用带回资源调整配置；死亡损失与撤离成功要区分。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：双武器姿态、天赋与撤离路线 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"raven-2":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"综合","items":{"version":["2026-10-22 基线：Global RAVEN2；地区与新增职业分开","2026-10-22 基线：Global官网本次列十职业，含Warlord与Gunslingers；地区权限、技能与平衡另核，不把旧六职业名单当当前完整列表。"],"market":["2026-10-22 基线：Gold、Crystal等名称和用途须以对应地区客户端为准","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 职业、任务、公会与装备养成 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：RAVEN2 Berserker guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：Netmarble黑暗奇幻MMORPG以任务、角色养成和公会战斗展开；官方职业页面与移动商店为本轮资料源，不把同名其他游戏混入。","2026-10-22 基线：静态入门：选地区与职业→推进任务并获取装备→配置角色能力→参与副本、公会与战斗目标→持续养成；跨区服务、付费物与可交易装备的限制须分别核对。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：职业、任务、公会与装备养成 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}},"dreadmyst":{"note":"2026-10-22静态资料基线；不是本周动态采集。新公告/活动沿原周更核实，未核经营数字保持缺失。","grp":"RPG","items":{"version":["2026-10-22 基线：Dreadmyst官网版；Steam当前标注停售","2026-10-22 基线：官网四职业为Paladin、Mage、Ranger、Cleric；商店停售不等于已确认服务器关闭，二者不能混称。"],"market":["2026-10-22 基线：游戏内资源与装备；本轮未核可交易货币体系","2026-10-22 基线：无本轮完整成交/供给样本；价格与GMV留待核，不据挂牌或讨论量推断经营结果。"],"kol_social":["2026-10-22 基线：观察 四职业、混合能力与地牢挑战 的创作者内容；未核名单、观看量与情绪比例。","2026-10-22 基线：作者意见标社区观点，与官方公告及实际成交分开。"],"seo":["2026-10-22 基线：Dreadmyst Paladin guide 是内容选题草稿，不是已验证高流量词。","2026-10-22 基线：搜索量与竞品排名待同一时间、地区、设备口径的真实来源。"],"content":["2026-10-22 基线：独立引擎的在线奇幻RPG采用锁定目标战斗与四职业，包含副本和PvP；Steam页标明已停售，不能继续描述为正常商店销售。","2026-10-22 基线：静态入门：从官方渠道核当前可用客户端→选职业、属性与能力→任务和副本获取装备→调整混合能力构筑→挑战PvE或竞技场；获取渠道与运行状态必须先确认。"],"esports":["2026-10-22 基线：本轮未核实适用的官方电竞赛程，不把普通排位、公会战或社区竞速写成官方电竞。","2026-10-22 基线：替代观察：四职业、混合能力与地牢挑战 的官方活动与玩家参与；不编奖金、观看量或赛事日期。"],"exploit":["2026-10-22 基线：只记录官方修复、异常封禁与条款变更，不提供漏洞操作或规避处罚方法。","2026-10-22 基线：异常只作风险提示，未经官方确认的传播不当事实，不推导自动停止或修改正常业务。"]}}};
function intelModules(g){
  const fcKeys=["ea-sports-fc","fc26","fc27","fc","ea-sports-fc-26","ea-sports-fc-27"];
  // 仅真实 FC 系列走 FC 专属采集情报；College Football/Madden 虽为 EA 体育但不归 FC 分支
  const isFC=(g&&(fcKeys.includes(String(g.key).toLowerCase())||/\bFC\b|\bFIFA\b/i.test(g.name_en||"")));
  if(isFC){
    const b=window.FCBRIEF||{cats:[],updated:"",mode:""};
    const KW={
      version:[{w:"发售"},{w:"BUG",cls:"kw"},{w:"补丁"},{w:"漏洞"},{w:"玩家资产",cls:"kw"},{w:"服务器"}],
      market:[{w:"价格"},{w:"定价"},{w:"卡价"},{w:"行情"},{w:"上架"},{w:"静默期"}],
      seo:[],kol_social:[{w:"Twitch"},{w:"YouTube"},{w:"Reddit"},{w:"涨粉"},{w:"差评",cls:"kw"},{"w":"率","cls":"kw"}],
      content:[],esports:[],exploit:[]
    };
    const upd=String(b.updated||"");
    const fbTm=upd.length>=10?upd.slice(5,10):"";
    return {meta:("原包标注更新 "+(b.updated||"-")),modules:((b.cats)||[]).map(function(c){
      const items=(c.items||[]).map(function(x){return c.code==="kol_social"?kwHighlight(x,KW.kol_social):(c.code==="version"?kwHighlight(x,KW.version):(c.code==="market"?kwHighlight(x,KW.market):x));});
      const raw=c.tm||[];
      const times=items.map(function(_,i){return raw[i]||fbTm;});
            return {code:c.code,name:c.name,ic:c.ic||"📡",tags:c.tag||[],tagT:c.tagT||"gray",items:items,times:times,note:c.note||"",hasData:!!(c.items&&c.items.length&&String(c.items[0]).indexOf("暂无")<0&&String(c.items[0]).indexOf("静默")<0)};
    })};
  }
  // AION2：全球版上线关键期，走专属真实情报源（抢先体验09-30开跑/正式10-05）
  if(g&&String(g.key).toLowerCase()==="aion2"){
    const b=AION2BRIEF||{cats:[],updated:"",mode:""};
    const mods=((b.cats)||[]).map(function(c){
      const items=(c.items||[]).slice();
      return {code:c.code,name:c.name,ic:c.ic||"📡",tags:c.tag||[],tagT:c.tagT||"gray",
              items:items,times:(c.tm||[]),note:c.note||"",hasData:!!(items.length&&String(items[0]).indexOf("暂无")<0)};
    });
    return {meta:("全球版上线关键期 · 最近情报 "+(b.updated||"-")),modules:mods};
  }
  // wow-forever / maplestory / gta6：走 FC 案例标准的专属 7 维简报，每个二级 tab 均有实质内容
  if(g&&GAMEBRIEFS&&GAMEBRIEFS[String(g.key).toLowerCase()]){
    const b=GAMEBRIEFS[String(g.key).toLowerCase()]||{cats:[],updated:"",mode:""};
    const mods=((b.cats)||[]).map(function(c){
      const items=(c.items||[]).slice();
      return {code:c.code,name:c.name,ic:c.ic||"📡",tags:c.tag||[],tagT:c.tagT||"gray",
              items:items,times:(c.tm||[]),note:c.note||"",hasData:!!(items.length&&!/^(暂无可采集|暂无数据|未采集|脚本未实现|无法采集|暂无采集)/.test(String(items[0])))};
    });
    return {meta:("专属 7 维简报 · 最近更新 "+(b.updated||"-")),modules:mods};
  }
  const isSA=(g&&(g.tier==="S"||g.tier==="A"));
  if(!isSA && !SA_INTEL[g.key])return null;
  const grp=(g.group||"综合");
  const GRP_DIM={
    "球类":{version:"补丁更新 · 服务器 · 漏洞 · 版本预告",market:"金币/卡价 · UT/MT 经济 · 竞品定价",kol:"Twitch主播 · YouTube创作者 · Reddit · X",seo:"搜索趋势 · 关键词排名 · 竞品SEO",content:"攻略指南 · 阵容推荐 · 模式解析",esports:"赛事日程 · 战队动态 · 奖金池",exploit:"刷币漏洞 · 作弊外挂 · 封号潮"},
    "RPG":{version:"补丁更新 · 版本资料片 · 赛季/活动",market:"金币价格 · 材料/装备物价 · 竞品定价",kol:"主播打金 · YouTube创作者 · Reddit · X",seo:"搜索趋势 · 关键词排名 · 竞品SEO",content:"攻略指南 · 流派构建 · 刷金路线",esports:"世界首杀 · 版本竞速 · 战队动态",exploit:"刷币漏洞 · 作弊外挂 · 封号潮"},
    "综合":{version:"补丁更新 · 服务器 · 版本预告",market:"账号/代充行情 · 库存价格 · 竞品定价",kol:"Twitch主播 · YouTube创作者 · Reddit · X",seo:"搜索趋势 · 关键词排名 · 竞品SEO",content:"攻略指南 · 上手教程 · 账号价值评估",esports:"电竞赛事 · 战队动态 · 赛事流量",exploit:"盗号 · 作弊外挂 · 封号潮"}
  };
  const dim=GRP_DIM[grp]||GRP_DIM["综合"];
  // S/A 级：读取定制情报框架(SA_INTEL)，每款游戏 7 大维度给出实质监控点；无专属配置的字段回退到分组模板，确保完整展示
  const custom=SA_INTEL[g.key]||null;
  const cfgG=GRP_DIM[custom&&custom.grp?custom.grp:grp]||dim;
  const codes=["version","market","kol_social","seo","content","esports","exploit"];
  const cname={"version":"版本动态","market":"金币/行情","kol_social":"KOL社媒","seo":"SEO情报","content":"内容攻略","esports":"电竞赛事","exploit":"漏洞预警"};
  const cic={"version":"🛠️","market":"💰","kol_social":"📺","seo":"🚀","content":"🧩","esports":"🏆","exploit":"⚠️"};
  const cnote=custom?custom.note:((g.tier||"")+"级 · "+(grp||"综合")+"组 · 框架就绪待接入采集");
  const realPal=(custom&&custom.data&&custom.data.data)?custom.data.data:null;
  const realNote=(custom&&custom.data)?(custom.data.note||""):"";
  const realMeta=(custom&&custom.data)?("S级 · "+grp+"组 · 原包情报快照"):(g.tier+"级 · "+grp+"组 · 监控框架就绪");
  const DEF=codes.map(function(c){
    const rd=(realPal&&realPal[c])?realPal[c]:null;
    const realItems=rd?((rd.items||rd)||[]).map(function(x){return Array.isArray(x)?x[0]:(x&&x.items&&x.items.length?x.items[0]:x)}):[];
    const realTimes=rd?((rd.items||rd)||[]).map(function(x){return Array.isArray(x)?(x[1]||""):(x&&x.items&&x.items.length>1?x.items[1]:"");}):[];
    const hasReal=rd&&realItems.length>0&&!/^(暂无可采集|暂无数据|未采集|脚本未实现|无法采集|暂无采集|没有采集到|BOT_CONFIG未实现)/.test(String(realItems[0]));
    const pts=(hasReal?realItems:((custom&&custom.items&&custom.items[c])||cfgG[c]||[]));
    return {code:c,name:cname[c],ic:cic[c],tag:(cfgG[c]?String(cfgG[c]).split(" · "):[]),items:Array.isArray(pts)?pts.slice():String(pts).split(" · "),times:hasReal?realTimes:[],note:hasReal?(rd.note||realNote||cnote):(pts.length?cnote:cnote),hasData:hasReal};
  });
  return {meta:realMeta,modules:DEF};
}
function renderIntelTabs(g){
  const data=intelModules(g);
  if(!data)return `<div class="gv-lv1-title">📡 导入情报 <span class="gvt">S/A 级</span></div><div class="gv-empty">当前游戏为 B/长尾 级，原包未包含此等级的情报面板。S/A 级包含版本/金币/KOL/SEO/内容/电竞/漏洞 7 维导入内容。</div>`;
  const mods=data.modules||[];
  if(!mods.length)return `<div class="gv-lv1-title">📡 导入情报</div><div class="gv-empty">暂无情报数据</div>`;
  const tabs=mods.map(function(c,i){
    const has=c.hasData?"hasdata":"";
    return `<span class="fc-tabm ${i===0?"on":""} ${has}" data-intel="${c.code}"><i class="fc-tabn">${String(i+1).padStart(2,"0")}</i><i class="ic">${c.ic}</i>${esc(c.name)}</span>`;
  }).join("");
  const panels=mods.map(function(c,i){
    let itemsHtml;
    if(c.framework&&c.framework.dims&&c.framework.dims.length){
      const fw=c.framework;
      const hl=fw.headline||{};
      const dimsHtml=fw.dims.map(function(d){
        const li=(d.points||[]).map(function(p){return "<li>"+p+"</li>";}).join("");
        return `<div class="ec-dim"><div class="ec-dim-h"><span class="ec-dim-ic e${esc(d.eid)}">${d.ic}</span><div><div class="ec-dim-t">${esc(d.grp)}</div><div class="ec-dim-sub">${esc(d.tag)}</div></div></div><div class="ec-judge">${d.judge}</div><ul>${li}</ul>${d.mm?`<div class="ec-mm"><span class="lab">MMOEXP 动作</span>${d.mm}</div>`:""}</div>`;
      }).join("");
      const wr=(fw.warn&&fw.warn.content)?`<div class="ec-warn"><b>${esc(fw.warn.t)}</b><ul style="margin-top:6px;padding-left:0;list-style:none;display:flex;flex-direction:column;gap:5px">${fw.warn.content.map(function(x){return "<li style='padding-left:13px;position:relative;font-size:12.5px;line-height:1.6'><span style='position:absolute;left:0;top:0'>·</span>"+x+"</li>";}).join("")}</ul></div>`:"";
      itemsHtml=`<div class="ec-frame"><div class="ec-headline"><span class="ic">${hl.ic||"💰"}</span><div><div class="ec-headline-t">${esc(hl.t||"经济闭环分析框架")}</div>${hl.s?`<div class="ec-headline-s">${esc(hl.s)}</div>`:""}</div></div><div class="ec-dims">${dimsHtml}</div>${wr}</div>`;
    }else if(c.items&&c.items.length){
      itemsHtml="<ul class='fc-items'>"+c.items.map(function(x,i){const t=(c.times&&c.times[i])?"<span class='fc-time'>"+esc(c.times[i])+"</span>":"";return "<li class='fc-item'>"+t+x+"</li>";}).join("")+"</ul>";
    }else{
      itemsHtml=`<div class="fc-item-empty">暂无数据</div>`;
    }
    const note=c.note?`<div class="fc-note">${esc(c.note)}</div>`:"";
    const mtags=(c.tags||[]).map(function(t){return `<span class="fc-mtag">${esc(t)}</span>`;}).join("");
    return `<div class="fc-panel ${i===0?"on":""}" data-panel="${c.code}">
      <div class="fc-phead"><span class="ic">${c.ic}</span><span class="fc-pname">${esc(c.name)}</span>${mtags}</div>
      ${note}${itemsHtml}</div>`;
  }).join("");
  return `<div class="gv-lv1-title">📡 导入情报 <span class="gvt">${esc(g.name_cn||g.name_en)} · ${esc(data.meta)}</span></div>
    <div class="fc-tabbar">${tabs}</div>
    <div class="fc-panels">${panels}</div>`;
}
function gvIntelSeg(g){
  return renderIntelTabs(g);
}

let gameDrawerRequest = 0;
async function openGameDetail(gId){
  const g=DATA.find(x=>x._id===gId);
  if(!g) return;
  const requestId = ++gameDrawerRequest;
  const drawer = document.getElementById("gv");
  const bg = document.getElementById("gvBg");
  const bindClose = () => { bg.querySelector(".gv-close").onclick = () => bg.classList.remove("open"); };
  bg.classList.add("open");
  let guideFailed = false;
  if(!gameGuideData){
    drawer.innerHTML = '<div class="gv"><button class="gv-close" aria-label="关闭">✕</button><p class="gv-body" role="status">攻略加载中…</p></div>';
    bindClose();
    try { await loadGameGuide(); } catch { guideFailed = true; }
    if(requestId !== gameDrawerRequest || !bg.classList.contains("open")) return;
  }
  drawer.innerHTML = gvRender(DATA.find(x=>x._id===gId) || g);
  if(guideFailed) drawer.querySelector(".gv-body").insertAdjacentHTML("afterbegin", '<p role="status">攻略资料暂不可用，重新打开详情可重试。</p>');
  bindClose();
  bg.querySelector(".gv").addEventListener("click",e=>{
    if(e.target.id&&e.target.id.indexOf("v")>-1)return;
    if(e.target.closest && e.target.closest("#gvBg")&&e.target.classList&&e.target.classList.contains("gv-close"))return;
    const ctab=e.target.closest(".gv-cls-tab");
    if(ctab){
      const host=ctab.closest("[data-pane]");
      if(host){
        host.querySelectorAll(".gv-cls-tab").forEach(x=>x.classList.remove("on"));ctab.classList.add("on");
        host.querySelectorAll(".gv-cat").forEach(p=>p.classList.toggle("on",p.getAttribute("data-cat")===ctab.dataset.cat));
      }
      return;
    }
    const tab=e.target.closest(".gv-tab");
    if(tab){
      if(tab.dataset.lv){
        bg.querySelectorAll(".gv-tab").forEach(x=>x.classList.remove("on"));tab.classList.add("on");
        bg.querySelectorAll("[data-pane]").forEach(p=>p.style.display=p.getAttribute("data-pane")===tab.dataset.lv?"":"none");
      }else if(tab.dataset.cat){
        const pane=tab.closest("[data-pane]");
        pane.querySelectorAll(".gv-tab").forEach(x=>x.classList.remove("on"));tab.classList.add("on");
        pane.querySelectorAll(".gv-cat").forEach(c=>c.classList.toggle("on",c.dataset.cat===tab.dataset.cat));
      }
      return;
    }
    const fm=e.target.closest(".fc-tabm");
    if(fm){
      const panelHost=fm.closest("[data-pane]");
      const code=fm.dataset.intel;
      if(panelHost){
        panelHost.querySelectorAll(".fc-tabm").forEach(x=>x.classList.remove("on"));fm.classList.add("on");
        panelHost.querySelectorAll(".fc-panel").forEach(p=>p.classList.toggle("on",p.getAttribute("data-panel")===code));
      }
      return;
    }
    const tl=e.target.closest(".gv-tt");
    if(tl){
      const host=tl.closest("[data-pane]");
      if(host){
        host.querySelectorAll(".gv-tt").forEach(x=>x.classList.remove("on"));tl.classList.add("on");
        host.querySelectorAll(".gv-ttpanel").forEach(p=>p.classList.toggle("on",p.getAttribute("data-w")===tl.dataset.w));
      }
      return;
    }
    const pba1=e.target.closest(".pb-a1");
    if(pba1){
      const host=pba1.closest(".pb-wrap");
      if(host){
        host.querySelectorAll(".pb-a1").forEach(x=>x.classList.remove("on"));pba1.classList.add("on");
        pbApplyFilter(host);
      }
      return;
    }
    const pba2=e.target.closest(".pb-a2");
    if(pba2){
      const host=pba2.closest(".pb-wrap");
      if(host){
        host.querySelectorAll(".pb-a2").forEach(x=>x.classList.remove("on"));pba2.classList.add("on");
        pbApplyFilter(host);
      }
      return;
    }
    const tlt=e.target.closest(".gv-tl-tab");
    if(tlt){
      const host=tlt.closest(".gv-tl");
      if(host){
        host.querySelectorAll(".gv-tl-tab").forEach(x=>x.classList.remove("on"));tlt.classList.add("on");
        host.querySelectorAll(".gv-tl-pane").forEach(pan=>pan.classList.toggle("on",pan.getAttribute("data-tl")===tlt.dataset.tl));
      }
      return;
    }
    const node=e.target.closest(".gv-node");
    if(node&&bg.querySelector('.gv-lv3')){
      const lv3=bg.querySelector('.gv-lv3');lv3.remove();
    }
    if(node){
      const g2=DATA.find(y=>y._id===node.dataset.g);
      const ev2=g2&&(g2.events||[]).find(y=>y._id===node.dataset.e);
      if(ev2){const lv3=document.createElement("div");lv3.innerHTML=gvLv3(g2,ev2);node.after(lv3.firstChild);}
      return;
    }
  });
  bg.addEventListener("click",e=>{if(e.target===bg)bg.classList.remove("open");});
  document.addEventListener("keydown",function esc(e){if(e.key==="Escape"){bg.classList.remove("open");document.removeEventListener("keydown",esc);}});
}
// 按游戏聚合：每款游戏一张卡，取最近的非done节点作为展示
const radarItems=[];
DATA.forEach(g=>{
  const evs=(g.events||[]).map(ev=>({ev,st:evStatus(ev)})).filter(x=>x.st!=="done");
  if(!evs.length)return;
  // 优先展示进行中(live)节点；live 内部按结束时间近的在前，结束相同时开始时间晚的(最新的进行中)在前；其后按开始时间最近的 upcoming 排前
  evs.sort((a,b)=>{
    if(a.st!==b.st)return a.st==="live"?-1:1;
    if(a.st==="live"){
      const d=evTarget(a.ev,a.st)-evTarget(b.ev,b.st);
      if(d)return d;
      return b.ev._startUTC-a.ev._startUTC;
    }
    return evTarget(a.ev,a.st)-evTarget(b.ev,b.st);
  });
  radarItems.push({g,ev:evs[0].ev,st:evs[0].st});
});

function remainDays(ev,st){ // 按 24 小时整块向下取整，与显示天数一致
  return Math.floor((evTarget(ev,st).getTime()-Date.now())/MS_DAY);
}
function remainHours(ev,st){
  return Math.floor((evTarget(ev,st).getTime()-Date.now())/MS_HOUR)%24;
}
function cdColorClass(ev,st){
  const d=remainDays(ev,st);
  if(d<0)return "cd-normal";
  if(d<=7)return "cd-red";
  if(d<=15)return "cd-yellow";
  return "cd-normal";
}
let activeTier="全部";
function tierCounts(){
  // 按全量游戏库统计（含无活跃节点），反映各评级真实游戏数
  const c={"S":0,"A":0,"B":0,"长尾":0};
  DATA.forEach(g=>{if(c[g.tier]!=null)c[g.tier]++;});
  return c;
}
function bannerHtml(g){
  if(g.cover_url)return `<div class="rc-banner" style="background-image:url('${esc(g.cover_url)}')"></div>`;
  return `<div class="rc-banner"><div class="ph">${(GROUP_META[g.group]||{}).emoji||"🎮"}</div></div>`;
}
function radarCardHtml(it){
  const {g,ev,st}=it;
  const isS=g.tier==='S';
  const targetUTC=evTarget(ev,st);
  // 大日期：进行中(live)显示开始日，upcoming 显示目标日；避免 live 区间被 evTarget 顶到结束次日
  const bigDayUTC=(st==="live"&&ev._startUTC)?ev._startUTC:targetUTC;
  const cpd=cnPad(bigDayUTC);
  const cls=cdColorClass(ev,st);
  const sep=st==="live"?`<span class="cd-sep ${cls}">进行中 · 距结束</span>`:`<span class="cd-sep ${cls}">距开服</span>`;
  const th0=isS?(GAME_THEME[g.key]||null):null;
  const tm=th0?`style="--tk-a:${th0.c1};--tk-b:${th0.c2};--tk-grad:${th0.grad}"`:"";
  return `<div class="radar-card ${isS?'is-s':''}" data-g="${g._id}" data-rid="${ev._id}" ${tm}>
    ${bannerHtml(g)}
    <div class="rc-badges">
      <span class="tier-badge tier-${esc(g.tier)}">${esc(g.tier)}</span>
      <span class="group-badge g-${esc(g.group)}">${(GROUP_META[g.group]||{}).emoji||""} ${esc(g.group)}</span>
    </div>
    <div class="rc-body">
      <div class="rc-gameline">${esc(g.name_cn||g.name_en)} · ${esc(g.owner)}</div>
      <div class="rc-title">${esc(ev.title)}</div>${window.FS_GAME_DAILY_MODE!=="history"?dailyIntelPreview(g):""}
      <div class="rc-bigdate"><span class="md ${cls}">${cpd.md}</span><span class="my">${cpd.year}</span></div>
      <div class="rc-weekday">${cnWeekday(bigDayUTC)} · 北京时间</div>
      <div class="rc-cd ${cls}" data-cd="${targetUTC.toISOString()}">
        ${sep}
        <span class="cd-num"><span class="d"></span><small>天</small></span>
        <span class="cd-num"><span class="h"></span><small>小时</small></span>
      </div>
    </div>
  </div>`;
}
function groupSubheadHtml(groupName,n){
  const meta=GROUP_META[groupName]||{emoji:"🎮",color:"#888"};
  return `<div class="group-subhead"><span class="gd" style="background:${meta.color}"></span><span>${meta.emoji}</span><span class="gname">${esc(groupName)}运营组</span><span class="gnum">${n}</span><span class="gline"></span></div>`;
}
function dailyIntelPreview(g){
  const rows=g.daily_events||[];
  if(rows.length)return `<p class="rc-weekday">${esc(rows[0].summary)}<br>官方情报 ${rows.length} 条 · 读取 ${esc(g.daily_collected_at||"未提供")}</p>`;
  if(g.seo_news?.length){const row=g.seo_news[0];return `<p class="rc-weekday">${esc(row.summary_zh)}<br>主站SEO资讯补充 · 发布 ${esc(row.published_at)}${g.seo_stale?" · 采集已过期":""}<br>活动时间待官方确认，不生成倒计时</p>`;}
  return `<p class="rc-weekday">${esc(g.daily_coverage==="empty"?"尚无可用采集结果，暂无法判断":g.daily_coverage==="missing"?"本批来源覆盖暂缺，暂无法判断":g.daily_coverage==="readable"?"官方入口可读，本批没有通过校验的节点":"原包历史资料，未重新核实")}</p>`;
}
function dailyIntelHtml(g){
  if(window.FS_GAME_DAILY_MODE==="history")return "";
  if(!g.daily_events?.length && g.seo_news?.length)return `<section class="gv-daily"><h3>主站News资讯补充</h3>${g.seo_news.map(row=>`<article><h4>${esc(row.title_zh)}</h4><p>${esc(row.summary_zh)}</p><p>主站SEO资讯 · 新闻发布：${esc(row.published_at)}${g.seo_stale?" · 采集已过期":""}。活动时间待官方确认。</p><a href="${esc(row.source_url)}" target="_blank" rel="noopener noreferrer">阅读MMOEXP原文</a></article>`).join("")}</section>`;
  return `<section class="gv-daily"><h3>已验证官方情报与摘要</h3>${(g.daily_events||[]).map(e=>`<article><h4>${esc(e.title)}</h4><p>${esc(e.summary)}</p><p>事件：${esc(e.event_date||"日期待确认")}${e.event_time?" "+esc(e.event_time):" · 时间未注明"}${e.timezone?" "+esc(e.timezone):" · 时区未注明"}<br>新闻发布：${esc(e.published_at||"来源未注明")} · 采集：${esc(e.collected_at)}</p><details><summary>官方原文证据</summary><blockquote>${esc(e.evidence)}</blockquote><a href="${esc(e.source_url)}" target="_blank" rel="noopener noreferrer">查看官方来源</a></details></article>`).join("")||dailyIntelPreview(g)}</section>`;
}
function radarNodeLessCardHtml(g){
  const isS=g.tier==='S';
  const th0=isS?(GAME_THEME[g.key]||null):null;
  const tm=th0?`style="--tk-a:${th0.c1};--tk-b:${th0.c2};--tk-grad:${th0.grad}"`:"";
  return `<div class="radar-card ${isS?'is-s':''}" data-g="${g._id}" ${tm}>
    ${bannerHtml(g)}
    <div class="rc-badges">
      <span class="tier-badge tier-${esc(g.tier)}">${esc(g.tier)}</span>
      <span class="group-badge g-${esc(g.group)}">${(GROUP_META[g.group]||{}).emoji||""} ${esc(g.group)}</span>
    </div>
    <div class="rc-body">
      <div class="rc-gameline">${esc(g.name_cn||g.name_en)} · ${esc(g.owner)}</div>
      <div class="rc-title">${esc(g.daily_events?.[0]?.title||g.seo_news?.[0]?.title_zh||(g.daily_coverage==="empty"?"尚无可用情报":g.daily_coverage==="missing"?"来源覆盖暂缺":g.daily_coverage==="readable"?"本批暂无已验证节点":"本期无活跃节点"))}</div>${dailyIntelPreview(g)}
      <div class="rc-cd rc-cd-idle"><span class="cd-sep cd-normal">暂无排期</span></div>
    </div>
  </div>`;
}
// 全部游戏库视图：展示全部入库游戏（含无活跃节点），按组分类
function allGamesHtml(){
  const order=["球类","RPG","综合"];
  // 每款游戏快照：有非done事件取最近，否则 node-less
  function snap(g){
    const evs=(g.events||[]).map(ev=>({ev,st:evStatus(ev)})).filter(x=>x.st!=="done").sort((a,b)=>evTarget(a.ev,a.st)-evTarget(b.ev,b.st));
    return evs.length?{g,ev:evs[0].ev,st:evs[0].st}:{g,nodeLess:true};
  }
  let html="";
  order.forEach(gn=>{
    const arr=DATA.filter(g=>g.group===gn);
    if(!arr.length)return;
    html+=groupSubheadHtml(gn,arr.length);
    html+=arr.map(snap).map(it=>it.nodeLess?radarNodeLessCardHtml(it.g):radarCardHtml(it)).join("");
  });
  const other=DATA.filter(g=>!order.includes(g.group));
  if(other.length){html+=groupSubheadHtml("综合",other.length);html+=other.map(snap).map(it=>it.nodeLess?radarNodeLessCardHtml(it.g):radarCardHtml(it)).join("");}
  const none=document.createDocumentFragment?null:null;
  if(!html)html=`<div class="empty" style="grid-column:1/-1">暂无游戏</div>`;
  return html;
}
function radarNodeLessHtml(){return allGamesHtml();}
// 全部库搜索态：带 nodeLess 快照的分组渲染
function groupedAllGamesSearchHtml(items){
  const order=["球类","RPG","综合"];
  let html="";
  order.forEach(gn=>{
    const sub=items.filter(it=>it.g.group===gn);
    if(!sub.length)return;
    html+=groupSubheadHtml(gn,sub.length);
    html+=sub.map(it=>it.nodeLess?radarNodeLessCardHtml(it.g):radarCardHtml(it)).join("");
  });
  const other=items.filter(it=>!order.includes(it.g.group));
  if(other.length)html+=other.map(it=>it.nodeLess?radarNodeLessCardHtml(it.g):radarCardHtml(it)).join("");
  if(!html)html=`<div class="empty" style="grid-column:1/-1">没有匹配结果</div>`;
  return html;
}
function placeholderCardHtml(groupName){
  const meta=GROUP_META[groupName]||{emoji:"🎮"};
  return `<div class="radar-card placeholder" aria-disabled="true">
    <div class="rc-banner"><div class="ph">${meta.emoji}</div></div>
    <div class="rc-body" style="text-align:center">
      <div class="ph-title">${esc(groupName)}运营组</div>
      <div class="ph-hint">＋ 待补充游戏</div>
    </div>
  </div>`;
}
function groupedRadarHtml(items,showPlaceholders){
  const order=["球类","RPG","综合"];
  // 空分组时若该组存在 A 级游戏，从原始数据兜底列出，避免空占位
  function gradeFill(gn){
    const arr=DATA.filter(g=>g.group===gn && g.tier==="A").map(g=>{
      const evs=(g.events||[]).map(ev=>({ev,st:evStatus(ev)})).sort((a,b)=>evTarget(a.ev,a.st)-evTarget(b.ev,b.st));
      return evs.length?{g,ev:evs[0].ev,st:evs[0].st}:null;
    }).filter(Boolean);
    // 去重到每款一款（同款不同事件只取最近一张）
    const seen={};const out=[];
    arr.forEach(it=>{if(!seen[it.g._id]){seen[it.g._id]=1;out.push(it);}});
    return out;
  }
  let html="";
  order.forEach(gn=>{
    const sub=items.filter(it=>it.g.group===gn);
    if(!sub.length){
      if(showPlaceholders){
        const fill=gradeFill(gn);
        if(fill.length){html+=groupSubheadHtml(gn,fill.length);html+=fill.map(radarCardHtml).join("");}
        else{html+=groupSubheadHtml(gn,0);html+=placeholderCardHtml(gn);}
      }
      return;
    }
    html+=groupSubheadHtml(gn,sub.length);
    html+=sub.map(it=>it.nodeLess?radarNodeLessCardHtml(it.g):radarCardHtml(it)).join("");
  });
  const other=items.filter(it=>!order.includes(it.g.group));
  if(other.length)html+=other.map(it=>it.nodeLess?radarNodeLessCardHtml(it.g):radarCardHtml(it)).join("");
  return html;
}
function renderRadar(){
  const grid=document.getElementById("radarGrid");
  let items,showPlaceholders=false;
  if(activeTier==="全部"){
    // 全部游戏库视图：搜索时从全库过滤
    if(state.q){
      const q=state.q;
      items=DATA.filter(g=>{
        const hay=[g.name_en,g.name_cn,g.owner,(GROUP_META[g.group]||{}).emoji||"",g.group].join(" ").toLowerCase();
        return hay.includes(q);
      }).map(g=>{
        const evs=(g.events||[]).map(ev=>({ev,st:evStatus(ev)})).filter(x=>x.st!=="done").sort((a,b)=>evTarget(a.ev,a.st)-evTarget(b.ev,b.st));
        return evs.length?{g,ev:evs[0].ev,st:evs[0].st}:{g,nodeLess:true};
      });
      const total=items.length;
      grid.innerHTML=groupedAllGamesSearchHtml(items);
      document.getElementById("radarCount").textContent=total;
      return;
    }
    grid.innerHTML=allGamesHtml();
    document.getElementById("radarCount").textContent=DATA.length;
    return;
  }
  if(state.q){
    items=DATA.filter(g=>g.tier===activeTier).map(g=>{
      const evs=(g.events||[]).map(ev=>({ev,st:evStatus(ev)})).filter(x=>x.st!=="done").sort((a,b)=>evTarget(a.ev,a.st)-evTarget(b.ev,b.st));
      const hay=[g.name_en,g.name_cn,g.owner,(GROUP_META[g.group]||{}).emoji||"",g.group].join(" ").toLowerCase();
      if(!hay.includes(state.q))return null;
      return evs.length?{g,ev:evs[0].ev,st:evs[0].st}:{g,nodeLess:true};
    }).filter(Boolean);
  }else{
    // 该 tier 下全量游戏：有活跃节点取最近事件，无活跃节点用 node-less 卡兜底，避免只剩个别有事件的游戏
    items=DATA.filter(g=>g.tier===activeTier).map(g=>{
      const evs=(g.events||[]).map(ev=>({ev,st:evStatus(ev)})).filter(x=>x.st!=="done").sort((a,b)=>evTarget(a.ev,a.st)-evTarget(b.ev,b.st));
      return evs.length?{g,ev:evs[0].ev,st:evs[0].st}:{g,nodeLess:true};
    });
    showPlaceholders=true;
  }
  if(!items.length && !showPlaceholders){grid.innerHTML=`<div class="empty" style="grid-column:1/-1">没有匹配结果</div>`;}
  else grid.innerHTML=groupedRadarHtml(items,showPlaceholders);
  document.getElementById("radarCount").textContent=items.length;
}
function renderHero(){
  const media=document.getElementById("heroMedia");
  // prefer S-tier covers, then fill with others
  const order={"S":0,"A":1,"B":2,"长尾":3};
  const ranked=DATA.slice().sort((a,b)=>(order[a.tier]??9)-(order[b.tier]??9));
  const picks=ranked.slice(0,6);
  media.innerHTML=picks.map(g=>{
    const bg=g.cover_url?`background-image:url('${esc(g.cover_url)}')`:"";
    return `<div class="hm" style="${bg}"></div>`;
  }).join("");
}
function renderTierTabs(){
  const c=tierCounts();
  ["S","A","B","长尾"].forEach(t=>{const el=document.getElementById("tn-"+t);if(el)el.textContent=c[t];});
  const tall=document.getElementById("tn-全部");
  if(tall)tall.textContent=DATA.length;
}
function renderUrgent(){
  const strip=document.getElementById("urgentScroll");
  if(window.FS_GAME_DAILY_MODE==="empty"){
    strip.innerHTML='<div class="empty">尚无可用采集结果，暂无法判断预警。</div>';
    document.getElementById("urgentCount").textContent="待确认";return;
  }
  const items=radarItems.filter(it=>{
    const d=remainDays(it.ev,it.st);
    return d>=0&&d<=7;
  });
  if(!items.length){strip.innerHTML=window.FS_GAME_DAILY_MODE==="live"?'<div class="empty">已验证情报中，未来 7 天暂无明确时间的预警节点；请结合来源缺口与待确认日期查看。</div>':`<div class="empty">历史资料中未来 7 天暂无节点</div>`;document.getElementById("urgentCount").textContent=0;return;}
  strip.innerHTML=items.map(it=>{
    const {g,ev,st}=it;
    const targetUTC=evTarget(ev,st);
    const cpd=cnPad(targetUTC);
    const label=st==="live"?"距结束":"距开服";
    const cover=g.cover_url
      ?`<div class="uc-cover" style="background-image:url('${esc(g.cover_url)}')"></div>`
      :`<div class="uc-cover">${(GROUP_META[g.group]||{}).emoji||"🎮"}</div>`;
    return `<div class="urgent-card" data-rid="${ev._id}">
      <div class="uc-top">
        ${cover}
        <div style="min-width:0">
          <div class="uc-game"><span class="tier-badge tier-${esc(g.tier)}">${esc(g.tier)}</span> ${esc(g.name_cn||g.name_en)}</div>
          <div class="uc-title">${esc(ev.title)}</div>
        </div>
      </div>
      <div class="uc-body">
        <div class="uc-date cd-red">${cpd.md} <span style="font-size:11px;color:var(--tx2)">${cnWeekday(targetUTC)}</span></div>
        <div class="uc-cd cd-red">${label} <span data-cd="${targetUTC.toISOString()}"><span class="d"></span>天 <span class="h"></span>小时</span></div>
      </div>
    </div>`;
  }).join("");
  document.getElementById("urgentCount").textContent=items.length;
}

function openEvent(gId,eId){
  const g=DATA.find(x=>x._id===gId);
  const ev=g&&(g.events||[]).find(x=>x._id===eId);
  if(!g||!ev)return;
  const st=evStatus(ev);
  const hero=g.cover_url?`<div class="modal-hero" style="background-image:url('${esc(g.cover_url)}')">`:`<div class="modal-hero"><div class="ph">${(GROUP_META[g.group]||{}).emoji||"🎮"}</div>`;
  const cd=st!=="done"?`<div class="modal-cd-big" data-target="${evTarget(ev,st).toISOString()}">
      <div class="mcd-unit"><b class="d"></b><span>天</span></div>
      <div class="mcd-unit"><b class="h"></b><span>小时</span></div>
    </div>`:"";
  const tags=[ev.type,ev.version_type,ev.platform,ev.estimated?"估算日期":null].filter(Boolean).map(t=>`<span class="tag ${t===ev.type?'ev':''}">${esc(t)}</span>`).join("");
  const svcs=(g.services||[]).map(s=>`<span class="svc${(g.key_services||[]).includes(s)?' key':''}">${esc(s)}</span>`).join("");
  document.getElementById("modal").innerHTML=`
    ${hero}<button class="modal-close" id="modalClose">✕</button></div>
    <div class="modal-content">
      <div class="modal-game">${esc(g.name_en)} · ${(GROUP_META[g.group]||{}).emoji} ${esc(g.group)}组 · ${esc(g.owner)}</div>
      <div class="modal-title">${esc(ev.title)}</div>
      <div class="tag-row">${tags}</div>
      ${cd}
      <div class="info-grid">
        <div class="info"><div class="k">开始 · 北京时间</div><div class="v">${cnDateStr(ev._startUTC)} ${cnWeekday(ev._startUTC)} ${bjHM(ev._startUTC)}</div></div>
        <div class="info"><div class="k">结束 · 北京时间</div><div class="v">${ev._isRange?cnDateStr(ev._endUTC)+" "+cnWeekday(ev._endUTC)+" "+bjHM(ev._endUTC):"单日事件"}</div></div>
        <div class="info"><div class="k">版本类型</div><div class="v">${esc(ev.version_type||"—")}</div></div>
        <div class="info"><div class="k">平台</div><div class="v">${esc(ev.platform||(g.platforms||[]).join(" / ")||"—")}</div></div>
      </div>
      ${ev.detail?`<div class="modal-desc">${esc(ev.detail)}</div>`:""}
      <div class="info"><div class="k">游戏介绍</div><div class="v" style="font-weight:500;font-size:12.5px;line-height:1.6">${esc(g.intro||"—")}</div></div>
      <div style="height:12px"></div>
      <div style="font-size:11px;color:var(--tx2);margin-bottom:6px">可经营服务 ${g.key_services&&g.key_services.length?'<span style="color:var(--ac)">（蓝色为重点）</span>':''}</div>
      <div class="svc-list">${svcs||'<span class="tag">暂无</span>'}</div>
      ${ev.source?`<a class="src-link" href="${esc(ev.source)}" target="_blank" rel="noopener">🔗 查看官方来源</a>`:""}
    </div>`;
  document.getElementById("modalBg").classList.add("open");
  document.getElementById("modalClose").onclick=closeModal;
}
function closeModal(){document.getElementById("modalBg").classList.remove("open");}

function tickCd(){
  const now=Date.now();
  document.querySelectorAll(".modal-cd-big[data-target]").forEach(el=>{
    let diff=new Date(el.dataset.target).getTime()-now;
    if(diff<0)diff=0;
    el.querySelector(".d").textContent=Math.floor(diff/MS_DAY);
    el.querySelector(".h").textContent=pad(Math.floor(diff%MS_DAY/3600000));
  });
  document.querySelectorAll("[data-cd]").forEach(el=>{
    let diff=new Date(el.dataset.cd).getTime()-now;
    if(diff<0)diff=0;
    const scope=el.closest(".radar-card,.urgent-card")||el;
    const set=(cls,v)=>{scope.querySelectorAll(cls).forEach(x=>x.textContent=v);};
    set(".d",Math.floor(diff/MS_DAY));
    set(".h",pad(Math.floor(diff%MS_DAY/3600000)));
  });
  // 详情页：待跟进节点实时倒计时
  document.querySelectorAll("[data-gvn]").forEach(el=>{
    const diff=new Date(el.dataset.gvn).getTime()-now;
    el.textContent=diff<=0?"即将开始":("还有 "+Math.floor(diff/MS_DAY)+" 天 "+pad(Math.floor(diff%MS_DAY/3600000))+" 小时");
  });
}
function tickClock(){
  const d=new Date();
  document.getElementById("clockDate").textContent=d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate())+" "+["周日","周一","周二","周三","周四","周五","周六"][d.getDay()];
  document.getElementById("clockTime").textContent=pad(d.getHours())+":"+pad(d.getMinutes())+":"+pad(d.getSeconds());
}
function bind(){
  document.getElementById("searchInput").oninput=e=>{state.q=e.target.value.trim().toLowerCase();renderRadar();};
  document.getElementById("radarGrid").addEventListener("click",e=>{
    const card=e.target.closest(".radar-card");
    if(!card||card.classList.contains("placeholder"))return;
    openGameDetail(card.dataset.g||(DATA.find(x=>(x.events||[]).some(v=>v._id===card.dataset.rid))||{})._id);
  });
  document.getElementById("tierTabs").addEventListener("click",e=>{
    const b=e.target.closest(".tier-tab");if(!b)return;
    document.querySelectorAll("#tierTabs .tier-tab").forEach(x=>x.classList.remove("active"));
    b.classList.add("active");activeTier=b.dataset.tier;
    document.getElementById("searchInput").value="";state.q="";
    renderRadar();
  });
  function openByRid(evId){const g=DATA.find(x=>(x.events||[]).some(v=>v._id===evId));if(g)openGameDetail(g._id);}
  document.getElementById("urgentScroll").addEventListener("click",e=>{
    const card=e.target.closest(".urgent-card");
    if(card)openByRid(card.dataset.rid);
  });
  document.getElementById("modalBg").addEventListener("click",e=>{if(e.target.id==="modalBg")closeModal();});
  document.addEventListener("keydown",e=>{if(e.key==="Escape")closeModal();});
}


/* ===== FC 27 情报周报 ===== */
window.FCBRIEF = {"updated":"2026-09-30 11:37","mode":"manual","cats":[{"code":"version","name":"版本动态","ic":"🛠️","tag":["补丁更新","服务器","漏洞","版本预告"],"tagT":"gray","items":["EA SPORTS FC 27 于9月25日全球正式发售，推出 The Grounds 及 FUT 画廊等全新模式，新赛季正式开启","SBC 列表排序 BUG 致玩家误提交高价值球员卡，精简 SBC 选择列表渲染异常实际提交了高分球员，造成资产损失","v1.0.1 补丁修复绕过每日 XP 限制的漏洞，大幅下调每周及经理任务经验奖励，降低每周肝度上限","严重地面传球 BUG 导致球异常起飞或球员停滞，玩家误认手柄损坏，EA 已介入调查"],"tm":["09-25","09-27","09-29","09-30"]},{"code":"market","name":"金币行情","ic":"💰","tag":["金币价格","球员卡价","SBC经济","竞品定价"],"tagT":"gray","note":"原包记录：采集 0 事件，市场处于预售前静默期","items":["市场处于 FC27 预售前静默期，金币/卡价/SBC 经济暂无显著异动","需关注 easysbc/fifauteam FC27 预测卡价与 pack odds 更新","盯 G2G/Eldorado/MMOGA 等平台 FC27 金币货架上架时间与首日定价","关注 FC Points 官方定价与 EA Play 折扣、Ultimate Edition 预购奖励"],"tm":["09-26","09-26","09-26","09-26"]},{"code":"kol_social","name":"KOL社媒","ic":"📺","tag":["Twitch主播","YouTube创作者","Reddit热议","X/Twitter话题"],"tagT":"gray","items":["FC27 首发遭严重传球 BUG，Steam 差评轰炸，口碑跌至褒贬不一，玩家吐槽缺乏创新及微交易过多","9月 Twitch 涨粉榜：easportsfc 以超3.5万粉丝增长居首，DannyAarons 与 OriginalVicz 紧随其后","Team Gullit 发布 FC27 全新球员跑位机制教学视频，由前世界冠军 Manuel Bachoore 出镜","创作者 NealGuides 发布 FC27 早期 Meta 4-2-1-3 阵型及10万预算新手阵容指南","社区热词：地面传球BUG(负面)、Steam差评轰炸(负面)、手动防守系统(负面)、10万预算阵容(正面)"],"tm":["09-26","09-30","09-28","09-27","09-30"]},{"code":"seo","name":"SEO情报","ic":"🚀","tag":["搜索趋势","关键词排名","流量渠道","竞品SEO"],"tagT":"gray","note":"原包说明：线上公开数据综合汇总（导入快照）","items":["FC27 发售带来系列搜索热度峰值：Google Trends 相对指数季内走高，英国/荷兰/挪威搜索意图居前五（英国100/荷兰73/挪威62）","核心竞争词：\"EA SPORTS FC 27\"、\"FC 27\"、\"The Grounds\"、\"FC Points\" 占据近期足球游戏搜索高地","直播流量反哺搜索：Kick 首十日观看时长占比43.6%、Twitch 48.9%","竞品SEO占位监测：Steam 商店页与 FC Pro 官网为核心权威入口"],"tm":["09-30","09-30","09-30","09-30"]},{"code":"content","name":"内容攻略","ic":"🧩","tag":["攻略指南","阵容推荐","模式解析","新手教程"],"tagT":"gray","note":"原包说明：线上公开数据综合汇总（导入快照）","items":["The Grounds 全新社交足球模式成内容主轴：街球、1v1、Clubs 玩法攻略需求旺","全新手动防守+动态角球调整引发打法变革：10万预算新手阵容指南热度高","经理生涯转会市场重建：谈判机制、5星球探等新增内容催生经营流攻略","FUT 画廊(Gallery)与进化(Evo)系统玩法解析走热，Tier 3 Mbappe 造型带动外观攻略"],"tm":["09-30","09-28","09-28","09-30"]},{"code":"esports","name":"电竞赛事","ic":"🏆","tag":["赛事日程","战队动态","奖金池","转播信号"],"tagT":"gray","note":"原包说明：线上公开数据综合汇总（导入快照）","items":["FC Pro 27 新赛季官宣开启，通往 FC Pro 世界锦标赛","首发直播大战成焦点：首十日超2900万观看小时，Kick(43.6%)几乎追平 Twitch(48.9%)","观看地理集中欧洲：德国/英国/法国贡献约50%观看时长，波兰以约11%频道数成黑马","Twitch 上 FC27 排第7、Kick 第4，足球内容向 K 平台迁移信号明显"],"tm":["09-29","09-29","09-29","09-30"]},{"code":"exploit","name":"漏洞预警","ic":"⚠️","tag":["刷币漏洞","作弊外挂","封号潮","反作弊"],"tagT":"gray","note":"原包说明：线上公开数据综合汇总（导入快照）","items":["首发期技术BUG密集：严重地面传球BUG致球异常、门将单刀/低平球僵直冻结、SBC排序BUG致误提交高价值卡","稳定性问题集中：连接EA服务器瞬间崩溃(CTD)、对局随机卡顿/同步掉线、Rush GK触发重复卡顿","作弊生态活跃：AutoBuyer/AutoBidder 竞价机器人、Cheat Engine/Trainer 改分改能力，买币转移(拍卖抬价/代练)仍是主要刷币路径","风控红线提示：EA 内核级反作弊已启用，买币/外挂账号高封禁风险，RMT 打击趋严"],"tm":["09-30","09-30","09-30","09-30"]}]};
function sIntelDims(g){
  const fcKeys=["ea-sports-fc","fc26","fc27","fc","ea-sports-fc-26","ea-sports-fc-27"];
  const isFC=(g&&(fcKeys.includes(String(g.key).toLowerCase())||/\bFC\b|\bFIFA\b/i.test(g.name_en||"")));
  if(isFC){
    const b=window.FCBRIEF||{cats:[]};
    return (b.cats||[]).map(function(c){return {ic:c.ic||"📡",title:c.name,items:(c.items||[]).slice(0,5)};});
  }
  if(g&&String(g.key).toLowerCase()==="aion2"){
    const b=(typeof AION2BRIEF!=="undefined"?AION2BRIEF:null)||{cats:[]};
    return (b.cats||[]).map(function(c){return {ic:c.ic||"📡",title:c.name,items:(c.items||[]).slice(0,5)};});
  }
  if(g&&typeof GAMEBRIEFS!=="undefined"&&GAMEBRIEFS[String(g.key).toLowerCase()]){
    const b=GAMEBRIEFS[String(g.key).toLowerCase()]||{cats:[]};
    return (b.cats||[]).map(function(c){return {ic:c.ic||"📡",title:c.name,items:(c.items||[]).slice(0,5)};});
  }
  const cus=(typeof SA_INTEL!=="undefined"&&SA_INTEL)?SA_INTEL[g.key]:null;
  if(!cus)return null;
  const codes=["version","market","kol_social","seo","content","esports","exploit"];
  const cname={"version":"版本动态","market":"金币/行情","kol_social":"KOL社媒","seo":"SEO情报","content":"内容攻略","esports":"电竞赛事","exploit":"漏洞预警"};
  const cic={"version":"🛠️","market":"💰","kol_social":"📺","seo":"🚀","content":"🧩","esports":"🏆","exploit":"⚠️"};
  return codes.map(function(c){return {ic:cic[c],title:cname[c],items:((cus.items&&cus.items[c])||[]).slice(0,5)};});
}
function renderFC(){
  const cnt=document.getElementById("fcBriefCount"); if(cnt)cnt.textContent="8 款 S 级";
  const meta=document.getElementById("fcMeta"); if(meta)meta.textContent="S 级 8 款 · 版本/行情/KOL/SEO/内容/电竞/漏洞 7 维导入情报";
  const g=document.getElementById("fcGrid"); if(!g)return;
  g.className="gs-stack";
  const DATA0=(typeof DATA!=="undefined"?DATA:window.GAME_TIMELINE_DATA)||[];
  const S_KEYS=["ea-sports-fc","mlb-the-show-26","aion2","diablo4","poe2","arc-raiders","runescape","wow-forever"];
  const gsStar="<span class=\"gs-stars\">★★★★★</span>";
  const cards=S_KEYS.map(function(key){
    const gg=(DATA0||[]).find(function(x){return x&&x.key===key;}); if(!gg)return "";
    const ic=gg.icon||"\uD83C\uDFAE";
    const name=gg.name_cn||gg.name||key;
    const grp=(gg.group||"综合");
    // 直接复用游戏tab内的「导入情报」界面：横向维度tab + 信息列表带日期
    const intel=renderIntelTabs(gg);
    return "<div class=\"gs-term\" id=\"gs-card-"+key+"\" data-fc="+key+"><span class=\"gs-side\"></span>"
      +"<div class=\"gs-top\"><i class=\"gs-ic\">"+ic+"</i><b class=\"gs-name\">"+esc(name)+"</b>"+gsStar+"<span class=\"gs-tag\">"+esc(grp)+"组</span><span class=\"gs-badge\">S级</span></div>"
      +"<div class=\"fc-plan-host\" id=\"fc-plan-"+key+"\">"+intel+"</div></div>";
  }).join("");
  g.innerHTML=cards||"<div class='fc-item-empty'>暂无 S 级情报</div>";
}
function bindFC(){
  var btn=document.getElementById("fcCollectBtn");
  if(btn){btn.addEventListener("click",function(){
    renderFCtoast("每日情报按北京时间09:00计划采集官方公开来源；查看顶部成功时间与覆盖缺口。历史模式仅展示原包资料，人工解读不会重新联网核验。");
  });}
  // 首页「周报-游戏情报」里的导入情报 tab：点击维度切换对应信息面板（复用游戏tab内的交互）
  var grid=document.getElementById("fcGrid");
  if(grid){grid.addEventListener("click",function(e){
    var fm=e.target.closest?e.target.closest(".fc-tabm"):null;
    if(!fm)return;
    var host=fm.closest(".gs-term")||fm.closest("[data-fc]");
    if(!host)return;
    var code=fm.getAttribute("data-intel");
    host.querySelectorAll(".fc-tabm").forEach(function(x){x.classList.remove("on");});
    fm.classList.add("on");
    host.querySelectorAll(".fc-panel").forEach(function(p){p.classList.toggle("on",p.getAttribute("data-panel")===code);});
    if(window.renderFCtoast)renderFCtoast("已切换到「"+fm.textContent.replace(/^\d{2}/,"").trim()+"」维度");
  });}
}

function renderFCtoast(msg){
  var m=document.getElementById("fcToast");
  if(!m){m=document.createElement("div");m.id="fcToast";document.body.appendChild(m);
    var st=document.createElement("style");st.textContent="#fcToast{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:#1d1d1f;color:#fff;padding:12px 20px;border-radius:12px;font-size:13px;z-index:9999;box-shadow:0 8px 30px rgba(0,0,0,.25);max-width:80vw;text-align:center}";
    document.head.appendChild(st);}
  m.textContent=msg;m.style.opacity=1;setTimeout(function(){m.style.opacity=0;},2600);
}

/* ===== 快捷导航（一级 + 二级） ===== */
(function(){
  function jv(id){return document.getElementById(id);}
  var NAV=[
    {name:"游戏雷达",ic:"🎯",id:"sec-radar",desc:"三组全量开服节点",children:[
        {name:"🎲 游戏-更新倒计时",anchor:"sec-radar"},
        {name:"🕹 全部游戏库",anchor:"sec-radar",tier:"全部"},
        {name:"🔴 S 级",anchor:"sec-radar",tier:"S"},
        {name:"🟠 A 级",anchor:"sec-radar",tier:"A"},
        {name:"🟡 B 级",anchor:"sec-radar",tier:"B"}
    ]},
    {name:"⚠ 必盯-七日内预警",ic:"⏱",id:"sec-urgent",desc:"近一周节点高优先级预警",children:[
        {name:"🔔 必盯节点带",anchor:"sec-urgent"}
    ]},
    {name:"📡 周报-游戏情报",ic:"📡",id:"sec-fc",desc:"官方每日情报与历史资料",childrenKey:"fc"}
  ];
  function fcChildren(){
    var D=(typeof DATA!=="undefined"?DATA:window.GAME_TIMELINE_DATA)||[];
    var S_KEYS=["ea-sports-fc","mlb-the-show-26","aion2","diablo4","poe2","arc-raiders","runescape","wow-forever"];
    var out=S_KEYS.map(function(k){var gg=D.find(function(x){return x&&x.key===k;});return {name:(gg?((gg.icon||"")+" "+(gg.name_cn||k)):k),anchor:"sec-fc",card:"gs-card-"+k};});
    out.unshift({name:"📡 S级 7 款总览",anchor:"sec-fc"});
    return out;
  }
  function build(){
    var body=jv("qnBody"); if(!body)return;
    body.innerHTML=NAV.map(function(n,i){
      var kids=n.childrenKey==="fc"?fcChildren():(n.children||[]);
      var cHtml=kids.map(function(k){
        return "<button class='qn-c2' data-anchor='"+(k.anchor||"")+"' data-tier='"+(k.tier||"")+"' data-card='"+(k.card||"")+"'><span class='qp'></span>"+k.name+"</button>";
      }).join("");
      return "<div class='qn-item' data-idx='"+i+"'>"+
        "<button class='qn-i1'><span class='qn-ic'>"+n.ic+"</span><span>"+n.name+"<small style='display:block;font-size:10.5px;color:var(--tx3);font-weight:500'>"+n.desc+"</small></span><span class='qn-cnt'>⌄</span></button>"+
        "<div class='qn-child'>"+cHtml+"</div></div>";
    }).join("");
    body.querySelectorAll(".qn-i1").forEach(function(btn){
      btn.addEventListener("click",function(){
        btn.closest(".qn-item").classList.toggle("open");
      });
    });
    body.querySelectorAll(".qn-c2").forEach(function(btn){
      btn.addEventListener("click",function(){
        var tier=btn.getAttribute("data-tier");
        var card=btn.getAttribute("data-card");
        var anchor=btn.getAttribute("data-anchor");
        if(card){gotoCard(card);return;}
        if(tier){activateTier(tier);}
        if(anchor){scrollToId(anchor);}
      });
    });
  }
  function scrollToId(id){
    var el=jv(id); if(!el)return;
    el.scrollIntoView({behavior:"smooth",block:"start"});
  }
  function activateTier(tier){
    var t=jv("tierTabs"); if(!t)return;
    var bt=t.querySelector('.tier-tab[data-tier="'+tier+'"]');
    if(bt)bt.click();
  }
  function gotoCard(card){
    // 若 FC 未渲染（例如空档期），先确保滚到 FC 区
    var el=jv(card);
    if(!el){scrollToId("sec-fc");return;}
    el.scrollIntoView({behavior:"smooth",block:"center"});
    el.classList.remove("flash");void el.offsetWidth;el.classList.add("flash");
    setTimeout(function(){el.classList.remove("flash");},1800);
  }
  function open(){jv("qn").classList.add("show");jv("qnBg").classList.add("show");jv("qnFab").classList.add("off");}
  function close(){jv("qn").classList.remove("show");jv("qnBg").classList.remove("show");jv("qnFab").classList.remove("off");}
  function bind(){
    var fab=jv("qnFab"),bg=jv("qnBg"),x=jv("qnX"),ex=jv("qnExpand"),co=jv("qnCollapse");
    if(fab)fab.addEventListener("click",open);
    if(x)x.addEventListener("click",close);
    if(bg)bg.addEventListener("click",close);
    if(ex)ex.addEventListener("click",function(){jv("qnBody").querySelectorAll(".qn-item").forEach(function(i){i.classList.add("open");});});
    if(co)co.addEventListener("click",function(){jv("qnBody").querySelectorAll(".qn-item").forEach(function(i){i.classList.remove("open");});});
  }
  build();bind();
})();

/* ===== 顶部横向一级导航 ===== */
(function(){
  function jv(id){return document.getElementById(id);}
  function scrollToId(id){
    var el=jv(id); if(!el)return;
    el.scrollIntoView({behavior:"smooth",block:"start"});
  }
  function activateTier(tier){
    var t=jv("tierTabs"); if(!t)return;
    var bt=t.querySelector('.tier-tab[data-tier="'+tier+'"]');
    if(bt)bt.click();
  }
  function gotoCard(card){
    var el=jv(card);
    if(!el){scrollToId("sec-fc");return;}
    el.scrollIntoView({behavior:"smooth",block:"center"});
    el.classList.remove("flash");void el.offsetWidth;el.classList.add("flash");
    setTimeout(function(){el.classList.remove("flash");},1800);
  }
  function fcSub(){
    var b=window.FCBRIEF; if(!b||!b.cats)return[];
    return b.cats.map(function(c){return {name:c.name,tag:c.items&&c.items.length+" 条",act:function(){gotoCard("fc-card-"+c.code);}};});
  }
  var NAV=[
    {name:"游戏雷达",ic:"🎯",kids:[
        {name:"游戏-更新倒计时",act:function(){scrollToId("sec-radar");}},
        {name:"全部游戏库",tag:"27",act:function(){activateTier("全部");scrollToId("sec-radar");}},
        {name:"S 级",act:function(){activateTier("S");scrollToId("sec-radar");}},
        {name:"A 级",act:function(){activateTier("A");scrollToId("sec-radar");}},
        {name:"B 级",act:function(){activateTier("B");scrollToId("sec-radar");}}
    ]},
    {name:"必盯-七日内预警",ic:"⏱",kids:[
        {name:"必盯节点带",act:function(){scrollToId("sec-urgent");}}
    ]},
    {name:"周报-游戏情报",ic:"📡",kids:fcSub}
  ];
  function build(){
    var inner=jv("navbarInner"); if(!inner)return;
    inner.innerHTML=NAV.map(function(n,i){
      var kids = (typeof n.kids==="function") ? n.kids() : (n.kids||[]);
      var cHtml=kids.map(function(k){
        return "<button class='nav-c2' data-i='"+i+"'><span class='np'></span>"+k.name+(k.tag?"<span class='nav-tag'>"+k.tag+"</span>":"")+"</button>";
      }).join("");
      return "<div class='nav-item' data-i='"+i+"'><button class='nav-i1'><span class='n-ic'>"+n.ic+"</span>"+n.name+"<i class='n-arr'>⌄</i></button>"+
        (kids.length?"<div class='nav-drop'>"+cHtml+"</div>":"")+"</div>";
    }).join("");
    // 右侧静态信息
    var clock=document.createElement("div");
    clock.className="nav-static"; clock.id="navStatus";
    clock.innerHTML="<span id='navCount'></span>";
    inner.appendChild(clock);
  }
  function bind(){
    var inner=jv("navbarInner"); if(!inner)return;
    // 一级点击开合
    inner.querySelectorAll(".nav-item").forEach(function(item){
      var i1=item.querySelector(".nav-i1"); if(!i1)return;
      i1.addEventListener("click",function(e){
        e.stopPropagation();
        var was=item.classList.contains("open");
        inner.querySelectorAll(".nav-item.open").forEach(function(o){o.classList.remove("open");});
        if(!was)item.classList.add("open");
      });
      // 二级
      item.querySelectorAll(".nav-c2").forEach(function(c2){
        c2.addEventListener("click",function(){
          var idx=parseInt(c2.getAttribute("data-i"),10);
          var act=NAV[idx]&&NAV[idx].kids? (typeof NAV[idx].kids==="function"?NAV[idx].kids():NAV[idx].kids)[parseInt(c2._k||0,10)] :null;
          // 通过 DOM 顺序定位对应 kid
          var parent=c2.closest(".nav-item");
          var all=parent.querySelectorAll(".nav-c2");
          var k=Array.prototype.indexOf.call(all,c2);
          var kids = (typeof NAV[idx].kids==="function") ? NAV[idx].kids() : (NAV[idx].kids||[]);
          if(kids[k]&&kids[k].act){ kids[k].act(); }
          inner.querySelectorAll(".nav-item.open").forEach(function(o){o.classList.remove("open");});
        });
      });
    });
    // 点击空白关闭
    document.addEventListener("click",function(){inner.querySelectorAll(".nav-item.open").forEach(function(o){o.classList.remove("open");});});
  }
  function tickNav(){
    var c=jv("navCount"); if(!c)return;
    var urgent=jv("urgentCount"); var fc=jv("fcBriefCount");
    var u=urgent?urgent.textContent:"0"; var f=fc?fc.textContent:"";
    c.textContent="⚡ 必盯 "+u+"  ·  📡 FC 周报 "+f;
  }
  build();bind();tickNav();
  scheduleGameTimer(tickNav,3000);
})();


const fsGameSeed = DATA.map(g=>({...g,events:(g.events||[]).map(e=>({...e}))}));
window.fsApplyGameDaily = function(snapshot,seoSnapshot){
  window.FS_GAME_DAILY_MODE=snapshot?(snapshot.status==="succeeded"?"live":"empty"):"history";
  DATA.splice(0,DATA.length,...fsGameSeed.map(g=>({...g,events:snapshot?[]:g.events.map(e=>({...e})),insight_events:snapshot?[]:undefined,daily_events:snapshot?[]:undefined,seo_news:[],seo_stale:false,daily_collected_at:snapshot?.collected_at,daily_coverage:snapshot?(snapshot.status!=="succeeded"?"empty":snapshot.coverage?.covered_games?.includes(g.key)?"readable":"missing"):"history"})));
  if(snapshot){
    const names={release:"新作发售",season:"赛季",update:"更新",server:"新服",maintenance:"维护",delay:"延期",announcement:"公告"};
    for(const item of snapshot.events){
      if(item.game_key==="college-football-26")continue;
      let game=DATA.find(g=>g.key===item.game_key);
      if(!game){game={key:item.game_key,_id:item.game_key,name_en:item.game_name,name_cn:item.game_name,tier:"待评估",group:"综合",owner:"待指派",services:[],events:[],insight_events:[],intro:"由官方发布渠道发现；经营评级与负责人尚待确认。"};DATA.push(game);}
      game.daily_events??=[];game.daily_events.push(item);game.daily_coverage="events";game.daily_collected_at=snapshot.collected_at;
      game.insight_events.push({title:item.title,date:item.event_date,source:item.source_url});
      // Hour countdowns require an explicit source date, time and UTC offset.
      if(!item.event_date||!item.event_time||!item.timezone)continue;
      const offset=item.timezone==="UTC"?"Z":item.timezone.slice(3);
      const target=new Date(item.event_date+"T"+item.event_time+":00"+offset);
      if(!Number.isFinite(target.getTime()))continue;
      game.events.push({_id:item.event_id,title:item.title,type:names[item.kind]||"公告",date:item.event_date,end_date:null,
        detail:item.summary+"\n官方原文："+item.evidence+"\n新闻发布："+(item.published_at||"未注明")+"；采集："+item.collected_at,
        source:item.source_url,estimated:false,_start:item.event_date,_end:item.event_date,_isRange:false,_tz:"UTC",
        _startUTC:target,_endUTC:target});
    }
  }
  if(snapshot && seoSnapshot){
    for(const game of DATA){
      if(game.daily_events?.length)continue;
      game.seo_news=(seoSnapshot.documents||[]).filter(row=>row.game_keys.includes(game.key)&&row.title_zh&&row.summary_zh).sort((a,b)=>b.published_at.localeCompare(a.published_at));
      game.seo_stale=Date.now()>Date.parse(seoSnapshot.stale_after);
    }
  }
  radarItems.splice(0);
  for(const g of DATA){
    const active=g.events.map(ev=>({ev,st:evStatus(ev)})).filter(x=>x.st!=="done").sort((a,b)=>evTarget(a.ev,a.st)-evTarget(b.ev,b.st));
    if(active.length)radarItems.push({g,ev:active[0].ev,st:active[0].st});
  }
  renderHero();renderTierTabs();renderRadar();renderUrgent();renderFC();tickCd();
  window.dispatchEvent(new CustomEvent("fs-game-data-updated"));
};

renderHero();
renderTierTabs();
renderRadar();
renderUrgent();
renderFC();
bind();
bindFC();
tickClock();tickCd();
scheduleGameTimer(tickClock,1000);
scheduleGameTimer(tickCd,30000);

/* ===== 背景装饰生成（光点 + 游戏素材） ===== */
(function(){
  var box=document.getElementById("bgDeco"); if(!box)return;
  var reduce=window.matchMedia&&window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // 光点：实心彩色圆珠，多层分层
  var pal=["p1","p2","p3","p4"];
  var dots=90;
  for(var i=0;i<dots;i++){
    var d=document.createElement("i");d.className="dot "+pal[i%pal.length];d.setAttribute("aria-hidden","true");
    var r=Math.random();
    var s = r<0.5 ? 3+Math.random()*4 : (r<0.85 ? 8+Math.random()*6 : 15+Math.random()*8); // 3-23px 大小分层
    d.style.width=s+"px";d.style.height=s+"px";
    d.style.left=(Math.random()*100)+"%";d.style.top=(Math.random()*100)+"%";
    var dur=10+Math.random()*18;d.style.animationDuration=dur+"s";
    var delay=-Math.random()*dur;d.style.animationDelay=delay+"s";
    d.style.opacity=(0.14+Math.random()*0.16).toFixed(2); // 14%-30%
    box.appendChild(d);
  }
  // 游戏素材 emoji
  var gems=["🎮","🕹","🎯","🏆","⚽","🏀","⚾","🗝","💠","⚔️","🛡","🚀","👾","🎲","♟","🧙","🐉","✨"];
  var spots=22;
  for(var j=0;j<spots;j++){
    var g=document.createElement("i");
    g.className="gem"+(j%3===0?" big":(j%4===0?" sm":""));
    g.setAttribute("aria-hidden","true");
    g.textContent=gems[Math.floor(Math.random()*gems.length)];
    g.style.left=(Math.random()*100)+"%";g.style.top=(Math.random()*100)+"%";
    var dur2=12+Math.random()*22;g.style.animationDuration=dur2+"s";
    g.style.animationDelay=(-Math.random()*dur2)+"s";
    box.appendChild(g);
  }
  if(reduce){box.querySelectorAll(".dot,.gem").forEach(function(e){e.style.animation="none";});}
})();
;
(function(){
function DATA(){return window.REGION_RELEASES||{items:[],sources:{},notes:[]};}
function REGS(){return DATA().regions||["北美","欧洲","中东","日本","韩国","俄罗斯"];}
var TYPE_LABEL={"新作发售":"新作","资料片":"资料片","赛季":"赛季","测试/PTR":"测试","新服":"新服"};
var TODAY=(function(){var d=new Date();d.setHours(0,0,0,0);return d;})();
var curReg="全部",curType="全部",curHidePassed=false,sortBy="date";
function $(i){return document.getElementById(i);}
function parseD(s){if(!s||s==="待确认")return null;var m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(s);if(!m)return null;return new Date(+m[1],+m[2]-1,+m[3]);}
function daysUntil(ds){var d=parseD(ds);if(!d)return null;return Math.round((d-TODAY)/86400000);}
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];});}
function tierCls(t){return t==="S"?"rg-tS":t==="A"?"rg-tA":"rg-tB";}
function typeCls(t){return ({"新作发售":"rg-ty-new","资料片":"rg-ty-exp","赛季":"rg-ty-sea","测试/PTR":"rg-ty-ptr","新服":"rg-ty-srv"})[t]||"";}
function visibleItems(){
  var arr=(DATA().items||[]).filter(function(it){
    if(curReg!=="全部"&&(it.regions||[]).indexOf(curReg)<0)return false;
    if(curType!=="全部"&&it.type!==curType)return false;
    if(curHidePassed){var dd=daysUntil(it.date);if(dd!==null&&dd<0)return false;}
    return true;
  });
  arr.sort(function(a,b){
    var da=parseD(a.date),db=parseD(b.date);
    if(sortBy==="ip"){
      var w={"S":0,"A":1,"B":2},wa=w[a.ip_tier]==null?9:w[a.ip_tier],wb=w[b.ip_tier]==null?9:w[b.ip_tier];
      if(wa!==wb)return wa-wb;
    }
    if(da&&db)return da-db;if(da)return -1;if(db)return 1;return 0;
  });
  return arr;
}
function cdHtml(it){
  var dd=daysUntil(it.date);
  if(it.daily_verified){
    if(dd===null)return '<span class="rg-cd rg-tbd">事件日期待确认</span>';
    if(!it.event_time||!it.timezone)return '<span class="rg-cd rg-tbd">日期已公布 · 时间或时区待确认</span>';
    return '<span class="rg-cd">'+esc(it.event_time+' '+it.timezone)+(dd<0?' · 事件日期已过':'')+'</span>';
  }
  if(dd===null)return '<span class="rg-cd rg-tbd">日期待确认</span>';
  if(dd<0)return '<span class="rg-cd rg-done">已上线 +'+(-dd)+'天</span>';
  if(dd===0)return '<span class="rg-cd rg-now">今天上线</span>';
  if(dd<=7)return '<span class="rg-cd rg-soon">'+dd+' 天后</span>';
  return '<span class="rg-cd">'+dd+' 天后</span>';
}
function cardHtml(it){
  var dd=daysUntil(it.date), passed=(dd!==null&&dd<0);
  var dShort=(it.date&&it.date!=="待确认")?it.date.slice(5).replace("-","/"):"TBD";
  var dYear=(it.date&&it.date!=="待确认")?it.date.slice(0,4):"待官方公布";
  var regs=(it.regions||[]).map(function(r){return '<span class="rg-reg">'+esc(r)+'</span>';}).join("");
  return '<article class="rg-card'+(passed?" rg-passed":"")+'">'
    +'<div class="rg-card-top"><div class="rg-date"><b>'+esc(dShort)+'</b><span>'+esc(dYear)+'</span></div>'+cdHtml(it)+'</div>'
    +'<h4 class="rg-title">'+esc(it.title)+'</h4>'
    +'<div class="rg-en">'+esc(it.name_en||"")+'</div>'
    +'<div class="rg-tags"><span class="rg-tier '+tierCls(it.ip_tier)+'">'+esc(it.ip_tier)+'</span>'
    +'<span class="rg-type '+typeCls(it.type)+'">'+esc(TYPE_LABEL[it.type]||it.type)+'</span>'
    +'<span class="rg-plat">'+esc(it.platform)+'</span></div>'
    +'<div class="rg-regs">'+regs+'</div>'
    +'<p class="rg-biz">💼 '+esc(it.biz_note)+'</p>'
    +'<div class="rg-foot"><span class="rg-pub">'+esc(it.publisher)+'</span>'
    +'<a class="rg-src" href="'+esc(it.source_url)+'" target="_blank" rel="noopener">↗ '+esc(it.source_name||"来源")+'</a></div>'
    +'</article>';
}
function sourcesHtml(reg){
  if(reg==="全部")return '<div class="rg-src-empty">选择具体地区，展开该地区官方监控入口（Steam 区域榜 / 暴雪·EA·拳头 / NC·Nexon·PA / PIF·EWC 等）</div>';
  var list=DATA().sources[reg]||[];
  if(!list.length)return '<div class="rg-src-empty">该地区监控源整理中</div>';
  return '<div class="rg-src-grid">'+list.map(function(s){
    return '<a class="rg-src-chip" href="'+esc(s.url)+'" target="_blank" rel="noopener">'
      +'<span class="rg-sc-name">'+esc(s.name)+'</span>'
      +'<span class="rg-sc-focus">'+esc(s.focus)+'</span>'
      +'<span class="rg-sc-go">↗</span></a>';
  }).join("")+'</div>';
}
function render(){
  document.querySelectorAll("#rgRegTabs .rg-tab").forEach(function(b){b.classList.toggle("on",b.dataset.reg===curReg);});
  document.querySelectorAll("#rgTypeTabs .rg-mini").forEach(function(b){b.classList.toggle("on",b.dataset.type===curType);});
  document.querySelectorAll("#rgSort .rg-mini").forEach(function(b){b.classList.toggle("on",b.dataset.sort===sortBy);});
  var hb=$("rgHidePassed");if(hb)hb.classList.toggle("on",curHidePassed);
  $("rgSrcPanel").innerHTML=sourcesHtml(curReg);
  var arr=visibleItems();
  $("rgCount").textContent=arr.length+" 条";
  $("rgGrid").innerHTML=arr.length?arr.map(cardHtml).join(""):DATA().collection_available===false?'<div class="rg-empty">尚无可用采集结果，暂无法判断新游节点。</div>':'<div class="rg-empty">该筛选条件下暂无条目</div>';
  var nb=$("rgNotes");
  if(nb){nb.innerHTML=(DATA().notes||[]).map(function(n){return "<li>"+esc(n)+"</li>";}).join("");}
}
function init(){
  if(!$("sec-region"))return;
  $("rgRegTabs").addEventListener("click",function(e){var b=e.target.closest(".rg-tab");if(!b)return;curReg=b.dataset.reg;render();});
  $("rgTypeTabs").addEventListener("click",function(e){var b=e.target.closest(".rg-mini");if(!b)return;curType=b.dataset.type;render();});
  $("rgSort").addEventListener("click",function(e){var b=e.target.closest(".rg-mini");if(!b)return;sortBy=b.dataset.sort;render();});
  $("rgHidePassed").addEventListener("click",function(){curHidePassed=!curHidePassed;render();});
  $("rgSrcToggle").addEventListener("click",function(){
    var open=$("rgSrcPanel").classList.toggle("open");
    this.classList.toggle("open",open);
  });
  $("rgUpdated").textContent="原包标注更新于 "+(DATA().updated||"")+"　·　监控窗口 "+(DATA().window||"")+"　·　导入快照 · 未接入自动采集";
  window.fsRenderGameRegion=render;
  render();scheduleGameTimer(render,60000);
}
window.REGION_RELEASES={"updated": "2026-10-13", "window": "2026-10-13 ~ 2027-04-11", "regions": ["北美", "欧洲", "中东", "日本", "韩国", "俄罗斯"], "sources": {"北美": [{"name": "Steam 美国热销榜", "url": "https://store.steampowered.com/charts/topselling/US", "focus": "新作冲榜、年货排名"}, {"name": "Steam 全球热销榜", "url": "https://store.steampowered.com/charts/topselling/global", "focus": "全球热度基准"}, {"name": "Blizzard News (US)", "url": "https://news.blizzard.com/en-us", "focus": "魔兽/暗黑/COD/OW 版本与赛季"}, {"name": "WoW 官网新闻", "url": "https://worldofwarcraft.blizzard.com/en-us/news/", "focus": "Midnight/Forever/BCC 补丁"}, {"name": "Diablo IV 新闻", "url": "https://diablo4.blizzard.com/en-us/news/", "focus": "赛季、职业扩展"}, {"name": "Call of Duty 官博", "url": "https://www.callofduty.com/blog", "focus": "MW4 及 Warzone 赛季"}, {"name": "Riot – LoL News", "url": "https://www.leagueoflegends.com/en-us/news/", "focus": "补丁、世界赛版本"}, {"name": "LoL Esports 赛程", "url": "https://lolesports.com/en-US/schedule", "focus": "MSI/Worlds 赛历"}, {"name": "EA News", "url": "https://www.ea.com/news", "focus": "FC/Madden 官方口径"}, {"name": "EA FC Pitch Notes", "url": "https://forums.ea.com/tag/pitch%20notes?nodeId=board%3Aea-sports-fc-game-info-hub-en", "focus": "FC27 赛季起止（官方帖）"}, {"name": "Amazon Games News", "url": "https://www.amazongames.com/en-us/news", "focus": "Lost Ark 西方服动态"}, {"name": "Daybreak Press", "url": "https://www.daybreakgames.com/press", "focus": "EQ Legends 资料片/制作人信"}, {"name": "Epic Games Store News", "url": "https://store.epicgames.com/en-US/news", "focus": "独占/限免/新作"}, {"name": "GOG News", "url": "https://www.gog.com/en/news", "focus": "老游戏重发、CRPG/MMO"}, {"name": "MMORPG.com 新闻", "url": "https://www.mmorpg.com/news", "focus": "全球 MMO 研发与上线"}, {"name": "IGDB", "url": "https://www.igdb.com", "focus": "upcoming PC 发售日历（建议走 API）"}], "欧洲": [{"name": "Steam 德国热销榜", "url": "https://store.steampowered.com/charts/topselling/DE", "focus": "欧洲大盘风向"}, {"name": "Blizzard News (EU)", "url": "https://news.blizzard.com/en-gb", "focus": "欧服维护/赛季（CET）"}, {"name": "Square Enix News", "url": "https://www.square-enix-games.com/en_US/news", "focus": "FFXIV 资料片/发布日"}, {"name": "Path of Exile 2 News", "url": "https://pathofexile2.com/news", "focus": "PoE2 联赛/1.0"}, {"name": "Pearl Abyss News", "url": "https://www.pearlabyss.com/en-US/News", "focus": "Crimson Desert、BDO"}, {"name": "FFXIV Lodestone (EU)", "url": "https://eu.finalfantasyxiv.com/lodestone/topics/", "focus": "8.0 Evercold、补丁维护"}], "中东": [{"name": "Savvy Games Media Center", "url": "https://www.savvygames.com/media-center", "focus": "PIF 投资并购、EA-Savvy 进展"}, {"name": "Esports World Cup", "url": "https://esports-worldcup.com/en_US", "focus": "EWC 赛历/参赛项目"}, {"name": "PIF 新闻室", "url": "https://www.pif.gov.sa/en/newsroom-media/", "focus": "EA/Savvy/Nintendo 资本动向"}, {"name": "Qiddiya 官网", "url": "https://www.qiddiya.com/en", "focus": "Qiddiya 电竞城进展"}, {"name": "Inven Global (EN)", "url": "https://labs.invenglobal.com/", "focus": "韩媒英文站，沙特展会/投资"}, {"name": "IGN Middle East", "url": "https://me.ign.com/en", "focus": "中东本地游戏/电竞"}, {"name": "Steam 全球榜（中东替代）", "url": "https://store.steampowered.com/charts/topselling/global", "focus": "⚠无 SA/AE 分区，用全球榜±TR"}], "日本": [{"name": "Steam 日本热销榜", "url": "https://store.steampowered.com/charts/topselling/JP", "focus": "日本市场风向"}, {"name": "FFXIV Lodestone (JP)", "url": "https://jp.finalfantasyxiv.com/lodestone/", "focus": "8.0 白银のワンダラー/Fan Fest"}, {"name": "4Gamer.net", "url": "https://www.4gamer.net/", "focus": "日厂新作/发售表/财报"}, {"name": "ファミ通.com", "url": "https://www.famitsu.com/", "focus": "日厂发售/访谈"}, {"name": "VALORANT 日本 News", "url": "https://playvalorant.com/ja-jp/news/", "focus": "冠军赛/补丁"}], "韩国": [{"name": "Steam 韩国热销榜", "url": "https://store.steampowered.com/charts/topselling/KR", "focus": "韩国市场风向"}, {"name": "NCSoft Newsroom", "url": "https://www.nc.com/newsroom/news/articles/", "focus": "AION2/TL/Horizon/GW3 全球公告"}, {"name": "plaync 韩国门户", "url": "https://plaync.co.kr", "focus": "TL/AION/Lineage 韩服更新"}, {"name": "PURPLE 平台", "url": "https://purple.plaync.com", "focus": "NC 自营 PC/跨端发行"}, {"name": "AION2 公告板", "url": "https://aion2.plaync.com/en-us/board/notice/list", "focus": "AION2 版本/服务器"}, {"name": "Nexon 全球 News", "url": "https://www.nexon.com/main/en/news", "focus": "MapleStory Classic/DNF/Vindictus"}, {"name": "Lost Ark 韩服(STOVE)", "url": "https://m-lostark.game.onstove.com/News/Notice", "focus": "韩服团本领先西方 2–8 周"}, {"name": "Blizzard Korea", "url": "https://news.blizzard.com/ko-kr", "focus": "暴雪韩服公告"}, {"name": "Inven（韩文）", "url": "https://www.inven.co.kr/", "focus": "韩游最快爆料（反爬强·人工）"}, {"name": "Nexon IR", "url": "https://company.nexon.com/eng/ir", "focus": "DNF Classic 等财报口径"}], "俄罗斯": [{"name": "Steam 俄罗斯热销榜", "url": "https://store.steampowered.com/charts/topselling/RU", "focus": "俄区大盘/低价区流向"}, {"name": "GoHa.Ru", "url": "https://goha.ru/", "focus": "俄语区 MMO 垂直媒体"}, {"name": "StopGame", "url": "https://stopgame.ru/", "focus": "俄区新作/版本"}, {"name": "Igromania", "url": "https://www.igromania.ru/", "focus": "俄区综合游戏媒体"}, {"name": "Lost Ark 俄服(Astrum)", "url": "https://la.mail.ru/", "focus": "俄服独立运营线（人工核可达）"}]}, "items": [{"title": "魔兽世界：午夜 12.1.5 补丁", "name_en": "World of Warcraft: Midnight – Patch 12.1.5", "publisher": "Blizzard", "platform": "Battle.net", "regions": ["北美", "欧洲", "韩国", "日本"], "type": "资料片", "date": "2026-10-13", "ip_tier": "A", "biz_note": "正式服资料片中期补丁，版本开放前后材料/金币与代练练级需求短线抬升，提前备货正式服账号。", "source_url": "https://worldofwarcraft.blizzard.com/en-us/news/", "source_name": "WoW 官网 (已确认)"}, {"title": "英雄联盟 2026 全球总决赛（26.20）", "name_en": "League of Legends Worlds 2026 (Patch 26.20)", "publisher": "Riot Games", "platform": "Riot", "regions": ["北美", "欧洲", "韩国", "日本"], "type": "赛季", "date": "2026-10-16", "ip_tier": "S", "biz_note": "10/16 入围赛(洛杉矶)→11/15 布鲁克林决赛；世界赛期间租号/陪玩/定位单全年峰值，国服 26.20 已 10/9 更新。", "source_url": "https://lolesports.com/en-US/schedule", "source_name": "LoL Esports 赛程"}, {"title": "冒险岛世界 经典服 全球开放", "name_en": "MapleStory Classic – Global Grand Launch", "publisher": "Nexon", "platform": "多平台", "regions": ["北美", "欧洲", "韩国"], "type": "新作发售", "date": "2026-10-21", "ip_tier": "A", "biz_note": "创始人包 10/14 23:59 PDT 截止，10/21 全量开放；怀旧新服开服首月是账号/Meso/升级代练黄金窗口。", "source_url": "https://maplestory.nexon.net/news", "source_name": "Nexon 官网"}, {"title": "魔兽燃烧远征怀旧服 P4 祖阿曼", "name_en": "WoW BCC – Phase 4: Zul'Aman", "publisher": "Blizzard", "platform": "Battle.net", "regions": ["北美", "欧洲", "韩国", "日本"], "type": "资料片", "date": "2026-10-22", "ip_tier": "A", "biz_note": "官方 10/9 公告 10/22 全球上线（PTR 10/9-12）；Zul'Aman 限时箱子机制带动怀旧服金币消耗与代打需求。", "source_url": "https://worldofwarcraft.blizzard.com/en-us/news/24310652", "source_name": "Blizzard 公告 10/9"}, {"title": "EA SPORTS FC 27 第二赛季(FUT)", "name_en": "EA SPORTS FC 27 – Season 2", "publisher": "Electronic Arts", "platform": "多平台", "regions": ["北美", "欧洲", "中东", "日本", "韩国"], "type": "赛季", "date": "2026-10-22", "ip_tier": "A", "biz_note": "S1 于 10/22 06:59 UTC 结束、S2 同日开至 12/3；赛季切换是 FUT 账号与 FC Points 交易高峰，中东土豪为核心买家。", "source_url": "https://forums.ea.com/tag/pitch%20notes?nodeId=board%3Aea-sports-fc-game-info-hub-en", "source_name": "EA 官方论坛"}, {"title": "使命召唤：现代战争4", "name_en": "Call of Duty: Modern Warfare 4", "publisher": "Activision", "platform": "多平台", "regions": ["北美", "欧洲", "中东", "日本", "韩国"], "type": "新作发售", "date": "2026-10-23", "ip_tier": "S", "biz_note": "战役抢先 10/16、DMZ 10/20、全模式 10/23；已登 Steam 美/德/韩/日热销榜，首月账号与解锁代练需求集中。", "source_url": "https://www.callofduty.com/blog", "source_name": "CoD 官博"}, {"title": "红色沙漠 DLC《Charting the Unknown》", "name_en": "Crimson Desert: Charting the Unknown", "publisher": "Pearl Abyss", "platform": "多平台", "regions": ["北美", "欧洲", "日本", "韩国", "俄罗斯"], "type": "资料片", "date": "2026-10-29", "ip_tier": "B", "biz_note": "由 10/15 延期至 10/29，$24.99；本体 3 月发售首个大更新，关注存量玩家回流与账号资产价值变化。", "source_url": "https://www.pearlabyss.com/en-US/News", "source_name": "Pearl Abyss 官网"}, {"title": "魔兽世界：Forever（永久新经典服）", "name_en": "World of Warcraft: Forever", "publisher": "Blizzard", "platform": "Battle.net", "regions": ["北美", "欧洲", "韩国", "日本"], "type": "新作发售", "date": "2026-11-04", "ip_tier": "S", "biz_note": "11/4 15:00 PST 全球上线（北京 11/5），并入 WoW 订阅无需买本体；全新永久服+新种族新区域，年度级账号/金币/代练机会，需专项备货。", "source_url": "https://worldofwarcraft.blizzard.com/en-us/news/", "source_name": "BlizzCon 2026 / WoW 官网"}, {"title": "失落的方舟西方服 Belgardin 团本", "name_en": "Lost Ark (West) – Belgardin Raid", "publisher": "Amazon Games / Smilegate", "platform": "Steam", "regions": ["北美", "欧洲", "韩国"], "type": "资料片", "date": "待确认", "ip_tier": "A", "biz_note": "路线图 Part 4 仅给 10 月（含新护腕）；韩服 9/23 已先上，西方按 10 月跟，11 月 Kazeros Act 3 Extreme。", "source_url": "https://www.playlostark.com/en-gb/news/articles/lost-ark-2026-roadmap-part-4", "source_name": "Lost Ark 路线图"}, {"title": "流放之路2 1.0 正式版（转免费）", "name_en": "Path of Exile 2 – Version 1.0", "publisher": "Grinding Gear Games", "platform": "Steam", "regions": ["北美", "欧洲", "俄罗斯", "韩国", "日本"], "type": "新作发售", "date": "2026-12-11", "ip_tier": "S", "biz_note": "EA 结束转免费+新增决斗者，ExileCon 11/7-8 预热；ARPG 年底最大节点，开服通货/装备/代练需求远超 EA 期。", "source_url": "https://pathofexile2.com/news", "source_name": "PoE2 官网"}, {"title": "无尽的任务传奇：库纳克统治者", "name_en": "EverQuest Legends: Rulers of Kunark", "publisher": "Daybreak", "platform": "独立客户端", "regions": ["北美", "欧洲"], "type": "资料片", "date": "待确认", "ip_tier": "B", "biz_note": "制作人信(9/17)口径 mid-December；等级上限 55、新转生系统与拍卖行，订阅制小众但付费老玩家集中。", "source_url": "https://www.daybreakgames.com/press/eqlegends/article/eqlegends-producers-letter-sept-17-2026", "source_name": "Daybreak 制作人信"}, {"title": "最终幻想14 8.0 Evercold", "name_en": "FINAL FANTASY XIV: Evercold (8.0)", "publisher": "Square Enix", "platform": "多平台", "regions": ["北美", "欧洲", "日本"], "type": "资料片", "date": "待确认", "ip_tier": "S", "biz_note": "官方仅给 2027 年 1 月窗口；10/31-11/1 东京 Fan Fest 公布第二职业与确切日，出日即锁并提前备 Gil/满级账号。", "source_url": "https://jp.finalfantasyxiv.com/lodestone/topics/", "source_name": "FFXIV Lodestone"}, {"title": "魔兽午夜 12.2 Eclipse 与第三赛季", "name_en": "WoW Midnight – 12.2 Eclipse & S3", "publisher": "Blizzard", "platform": "Battle.net", "regions": ["北美", "欧洲", "韩国", "日本"], "type": "赛季", "date": "待确认", "ip_tier": "A", "biz_note": "BlizzCon 面板已披露无日期，窗口 Q4 2026-Q1 2027；新 M+/团本是正式服金币代练最强需求节点，盯官网日期。", "source_url": "https://worldofwarcraft.blizzard.com/en-us/news/24298591", "source_name": "WoW 官网面板"}, {"title": "暗黑破坏神4 亚马逊职业扩展", "name_en": "Diablo IV – Amazon Class Expansion", "publisher": "Blizzard", "platform": "多平台", "regions": ["北美", "欧洲", "韩国", "日本"], "type": "资料片", "date": "待确认", "ip_tier": "A", "biz_note": "官方口径 2027 上半年，是否落 1-3 月待确认；新职业历来引发起号潮与带练/装备峰值，出日即启动备货。", "source_url": "https://diablo4.blizzard.com/en-us/news/", "source_name": "D4 官网"}, {"title": "王权与自由 运营权转回 NCSoft/PURPLE", "name_en": "Throne and Liberty – Publishing Transfer", "publisher": "NCSoft", "platform": "多平台", "regions": ["北美", "欧洲", "日本", "韩国"], "type": "新服", "date": "待确认", "ip_tier": "A", "biz_note": "官方 8/11 公告 Q4 2026 迁移；账号资产延续但登录/充值通道变更，迁移期账号纠纷高发，提前备好交付与售后话术。", "source_url": "https://tl.plaync.com", "source_name": "TL 官网 8/11 公告"}, {"title": "Horizon Steel Frontiers", "name_en": "Horizon Steel Frontiers", "publisher": "NCSoft / Sony", "platform": "独立客户端", "regions": ["北美", "欧洲", "日本", "韩国"], "type": "新作发售", "date": "待确认", "ip_tier": "A", "biz_note": "G-Star 2025 公布，PC+移动经 PURPLE 发行，第三方口径 2026 底-2027；索尼 IP+NC MMO，定档即评估账号与货币体系。", "source_url": "https://sonyinteractive.com/en/news/press-releases/", "source_name": "SIE 新闻稿"}, {"title": "MLB The Show 27（棒球年货）", "name_en": "MLB The Show 27", "publisher": "Sony / San Diego Studio", "platform": "多平台", "regions": ["北美", "日本", "韩国"], "type": "新作发售", "date": "待确认", "ip_tier": "A", "biz_note": "官网(10/13)仍在更新 26 季后赛，27 未公布；按惯例 3 月发售，1 月底-2 月盯封面/抢先体验，DD 账号提前布局。", "source_url": "https://theshow.com/news/", "source_name": "MLB The Show 官网"}, {"title": "NBA 2K27 第二赛季", "name_en": "NBA 2K27 – Season 2", "publisher": "2K", "platform": "Steam", "regions": ["北美", "欧洲", "中东", "日本", "韩国"], "type": "赛季", "date": "待确认", "ip_tier": "B", "biz_note": "官方仅称 S2 前会发补丁、未给日；按 2K 节奏预计 11 月前后，卡池更替带动 MyTEAM 账号与 MT 币交易。", "source_url": "https://nba.2k.com/2k27/", "source_name": "NBA 2K 官网"}, {"title": "洛奇英雄传：反抗命运（F2P）", "name_en": "Vindictus: Defying Fate", "publisher": "Nexon", "platform": "Steam", "regions": ["北美", "欧洲", "韩国"], "type": "新作发售", "date": "待确认", "ip_tier": "B", "biz_note": "官方口径 2027 年内转 F2P；动作 MMO 老 IP 重启，上线初期角色培养代练与初始账号有一波需求。", "source_url": "https://www.nexon.com/main/en/news", "source_name": "Nexon 官网"}, {"title": "DNF 经典怀旧服", "name_en": "Dungeon & Fighter Classic", "publisher": "Nexon / Neople", "platform": "独立客户端", "regions": ["韩国"], "type": "新作发售", "date": "待确认", "ip_tier": "A", "biz_note": "Nexon 财报口径 2027 年，首发应韩服、全球版未定；怀旧服金币/账号交易体量历史极大，若开全球端是必争品类，盯 IR。", "source_url": "https://company.nexon.com/eng/ir", "source_name": "Nexon IR"}, {"title": "上古世纪：编年史（抢先体验）", "name_en": "ArcheAge Chronicles", "publisher": "Kakao / XLGAMES", "platform": "Steam", "regions": ["北美", "欧洲", "韩国"], "type": "新作发售", "date": "待确认", "ip_tier": "B", "biz_note": "第三方口径 2026 底 EA（此前网络测试仅美加），Kakao 财报未给确日；老玩家交易意识强，EA 开服账号/材料窗口值得蹲。", "source_url": "https://www.mmorpg.com/news", "source_name": "MMORPG.com / Kakao"}, {"title": "战争机器：E-Day", "name_en": "Gears of War: E-Day", "publisher": "Xbox Game Studios", "platform": "多平台", "regions": ["欧洲", "北美"], "type": "新作发售", "date": "待确认", "ip_tier": "A", "biz_note": "微软第一方射击大作PC端同步发售，预计将带动初期账号租赁与代练需求。", "source_url": "https://store.steampowered.com/app/3010850/Gears_of_War_EDay", "source_name": "Steam 欧洲热销榜"}, {"title": "龙之信条2：黑暗觉者扩展包", "name_en": "Dragon's Dogma 2: Dark Arisen Expansion", "publisher": "Capcom", "platform": "Steam", "regions": ["欧洲"], "type": "资料片", "date": "待确认", "ip_tier": "A", "biz_note": "卡普空知名ARPG大型资料片，可能带动老玩家回归及代练、金币交易需求。", "source_url": "https://store.steampowered.com/app/2593290/Dragons_Dogma_2_Dark_Arisen_Expansion", "source_name": "Steam 欧洲热销榜"}], "notes": ["AION 2 已于 10/5 全球上线（Steam+PURPLE，峰值 40 万+同时在线），10 月为首个运营月，Kina 红利期按既有情报执行。", "New World: Aeternum 将于 2027-01-31 关服（已下架）——账号/资产归零风险，严禁再收货。", "PIF 正评估 EA 与 Savvy 合并（9/10 Bloomberg，未成局）；若落地 FC/Madden 发行与账号政策可能变化，长期跟踪。", "Kingdom of Gaming 2026（利雅得 12/1-3，Savvy/Ubisoft/Roblox 领衔）。"]};
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init);else init();
})();
;
(function(){
  function initModTabs(){
    var bar=document.getElementById("modTabBar"); if(!bar)return;
    var tabs=[].slice.call(bar.querySelectorAll(".modtab"));
    var secs=tabs.map(function(t){return document.getElementById(t.getAttribute("data-target"));});
    tabs.forEach(function(t){
      t.addEventListener("click",function(){
        var el=document.getElementById(t.getAttribute("data-target"));
        if(el){el.scrollIntoView({behavior:"smooth",block:"start"});}
      });
    });
    var ticking=false;
    function spy(){
      ticking=false;
      var barH=bar.offsetHeight||44;
      var probe=barH+24, idx=0;
      for(var i=0;i<secs.length;i++){var s=secs[i]; if(s&&s.getBoundingClientRect().top<=probe)idx=i;}
      tabs.forEach(function(t,i){t.classList.toggle("on",i===idx);});
    }
    window.addEventListener("scroll",function(){if(!ticking){ticking=true;requestAnimationFrame(spy);}},{passive:true});
    spy();
  }
  if(document.readyState==="loading"){document.addEventListener("DOMContentLoaded",initModTabs);}
  else{initModTabs();}
})();
