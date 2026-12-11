const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright');

const dashboard = '/dashboard/game-monitor/';
const entries = [dashboard, dashboard + 'index.html', dashboard + 'operations.html'];
const fixture = new URL('https://game-radar-54300.app.workbuddy.host/新游数据.html?sharecode=TEST').href;
const artifacts = process.argv[2];

async function verify() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'game-radar-browser-'));
  let server, browser;
  try {
    const file = path.join(temp, 'operations.html');
    const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
    execFileSync(python, ['-B', path.join(__dirname, '../build.py'), '--output', file], {
      env: {...process.env, FS_GAME_RADAR_URL: fixture},
    });
    const candidate = fs.readFileSync(file);
    server = http.createServer((req, res) => {
      const pathname = new URL(req.url, 'http://localhost').pathname;
      if (!entries.includes(pathname)) {
        res.writeHead(404).end();
        return;
      }
      res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'}).end(candidate);
    });
    await new Promise((resolve, reject) => {
      server.once('error', reject);
      server.listen(0, '127.0.0.1', resolve);
    });
    const origin = 'http://127.0.0.1:' + server.address().port;
    browser = await chromium.launch({headless: true});
    const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
    const unexpected = [];
    const referrers = [];
    const errors = [];
    await context.route('**/*', route => {
      const request = route.request();
      if (request.url() === fixture) {
        referrers.push(request.headers().referer);
        return route.fulfill({contentType: 'text/html', body: '<main>Radar fixture</main>'});
      }
      const url = new URL(request.url());
      if (url.origin === origin && entries.includes(url.pathname)) return route.continue();
      unexpected.push(url.origin + url.pathname);
      return route.abort();
    });
    const page = await context.newPage();
    page.on('pageerror', error => errors.push(error.message));
    const radar = page.frameLocator('#radar-content').getByText('Radar fixture', {exact: true});
    const bookmarks = [
      ['', ''],
      ['index.html', '?view=fs#game=poe2&tab=calendar&watch=1&history=1&layout=month&month=2024-02'],
      ['operations.html', '?view=fs'],
      ['operations.html', '#query'],
      ['operations.html', '#game=missing&tab=unknown'],
      ['', '?view=radar#query=FC27'],
      ['index.html', '?view=fs&sharecode=OTHER#query=old'],
    ];
    for (const [entry, bookmark] of bookmarks) {
      await page.goto(origin + dashboard + entry + bookmark);
      await radar.waitFor();
      assert.equal(await page.locator('iframe').count(), 1);
      assert.equal(await page.getByRole('link', {name: '工作台', exact: true}).getAttribute('href'), '/dashboard/');
      assert.equal(await page.getByRole('link', {name: 'FS 情报', exact: true}).count(), 0);
      assert.equal(await page.title(), '游戏资讯雷达 | FS 工作台');
    }
    await page.goBack();
    await radar.waitFor();
    await page.goForward();
    await radar.waitFor();
    await page.reload();
    await radar.waitFor();
    const frame = page.locator('#radar-content');
    assert.equal(await frame.getAttribute('src'), fixture);
    assert.equal(await frame.getAttribute('title'), '游戏资讯雷达');
    assert.equal(await frame.getAttribute('referrerpolicy'), 'no-referrer');
    assert.deepEqual((await frame.getAttribute('sandbox')).split(' ').sort(),
      ['allow-downloads', 'allow-popups', 'allow-popups-to-escape-sandbox', 'allow-same-origin', 'allow-scripts']);
    const source = page.getByRole('link', {name: '打开原页'});
    assert.equal(await source.getAttribute('href'), fixture);
    assert.equal(await source.getAttribute('target'), '_blank');
    assert.deepEqual((await source.getAttribute('rel')).split(' ').sort(), ['noopener', 'noreferrer']);
    const popupPromise = context.waitForEvent('page');
    await source.click();
    const popup = await popupPromise;
    await popup.getByText('Radar fixture').waitFor();
    assert.equal(popup.url(), fixture);
    assert.equal(await popup.evaluate(() => window.opener === null), true);
    await popup.close();
    assert.ok(referrers.length >= 2);
    assert.ok(referrers.every(value => value === undefined));
    if (artifacts) fs.mkdirSync(artifacts, {recursive: true});
    for (const [name, width, height, theme] of [
      ['desktop', 1440, 1000, 'light'], ['dark', 1440, 1000, 'dark'], ['mobile', 390, 844, 'light'],
      ['narrow', 320, 640, 'light'],
    ]) {
      await page.setViewportSize({width, height});
      await page.goto(origin + dashboard + '?view=fs&theme=' + theme);
      await radar.waitFor();
      assert.equal(await page.locator('html').getAttribute('data-fs-theme'), theme);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const bounds = await frame.boundingBox();
      assert.equal(bounds.width, width);
      assert.ok(bounds.height > height * 0.75);
      if (artifacts && name !== 'narrow') {
        await page.screenshot({path: path.join(artifacts, 'operations-' + name + '.png')});
      }
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(unexpected, []);
    const result = {entryPaths: entries.length, bookmarks: bookmarks.length, layouts: 4, unexpectedRequests: 0};
    if (artifacts) fs.writeFileSync(path.join(artifacts, 'browser-verification.json'), JSON.stringify(result));
    console.log(JSON.stringify(result));
  } finally {
    if (browser) await browser.close();
    if (server?.listening) await new Promise(resolve => server.close(resolve));
    fs.rmSync(temp, {recursive: true, force: true});
  }
}

verify().catch(error => { console.error(error); process.exitCode = 1; });
