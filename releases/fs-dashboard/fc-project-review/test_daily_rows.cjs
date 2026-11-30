'use strict';
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright-core');

(async () => {
  const week = {game:'FC27', scope:'all', start:'2026-11-16', end:'2026-11-18',
    kpi:{salesUsd:600, profitCny:60}, daily:[
      {date:'2026-11-16', salesUsd:100, profitCny:10, marginPct:10},
      {date:'2026-11-17', salesUsd:200, profitCny:20, marginPct:10},
      {date:'2026-11-18', salesUsd:300, profitCny:30, marginPct:10}]};
  const current = {...week, start:'2026-11-17', kpi:{salesUsd:0, profitCny:null}, daily:[
    {date:'2026-11-17', salesUsd:null, profitCny:null, marginPct:null},
    {date:'2026-11-18', salesUsd:0, profitCny:-5, marginPct:-10}]};
  // Use the actual weekly projection with fixture API pages, no network or production data.
  week.seo_ranks = JSON.parse(execFileSync(process.env.PYTHON || 'python', ['-X','utf8','-B','-c',
    "import json; from traffic_test import RankFixture; from seo_week import weekly_ranks; RankFixture.days=('2026-11-11','2026-11-18'); print(json.dumps(weekly_ranks('2026-11-18',RankFixture().get)))"], {cwd:__dirname}));
  current.seo_ranks = {status:'unavailable'};
  const reference = {...week, start:'2026-11-24', end:'2026-11-25', traffic:{
    periods:{previous:{start:current.start, end:current.end}},
    search:{status:'complete', previous:{clicks:120}}}};
  reference.seo_ranks = {...week.seo_ranks, visibility:[{country:null}]};
  const data = {asOf:'2026-11-18', defaultPeriod:current, packets:[week,current,reference]};
  const html = execFileSync(process.env.PYTHON || 'python', ['-X','utf8','-B','-c',
    'import json,sys,package_dashboard; print(package_dashboard.build(json.load(sys.stdin)))'],
    {cwd:__dirname, input:JSON.stringify(data), encoding:'utf8', maxBuffer:4*1024*1024});
  const browser = await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_EXECUTABLE});
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', route => route.abort());
    await page.setContent(html);
    const choose = packet => page.selectOption('#loaded-period',
      [packet.game,packet.scope,packet.start,packet.end].join('|'), {force:true});
    const rows = () => page.locator('#sales-trend tbody tr').allTextContents();
    for (let i = 0; i < 3; i++) {
      await choose(current);
      assert.deepEqual(await rows(), ['2026-11-17——', '2026-11-18$0.00-¥5.00']);
      assert.match(await page.locator('#overview-coverage').textContent(), /缺 1 \/ 2 天/);
      assert.match(await page.locator('#kpis').innerText(), /—/);
      assert.match(await page.locator('#weekly-ranks').textContent({timeout:1000}), /排名数据不可用/);
      assert.match(await page.locator('#search-kpis').textContent(), /点击120/);
      await choose(week);
      const ranks = await page.locator('#weekly-ranks').textContent();
      for (const label of ['英国','手机','电脑','buy coins','新进','coins ps5','掉出','SEO 负责人','上周份额不可得','基于各自当天有效样本，非同一词集','上周有效样本','本周有效样本','失败率 0.00%']) assert.ok(ranks.includes(label),label);
      assert.deepEqual(await rows(), ['2026-11-16$100.00¥10.00', '2026-11-17$200.00¥20.00', '2026-11-18$300.00¥30.00']);
    }
    await choose(reference);
    assert.match(await page.locator('#weekly-ranks').textContent(), /排名数据不可用/);
    assert.deepEqual(errors, []);
    console.log('PASS: overlapping periods preserve selected nulls, zero and negative values across repeated switches');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
