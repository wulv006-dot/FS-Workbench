const {test} = require('node:test');
const assert = require('node:assert/strict');
const {homeSalesRanking, homeMonthGoal, homeDailyPoints} = require('../modules/native/home-motion-games');
const {overviewProfit} = require('../../releases/fs-dashboard/management-november-20261103/source/management-live');

test('ranking uses the native platform window and retains unknown and negative residuals', () => {
  const project = (profile, rev) => ({profile, name:profile, last7:{values:{rev}}});
  const projects = [project('A', 13.10), project('B', 0.20)];
  const rank = total => homeSalesRanking(projects, {last7:{values:{rev:total}}}, 'last7');
  assert.equal(rank(20)[2].value, 6.7);
  assert.equal(rank(20)[1].share, 1);
  assert.equal(rank(10)[2].value, null);
  assert.equal(rank(0)[0].share, null);
  projects.push(project('C', null));
  assert.equal(rank(20)[2].value, null);
  assert.equal(rank(20)[3].value, null);
});

test('goal uses stored progress per project and a covered subtotal for the management overview', () => {
  const rows = [-7.5, 20, null].map(prof => ({targets:{prof:100}, month:{values:{prof}},
    completion:{prof:-7.49}, gapPoints:{prof:-36.52}}));
  const period = {observed:9};
  const goal = homeMonthGoal(rows, rows[0], false, period);
  assert.deepEqual([goal.actual, goal.percent, goal.gap], [-7.5,-7.49,-36.52]);
  const all = homeMonthGoal(rows, null, true, period);
  assert.deepEqual([all.actual, all.target, all.coverage], [12.5,300,'2/3 款']);
  const management = overviewProfit(rows, true);
  assert.deepEqual([all.actual, all.target], [management.profit, management.targetProfit]);
  assert.equal(all.coverage, management.profitCount + '/' + rows.length + ' 款');
  assert.equal(homeMonthGoal(rows, null, true, {observed:0}).actual, null);
});

test('daily USD points retain losses, zero and gaps for the selected payment dates', () => {
  const scope = {daily:['01','03','04','09'].map((d,i) => ({d:'2026-12-'+d,prof:[10,-5,0,null][i]}))};
  const points = range => homeDailyPoints(scope, range, '2026-12-09', '2026-12-03');
  assert.deepEqual(points('week').map(p=>p.value), [-5,0,null]);
  assert.deepEqual(points('yesterday'), [{date:'2026-12-09', value:null}]);
});
