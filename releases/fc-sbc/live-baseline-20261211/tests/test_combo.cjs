// Run with node --test. No network, Admin login, or writes.
const test = require('node:test');
const assert = require('node:assert/strict');
const {plan, defaults} = require('../source/combo_rules.js');
const tiers = {PS:{100:'3.98',200:'7.96',300:'11.94'}, XBOX:{100:'4.26',200:'8.52',300:'12.78'}, PC:{100:'4.45',200:'8.90',300:'13.35'}};
const row=(sid,p)=>({sid,mid:100+Number(sid),title:'SBC '+sid, prices:{PS:p,XBOX:'1.8614',PC:'1.87310'}});
const data={site:266,tiers,rows:[row('1','2.10451'),row('2','1.99999'),row('3','4'),row('4','2')]};

test('live trial quantity survives opening a fresh preview after an Admin price move',()=>{
  const d={...data,rows:[{...row('1','1.2'),trial_k:100}]};
  assert.equal(plan(d,defaults()).combos[0].k,100);
  assert.equal(plan(d,{...defaults(),overrides:{'1':300}}).combos[0].k,300);
});

test('short storefront title retains the actual pick condition',()=>{
  const testRow={...row('3','1.94'),title:'Pick (1 of 2)(Repeatable:3;1-day Refresh)',combo_name:'Pick (1 of 2)'};
  const v=plan({...data,rows:[testRow]},defaults());
  assert.equal(v.combos[0].title,'[SBC + 200K Coins] Pick (1 of 2)');
  assert.doesNotMatch(v.combos[0].description,/Repeatable/);
});

test('PS price, raw prices, exact breakpoints and three display groups',()=>{
  const v=plan(data,defaults());
  assert.deepEqual(v.rows.map(r=>r.k),[100,200,0,100]);
  assert.deepEqual(v.shop.map(x=>x.sid),['1','2','4','3','1','2','4']);
  assert.equal(v.shop[0].title,'[SBC + 100K Coins] SBC 1');
  assert.deepEqual(v.shop[0].totals,{PS:'6.08',XBOX:'6.12',PC:'6.32'});
  assert.equal(v.shop[6].title,'SBC 4');
  assert.match(v.shop[1].description,/200,000 FC 27 Coins per bundle/);
});

test('PS decides visibility, exact $1 keeps the ordinary version even with a different PC price',()=>{
  const sample={...data,rows:['0.99999','1','1.99999','2','4'].map((PS,i)=>({...row(String(i),PS),prices:{PS,XBOX:'1.60',PC:'5.20'}}))};
  const v=plan(sample,defaults());
  assert.deepEqual(v.rows.map(x=>x.k),[200,200,200,100,0]);
  assert.deepEqual(v.shop.filter(x=>!x.combo).map(x=>x.sid),['4','1','2','3']);
  assert.equal(v.combos[0].totals.PC,'14.10');
});

test('same issue locks, next issue resets, global edits spare manual choices',()=>{
  const policy=defaults(), {anchors}=plan(data,policy);
  policy.overrides={'1':300,'3':0};
  policy.bands[0].k=100;
  const changed={...data,rows:[...data.rows.map(x=>({...x,prices:{...x.prices,PC:'6'}})),{...row('9','5'),mid:101}]};
  const result=plan(changed,policy,anchors);
  assert.deepEqual(result.rows.map(x=>x.k),[300,100,0,100,0]);
  assert.equal(result.rows[1].totals.PC,'10.45');
  assert.equal(result.rows[4].manual,false);
});
test('unavailable sources excluded, never invent prices or extra offers',()=>{
  const v=plan({...data,tiers:{...tiers,PC:{100:'4.45'}},rows:[...data.rows,{issue:'停售'}]},defaults());
  assert.equal(v.combos.length,2);
  assert.match(v.rows[1].issue,/实价/);
  assert.equal(v.shop.length,6);
  assert.throws(()=>plan({...data,site:1},defaults()));
  assert.throws(()=>plan(data,{...defaults(),bands:[{below:'3',k:100},{below:'2',k:200}]}));
  assert.throws(()=>plan(data,{...defaults(),factor:'0'}));
});
test('round only final amount, display savings only against actual separate prices',()=>{
  const sample={...data,rows:[{...row('1','2.105'),prices:{PS:'2.1',XBOX:'2',PC:'2.105'}}]};
  const normal=plan(sample,defaults()).combos[0];
  assert.equal(normal.totals.PC,'6.56');
  assert.equal(normal.savings.PC,0);
  const offer=plan(sample,{...defaults(),service:'0.8',factor:'0.9'}).combos[0];
  assert.equal(offer.totals.PC,'5.52');
  assert.equal(offer.savings.PC,15);
});
