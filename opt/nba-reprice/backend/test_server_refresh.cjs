'use strict';

const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, 'server.js'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));
const orderRows = [21764, 21766, 21768].map(aid =>
  `<tr data-id="${aid}"><td>26-12-08 12:00:00</td><td title="1306 ▶${aid}">Platform</td><td>10</td><td>0</td><td>0.2</td></tr>`
).join('');

function fixture() {
  const connections = [];
  const requests = [];
  const deadlines = new Set();
  let handler;
  const forbidden = () => { throw new Error('Actual side effect forbidden'); };

  function transportRequest(url, options, respond) {
    const req = new EventEmitter();
    req.end = body => requests.push({
      url, options, body, req,
      headers(statusCode = 200, headers = {}) {
        const response = Object.assign(new EventEmitter(), { statusCode, headers });
        respond(response);
        return response;
      },
      reply(text, statusCode, headers) {
        const response = this.headers(statusCode, headers);
        response.emit('data', Buffer.from(text));
        response.emit('end');
        req.emit('close');
      },
    });
    req.destroy = error => {
      req.emit('error', error);
      req.emit('close');
    };
    return req;
  }

  const modules = {
    http: { createServer: fn => { handler = fn; return { listen: forbidden }; }, request: transportRequest },
    https: { request: transportRequest },
    net: {
      createConnection(socketPath) {
        assert.equal(socketPath, '/run/fs-order-session/session.sock');
        const stream = new EventEmitter();
        stream.setEncoding = encoding => assert.equal(encoding, 'utf8');
        stream.setTimeout = (ms, callback) => {
          assert.equal(ms, 20000);
          stream.on('timeout', callback);
        };
        stream.write = message => assert.equal(message, 'cookies\n');
        stream.destroy = () => stream.emit('close');
        connections.push(stream);
        return stream;
      },
    },
    child_process: { execFile: forbidden },
    fs: { existsSync: () => false },
    path,
    url: require('node:url'),
    os: { homedir: () => path.parse(__dirname).root },
    crypto: require('node:crypto'),
    './api_security': require('./api_security'),
  };
  const context = vm.createContext({
    require(name) {
      assert(Object.hasOwn(modules, name), name);
      return modules[name];
    },
    process: { env: { OPERATORS: '{"offline-demo":"viewer"}' } },
    __dirname,
    module: {},
    console: { error() {}, log() {} },
    URL,
    Buffer,
    setTimeout(callback, ms) {
      assert.equal(ms, 20000);
      deadlines.add(callback);
      return callback;
    },
    clearTimeout(callback) { deadlines.delete(callback); },
  });
  vm.runInContext(source, context);

  return {
    connections, requests, deadlines, context,
    async get(url) {
      const req = { method: 'GET', url, headers: { 'x-access-token': 'offline-demo' } };
      const result = {};
      await handler(req, {
        setHeader() {},
        writeHead(status) { result.status = status; },
        end(body) { result.body = JSON.parse(body); },
      });
      return result;
    },
    replyWithSession() {
      const stream = connections.at(-1);
      stream.emit('connect');
      stream.emit('data', JSON.stringify({
        ready: true,
        cookies: [{ domain: '.order.p2pah.cn', name: 'test_session', value: 'offline==' }],
      }) + '\n');
    },
  };
}

test('concurrent Order reads share the session and fetch, then release the flight', async () => {
  const f = fixture();
  const first = f.get('/api/read');
  const second = f.get('/api/read');
  assert.equal(f.connections.length, 1);
  f.replyWithSession();
  await tick();
  assert.equal(f.requests.length, 1);
  assert.equal(f.requests[0].options.timeout, 20000);
  assert.equal(f.requests[0].options.headers.Cookie, 'test_session=offline==');
  f.requests[0].reply(orderRows);
  const [a, b] = await Promise.all([first, second]);
  assert.equal(a.status, 200);
  assert.deepEqual(a.body.platforms.map(p => p.area), ['PS', 'Xbox', 'PC']);
  assert.deepEqual(a, b);
  assert.equal(f.deadlines.size, 0);

  const stalled = [f.get('/api/read'), f.get('/api/read')];
  assert.equal(f.connections.length, 2);
  f.connections[1].emit('timeout');
  assert.deepEqual((await Promise.all(stalled)).map(r => r.status), [500, 500]);
  assert.equal(f.deadlines.size, 0);

  const retry = f.get('/api/read');
  assert.equal(f.connections.length, 3);
  f.replyWithSession();
  await tick();
  f.requests[1].reply(orderRows);
  assert.equal((await retry).status, 200);
  assert.equal(f.deadlines.size, 0);
});

test('HTTP and HTTPS destroy stalled requests and reject interrupted responses', async () => {
  const f = fixture();
  const request = vm.runInContext('requestBuffer', f.context);
  const beforeConnect = request(new URL('http://offline.invalid'), { method: 'GET' });
  assert.equal(f.requests[0].options.timeout, 20000);
  f.deadlines.values().next().value();
  await assert.rejects(beforeConnect, /UPSTREAM_TIMEOUT/);
  assert.equal(f.deadlines.size, 0);

  const stalled = request(new URL('https://offline.invalid'), { method: 'GET' });
  assert.equal(f.requests[1].options.timeout, 20000);
  f.requests[1].req.emit('timeout');
  await assert.rejects(stalled, /UPSTREAM_TIMEOUT/);

  const interrupted = request(new URL('https://offline.invalid'), { method: 'GET' });
  const response = f.requests[2].headers();
  response.emit('error', new Error('socket closed mid-response'));
  f.requests[2].req.emit('close');
  await assert.rejects(interrupted, /socket closed mid-response/);
  assert.equal(f.deadlines.size, 0);
});

test('current and competitor refreshes share work independently', async () => {
  const f = fixture();
  let currentReads = 0;
  let competitorReads = 0;
  f.context.readCurrent = async () => { currentReads++; return ['current']; };
  f.context.readMarket = async () => { competitorReads++; return { sites: {} }; };
  vm.runInContext('readMmoexpPrices = readCurrent; readCompetitors = readMarket;', f.context);
  const [a, b, c, d] = await Promise.all([
    f.get('/api/current'), f.get('/api/current'), f.get('/api/competitors'), f.get('/api/competitors'),
  ]);
  assert.equal(currentReads, 1);
  assert.equal(competitorReads, 1);
  assert.deepEqual(a.body.platforms, ['current']);
  assert.deepEqual(c.body.sites, {});
  assert.equal(a.status, 200);
  assert.equal(c.status, 200);
  assert.deepEqual(c, d);
  assert.deepEqual(a.body.platforms, b.body.platforms);
});
