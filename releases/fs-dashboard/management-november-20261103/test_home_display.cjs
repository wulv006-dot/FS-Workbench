const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const root=__dirname,source=fs.readFileSync(path.join(root,'source/management-live.js'),'utf8');
function load(view){const box={module:{exports:{}},URLSearchParams,document:{body:{dataset:{view}}}};vm.runInNewContext(source,box);return box.module.exports;}
const home=load('overview'),game=load('game');
assert.equal(home.fmt(178119.46),'$178,119');
assert.equal(home.fmt(49501.62,'prof'),'$49,502');
assert.equal(home.fmt(-1234.56),'$-1,235');
assert.equal(home.fmt(0),'$0');assert.equal(home.fmt(null),'—');assert.equal(home.fmt(NaN),'—');
assert.equal(home.fmt(3431,'ord'),'3,431');assert.equal(home.fmt(27.83,'mar'),'27.83%');
assert.equal(game.fmt(178119.46),'$178,119.46');assert.equal(game.fmt(12.34,'aov'),'$12.34');
const progress=(period,date)=>home.monthProgress(period,new Date(date));
assert.equal(progress('2026-11','2026-10-31T16:00:00Z').percent,0);
assert.equal(progress('2026-11','2026-11-15T16:00:00Z').percent,50);
assert.equal(progress('2026-11','2026-11-30T16:00:00Z').percent,100);
assert.equal(progress('2026-11','2026-10-01T00:00:00Z').percent,0);
assert.equal(progress('2026-11','2026-12-31T00:00:00Z').percent,100);
assert.equal(progress('2028-02','2028-02-01T00:00:00Z').days,29);
assert.equal(progress('2026-11','2026-11-04T10:00:00Z').clock,'2026-11-04 18:00');
assert.equal(progress('2026-13','2026-11-04T10:00:00Z'),null);
assert.equal(home.ratio(178119.46,2000680),178119.46/2000680*100);
console.log('PASS: integer currency only on overview; raw ratios, game precision, missing values, Beijing month boundaries and leap year.');

const project=(targetRevenue,targetProfit,rev,prof)=>({targets:{rev:targetRevenue,prof:targetProfit},month:{values:{rev,prof}}});
const portfolio=[project(1000,400,200,-10),project(3000,900,300,60),project(6000,1000,500,null),project(1500,600,null,8)];
const partial=home.overviewProfit(portfolio,true);
assert.equal(partial.targetProfit,2900);
assert.equal(partial.targetMargin,2900/11500*100);
assert.equal(partial.profit,58);
assert.equal(partial.profitCount,3);
assert.equal(partial.margin,10);
assert.equal(partial.marginCount,2);
const firstDay=home.overviewProfit(portfolio,false);
assert.equal(firstDay.targetMargin,partial.targetMargin);
assert.equal(firstDay.profit,null);
assert.equal(firstDay.margin,null);
assert.equal(firstDay.profitCount,0);
assert.equal(firstDay.marginCount,0);
const zero=home.overviewProfit([project(0,0,0,0)],true);
assert.equal(zero.profit,0);
assert.equal(zero.margin,null);
assert.equal(zero.targetMargin,null);
const unknown=home.overviewProfit([project(100,null,100,null)],true);
assert.equal(unknown.targetProfit,null);
assert.equal(unknown.targetMargin,null);
assert.equal(unknown.profit,null);
assert.equal(unknown.marginCount,0);
console.log('PASS: profit targets and weighted margins; paired actuals, partial coverage, launch day, zero and unknown.');

async function archivedReview(){
 const period='2026-11',range=home.monthRange(period);
 assert.equal(range.end,'2026-11-30');
 assert.equal(home.monthRange('2028-02').end,'2028-02-29');
 assert.equal(home.monthRange('2026-00'),null);
 assert.equal(home.periodLink('game.html?game=FC27',period),'game.html?game=FC27&period=2026-11');
 assert.equal(home.periodLink('/dashboard/management/?period=2026-11',''),'/dashboard/management/');
 const config={period,overview:{games:[{profile:'FC27',name:'FC',grp:'球类',owner:'吴律',file:'game.html?game=FC27'}]},models:{FC27:{
  l1:[{id:'rev',lab:'月营收',val:100},{id:'prof',lab:'预估利润',val:null}],
  l2:[{id:'rep',lab:'复购率',sourceValue:'≥90%',val:90}]
 }}};
 const month={period:range,values:{rev:75,prof:0,rep:85},status:'partial',notes:{rep:'Admin 全站原生统计'}};
 const facts={contract:'fs-management-monthly-review-v1',targetPeriod:period,dataScope:'all-websites-v1',timezone:'Asia/Shanghai',targetVersion:'matched',period:range,
  projects:[{profile:'FC27',month}],otherGames:{period:range,status:'available',values:{rev:5}}};
 const hash=async()=>'matched';
 assert.ok(home.matchesCurrentPeriod({config,facts},period));
 assert.ok(!home.matchesCurrentPeriod({config,facts},'2026-12'));
 assert.ok(!home.matchesCurrentPeriod({config,facts:{...facts,targetPeriod:'2026-10'}},period));
 assert.ok(!home.matchesCurrentPeriod({config,facts:{...facts,period:{start:'2026-10-01'}}},period));
 assert.equal((await home.reviewBundle({config,facts},period,hash)).facts,facts);
 for(const changed of [{contract:'fs-management-daily-v2'},{targetPeriod:'2026-12'},{timezone:'UTC'},{targetVersion:'old'},{period:{...range,end:'2026-11-29'}}]){
  assert.equal((await home.reviewBundle({config,facts:{...facts,...changed}},period,hash)).facts,null);
 }
 await assert.rejects(home.reviewBundle({config:{...config,period:'2026-12'},facts},period,hash),/正式目标/);
 assert.equal((await home.reviewBundle({config},period,hash)).config,config);
 const overview=home.reviewContent(config,facts,period,null);
 assert.match(overview,/全盘完成率<strong>80\.0%/);assert.match(overview,/目标游戏完成率<strong>75\.0%/);
 assert.match(overview,/game\.html\?game=FC27&amp;period=2026-11/);
 const detail=game.reviewContent(config,facts,period,'FC27');
 for(const expected of ['一级目标','二级目标','75.0%','$0','口径待核','≥90%','85%'])assert.ok(detail.includes(expected),expected);
 assert.doesNotMatch(detail,/94\.4%/);
 const mismatch={...facts,projects:[{profile:'FC27',month:{...month,period:{start:range.start,end:'2026-11-29'}}}]};
 assert.doesNotMatch(home.reviewContent(config,mismatch,period,'FC27'),/\$75|75\.0%/);
 assert.match(home.reviewContent(config,facts,period,'UNKNOWN'),/未列入此游戏/);
 assert.match(home.reviewContent(config,{...facts,otherGames:null},period,null),/全盘完成率<strong>未评估/);
 const platform={period:range,adminGame:'',status:'partial',values:{rev:85}};
 assert.match(home.reviewContent(config,{...facts,projects:[],otherGames:null,platform},period,null),/全盘完成率<strong>85\.0%/);
 console.log('PASS: archive periods, targets, revenue including other games, comparable completion, incomplete sources and preserved drill-down links.');
}
archivedReview().catch(error=>{console.error(error);process.exitCode=1;});
