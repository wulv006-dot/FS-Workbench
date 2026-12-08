'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'static/app.js'),'utf8');

function setup(fetch){
 const elements=new Map(),events={},timers=new Map(),alerts=[];
 const element=id=>{
  if(!elements.has(id))elements.set(id,{style:{},value:'',addEventListener(){},writes:0,
   set innerHTML(value){this.html=value;this.writes++;}
  });
  return elements.get(id);
 };
 const document={hidden:true,getElementById:element,
  addEventListener:(name,fn)=>{events[name]=fn;},
  querySelectorAll:selector=>selector==='#cates input:checked'?[{value:'category'}]:[]};
 let seq=0;
 vm.runInNewContext(source,{document,fetch,AbortController,
  localStorage:{getItem:()=>''},
  alert:message=>alerts.push(message),
  setTimeout:(fn,ms)=>{timers.set(++seq,{fn,ms});return seq;},
  clearTimeout:id=>timers.delete(id)});
 return {element,alerts,timers,visible(value){document.hidden=!value;events.visibilitychange();}};
}

const tick=()=>new Promise(resolve=>setImmediate(resolve));
const response=(status,etag,body)=>({status,ok:status===200,
 headers:{get:()=>etag},json:async()=>body});

test('polling pauses, resumes without overlap, and preserves DOM on 304',async()=>{
 const requests=[];
 const ui=setup((url,opts)=>new Promise(resolve=>requests.push({url,opts,resolve})));
 assert.equal(requests.length,0);
 ui.visible(true);
 ui.visible(true);
 assert.equal(requests.length,1);
 requests[0].resolve(response(200,'"one"',{ok:true,active:[{id:'a',status:'running'}],history:[]}));
 await tick();
 const immediate=[...ui.timers.values()][0];
 assert.equal(immediate.ms,0);
 immediate.fn();
 assert.equal(requests[1].opts.headers['If-None-Match'],'"one"');
 requests[1].resolve(response(304,'"one"'));
 await tick();
 assert.equal(ui.element('taskRows').writes,1);
 const activePoll=[...ui.timers.values()][0];
 assert.equal(activePoll.ms,2000);
 activePoll.fn();
 requests[2].resolve(response(200,'"two"',{ok:true,active:[],history:[]}));
 await tick();
 assert.equal([...ui.timers.values()][0].ms,30000);
 assert.equal(ui.element('taskRows').writes,2);
 ui.visible(false);
 assert.equal(ui.timers.size,0);
 ui.visible(true);
 assert.equal(requests.length,4);
 ui.visible(false);
 assert.equal(requests[3].opts.signal.aborted,true);
 requests[3].resolve(response(200,'"ignored"',{ok:true,active:[],history:[]}));
 await tick();
 assert.equal(ui.element('taskRows').writes,2);
 assert.equal(ui.timers.size,0);
});

test('HTML upstream errors and rejected fetches restore both action buttons',async()=>{
 let failWithNetwork=false;
 const ui=setup(async()=>{
  if(failWithNetwork)throw Error('network error');
  return {ok:false,status:502,json:async()=>{throw SyntaxError('HTML response');}};
 });
 ui.element('url').value='https://www.iggm.com/example';
 const discover=ui.element('btnDiscover'),start=ui.element('btnStart');
 for(const network of [false,true]){
  failWithNetwork=network;
  await discover.onclick();
  await start.onclick();
  assert.equal(discover.disabled,false);
  assert.equal(discover.textContent,'解析品类');
  assert.equal(start.disabled,false);
  assert.match(ui.alerts.at(-1),network?/网络/:/HTTP 502/);
 }
});
