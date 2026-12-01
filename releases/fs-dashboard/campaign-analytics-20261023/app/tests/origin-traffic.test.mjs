import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {gzipSync} from 'node:zlib';
import {makeOriginTraffic,originRange} from '../analytics/origin-traffic.mjs';

const clock=Date.parse('2026-10-30T12:00:00Z');
const params=(from='2026-10-30',to=from)=>new URLSearchParams({activity:'mmoexp-seasonal',from,to});
const line=(time='30/Oct/2026:08:00:00 +0800',url='/events/seasonal/index.html',method='GET',status=200,ua='Fixture browser')=>`192.0.2.7 - - [${time}] "${method} ${url} HTTP/1.1" ${status} 321 "https://www.mmoexp.com/" "${ua}" "198.51.100.2"\n`;
const anchor=line('30/Oct/2026:07:59:59 +0800','/health');
function fixture(t,body='',options={}){const dir=fs.mkdtempSync(path.join(os.tmpdir(),'origin-traffic-')),logPath=path.join(dir,'access.log');fs.writeFileSync(logPath,body);t.after(()=>{assert.equal(path.dirname(path.resolve(dir)),path.resolve(os.tmpdir()));assert(path.basename(dir).startsWith('origin-traffic-'));fs.rmSync(dir,{recursive:true,force:true});});return {dir,logPath,query:makeOriginTraffic({logPath,now:()=>clock,...options})};}

test('only document GET200; UTC dates, exclusions, repeated refreshes and no identity/query export',async t=>{
 const same=line('30/Oct/2026:08:00:02 +0800');
 const f=fixture(t,anchor+line()+line('30/Oct/2026:08:00:01 +0800','/events/seasonal/?secret=fixture-query')+same+same+line(undefined,undefined,'GET',200,'Googlebot')+line(undefined,'/events/seasonal/index.html?analytics_test=1')+line(undefined,'/events/seasonal/event.js')+line(undefined,'/events/api/campaign/config')+line(undefined,undefined,'HEAD')+line(undefined,undefined,'POST')+line(undefined,undefined,'GET',499)+line(undefined,'/events/seasonal/index.html/utm_source=bad'));
 const r=await f.query(params());assert.equal(r.status,'available');assert.equal(r.pageRequests,4);assert.equal(r.successfulRequests,6);assert.equal(r.excludedRequests,2);assert.equal(r.estimatedVisitors,null);assert.equal(r.daily[0].date,'2026-10-30');assert.equal(r.daily[0].requests,4);
 assert(!/192\.0\.2|198\.51\.100|fixture-query|Fixture browser|access\.log/.test(JSON.stringify(r)));
});
test('FC paths form one group with isolated seasonal cache and compatible page aliases',async t=>{
 const f=fixture(t,anchor+line()+line(undefined,'/events/Player-Trio.html')+line(undefined,'/events/Weekly-Scout.html')+line(undefined,'/events/Sbc-Companions.html')+line(undefined,'/events/Sbc-Companions.html?analytics_test=1'));
 assert.equal((await f.query(params())).pageRequests,1);
 for(const activity of ['fc27-season2','fc27-trio','fc27-weekly','fc27-sbc']){const p=params();p.set('activity',activity);const r=await f.query(p);assert.equal(r.pageRequests,3);assert.equal(r.excludedRequests,1);}
});
test('a genuine zero is distinct from empty, missing, malformed, unsafe or oversized logs',async t=>{
 const zero=fixture(t,anchor+line(undefined,'/health'));assert.equal((await zero.query(params())).pageRequests,0);
 for(const body of ['',anchor+'not a complete log format\n']){const f=fixture(t,body);const r=await f.query(params());assert.equal(r.pageRequests,null);assert.notEqual(r.status,'available');}
 const limited=fixture(t,anchor+line(),{maxFileBytes:10});assert.equal((await limited.query(params())).reason,'LOG_READ_LIMIT');
 const absent=fixture(t);fs.unlinkSync(absent.logPath);assert.equal((await absent.query(params())).reason,'LOG_NOT_AVAILABLE');
 const linked=fixture(t);fs.unlinkSync(linked.logPath);fs.mkdirSync(linked.logPath+'.real');fs.symlinkSync(linked.logPath+'.real',linked.logPath,'junction');assert.equal((await linked.query(params())).reason,'UNSAFE_LOG_FILE');
});
test('partial history never becomes a full-period zero and cached returned objects are isolated',async t=>{
 const f=fixture(t,line());const r=await f.query(params('2026-10-29','2026-10-30'));assert.equal(r.status,'partial');assert.equal(r.pageRequests,null);assert.equal(r.observedPageRequests,1);
 r.daily[0].requests=999;assert.equal((await f.query(params('2026-10-29','2026-10-30'))).daily[0].requests,1);
});
test('reads sequential gzip rotations and deduplicates hard-link and byte-identical aliases',async t=>{
 for(const alias of ['hard-link','copy']){
  const f=fixture(t,line('30/Oct/2026:10:00:00 +0800'));
  if(alias==='hard-link')fs.linkSync(f.logPath,f.logPath+'.1');else fs.copyFileSync(f.logPath,f.logPath+'.1');
  fs.writeFileSync(f.logPath+'.2.gz',gzipSync(anchor+line('30/Oct/2026:08:01:00 +0800')));
  const r=await f.query(params());assert.equal(r.status,'available',alias);assert.equal(r.pageRequests,2,alias);
 }
});
test('overlapping snapshots, missing rotations, gzip limits and incomplete final lines stay incomplete',async t=>{
 const overlap=fixture(t,line('30/Oct/2026:10:00:00 +0800'));fs.writeFileSync(overlap.logPath+'.1',anchor+line('30/Oct/2026:10:00:01 +0800'));assert.equal((await overlap.query(params())).reason,'OVERLAPPING_LOG_SNAPSHOTS');assert.equal((await overlap.query(params())).pageRequests,null);
 const gap=fixture(t,line('30/Oct/2026:09:00:00 +0800'));fs.writeFileSync(gap.logPath+'.2',anchor);assert.equal((await gap.query(params())).reason,'LOG_ROTATION_GAP');
 const gzip=fixture(t,line('30/Oct/2026:09:00:00 +0800'),{maxBytes:600,maxFileBytes:1000});fs.writeFileSync(gzip.logPath+'.1.gz',gzipSync(anchor.repeat(20)));assert.equal((await gzip.query(params())).reason,'LOG_READ_LIMIT');
 const unfinished=fixture(t,anchor+line().trimEnd());const r=await unfinished.query(params());assert.equal(r.reason,'INCOMPLETE_LOG_LINE');assert.equal(r.pageRequests,null);
});

test('reads187 dateext raw/gzip archives in date order; gaps and mixed formats remain explicit',async t=>{
 const f=fixture(t,line('30/Oct/2026:10:00:00 +0800'));
 fs.writeFileSync(f.logPath+'-20261030',line('30/Oct/2026:09:00:00 +0800'));
 fs.writeFileSync(f.logPath+'-20261029.gz',gzipSync(anchor+line()));
 fs.writeFileSync(f.logPath+'-20260230.gz','invalid date ignored');
 const r=await f.query(params());assert.equal(r.status,'available');assert.equal(r.pageRequests,3);assert.equal(r.coverage.files,3);
 const gap=fixture(t,line('30/Oct/2026:10:00:00 +0800'));fs.writeFileSync(gap.logPath+'-20261030',line('30/Oct/2026:09:00:00 +0800'));fs.writeFileSync(gap.logPath+'-20261028.gz',gzipSync(anchor));assert.equal((await gap.query(params())).reason,'LOG_ROTATION_GAP');
 const mixed=fixture(t,line());fs.writeFileSync(mixed.logPath+'.1',anchor);fs.writeFileSync(mixed.logPath+'-20261030',anchor);assert.equal((await mixed.query(params())).reason,'LOG_ROTATION_FORMAT_MIXED');
});

test('rotation may split distinct requests in one second; copied boundary records remain ambiguous',async t=>{
 const f=fixture(t,line('30/Oct/2026:09:00:00 +0800','/events/seasonal/'));
 fs.writeFileSync(f.logPath+'.1',anchor+line('30/Oct/2026:09:00:00 +0800','/events/seasonal/index.html'));
 assert.equal((await f.query(params())).pageRequests,2);
 const health=line('30/Oct/2026:09:00:00 +0800','/health');fs.appendFileSync(f.logPath,health);fs.appendFileSync(f.logPath+'.1',health);const refresh=params();refresh.set('refresh','1');assert.equal((await f.query(refresh)).pageRequests,2,'copied health records cannot duplicate the activity metric');
 fs.appendFileSync(f.logPath+'.1',line('30/Oct/2026:09:00:00 +0800','/events/seasonal/'));
 const p=params();p.set('refresh','1');assert.equal((await f.query(p)).reason,'OVERLAPPING_LOG_SNAPSHOTS');
});
test('cache TTL and explicit refresh; inode replacement invalidates cache without double-counting',async t=>{
 let time=clock;const f=fixture(t,anchor+line(),{now:()=>time,ttlMs:600000});
 assert.equal((await f.query(params())).pageRequests,1);fs.appendFileSync(f.logPath,line());assert.equal((await f.query(params())).pageRequests,1);
 time+=600001;assert.equal((await f.query(params())).pageRequests,2);fs.appendFileSync(f.logPath,line());const force=params();force.set('refresh','1');assert.equal((await f.query(force)).pageRequests,3);
 fs.renameSync(f.logPath,f.logPath+'.1');fs.writeFileSync(f.logPath,anchor+line());assert.equal((await f.query(params())).pageRequests,1);
});
test('rejects invalid dates, future-only ranges, other activities and over31days before reading',async()=>{
 for(const p of [params('2026-02-30'),params('2026-10-31'),params('2026-09-01','2026-10-30'),new URLSearchParams({activity:'all',from:'2026-10-30',to:'2026-10-30'})])assert.throws(()=>originRange(p,clock),/INVALID_TRAFFIC_RANGE/);
});
test('concurrent UTC-day and full-period queries remain isolated; period requests sum, never IP visitors',async t=>{
 const f=fixture(t,line('29/Oct/2026:07:59:59 +0800','/health')+line('29/Oct/2026:08:10:00 +0800')+line('30/Oct/2026:08:10:00 +0800'));
 const [a,b,c]=await Promise.all([f.query(params('2026-10-29')),f.query(params('2026-10-29','2026-10-30')),f.query(params())]);
 assert.deepEqual([a.pageRequests,b.pageRequests,c.pageRequests],[1,2,1]);assert.deepEqual(b.daily.map(r=>r.requests),[1,1]);assert([a,b,c].every(r=>r.estimatedVisitors===null));
});
test('unavailable source scans are cached for5seconds, coalesced, and retried only after expiry or explicit refresh',async t=>{
 let time=clock,scans=0;const f=fixture(t,anchor+line().repeat(20),{now:()=>time,maxFileBytes:1024}),original=fsp.readdir;
 fsp.readdir=async function(dir,...args){if(path.resolve(dir)===path.resolve(f.dir))scans++;return original.call(this,dir,...args);};
 try{
  const first=await Promise.all([f.query(params()),f.query(params()),f.query(params())]);
  assert.equal(scans,1);assert(first.every(r=>r.status==='unavailable'&&r.reason==='LOG_READ_LIMIT'&&r.pageRequests===null));
  time+=4999;assert.equal((await f.query(params())).reason,'LOG_READ_LIMIT');assert.equal(scans,1);
  time++;const expired=await Promise.all([f.query(params()),f.query(params()),f.query(params())]);assert.equal(scans,2);assert(expired.every(r=>r.pageRequests===null&&r.reason==='LOG_READ_LIMIT'));
  fs.writeFileSync(f.logPath,anchor+line());assert.equal((await f.query(params())).reason,'LOG_READ_LIMIT');assert.equal(scans,2,'a repaired source still observes the short failure backoff');
  const force=params();force.set('refresh','1');assert.equal((await f.query(force)).pageRequests,1);assert.equal(scans,3);
  fs.writeFileSync(f.logPath,anchor+line().repeat(20));assert.equal((await f.query(force)).reason,'LOG_READ_LIMIT');assert.equal(scans,4);
  fs.writeFileSync(f.logPath,anchor+line());time+=5000;assert.equal((await f.query(params())).pageRequests,1);assert.equal(scans,5,'expired failure cache recovers naturally');
 }finally{fsp.readdir=original;}
});
test('known non200 Nginx invalid-request records do not hide otherwise complete GET200 coverage',async t=>{
 const invalid=status=>`192.0.2.7 - - [30/Oct/2026:08:00:03 +0800] "\\x16\\x03\\x01" ${status} 0 "-" "-" "-"\n`;
 const f=fixture(t,anchor+line()+invalid(400)+invalid(499));const r=await f.query(params());assert.equal(r.status,'available');assert.equal(r.pageRequests,1);assert.equal(r.successfulRequests,1);
 const unknownSuccess=fixture(t,anchor+line()+invalid(200));assert.equal((await unknownSuccess.query(params())).reason,'UNPARSED_LOG_ROWS');assert.equal((await unknownSuccess.query(params())).pageRequests,null);
 const invalidTime=fixture(t,anchor+line()+invalid(400).replace('30/Oct/2026','99/Oct/2026'));assert.equal((await invalidTime.query(params())).pageRequests,null);
});

test('sealed UTC days survive rotation and combine with a live day',async t=>{
 const {dir,logPath}=fixture(t,line('28/Oct/2026:23:59:59 +0000','/health')+line('29/Oct/2026:10:00:00 +0000')+line());
 const options={logPath,snapshotDir:path.join(dir,'days'),now:()=>clock};
 const history=params('2026-10-29');
 assert.equal((await makeOriginTraffic(options)(history)).pageRequests,1);
 fs.writeFileSync(logPath,line('30/Oct/2026:00:00:00 +0000')+line());
 const result=await makeOriginTraffic(options)(params('2026-10-29','2026-10-30'));
 assert.equal(result.pageRequests,3);
 assert.deepEqual(result.daily.map(r=>r.requests),[1,2]);
});

test('archive includes distinct midnight requests on both sides of a rotation',async t=>{
 const {dir,logPath}=fixture(t,line('29/Oct/2026:00:00:00 +0000','/events/seasonal/')+line());
 fs.writeFileSync(logPath+'.1',line('28/Oct/2026:23:59:59 +0000','/health')+line('29/Oct/2026:00:00:00 +0000'));
 const query=makeOriginTraffic({logPath,snapshotDir:path.join(dir,'days'),now:()=>clock});
 assert.equal((await query(params('2026-10-29'))).pageRequests,2);
});
