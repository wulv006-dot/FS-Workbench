import{randomUUID,createHash}from'node:crypto';
export const APP_ID='1569187808864763924';
export const POLICY_URL='https://mmoexp-club-bot-policy.workspace-584227.chatgpt.site/';
const DAY=86400000;
export function retainedClaims(store,now=Date.now()){return{claims:(store?.claims||[]).filter(r=>{const at=Date.parse(r.createdAt||'');return Number.isFinite(at)&&now-at<30*DAY-3600000&&at<=now;})};}
export function removeClaimUser(store,user){return{claims:(store?.claims||[]).filter(r=>String(r.userKey||'').split(':')[1]!==user)};}
export function removePickUser(store,user){for(const p of Object.values(store||{}))if(p?.votes)delete p.votes[user];return store;}
export function pruneUsage(db,now=Date.now()){db.exec('BEGIN IMMEDIATE');try{db.prepare('DELETE FROM users WHERE at<?').run(now-7*DAY);db.prepare('DELETE FROM claims WHERE at<?').run(now-7*DAY);db.prepare("DELETE FROM quota WHERE (k LIKE 'minute:%' AND k!=?) OR (k NOT LIKE 'minute:%' AND substr(k,1,10)<?)").run('minute:'+Math.floor(now/60000),new Date(now-7*DAY).toISOString().slice(0,10));db.exec('COMMIT');}catch(e){db.exec('ROLLBACK');throw e;}}
export function deleteUsageUser(db,user){const hash=createHash('sha256').update(user).digest('hex');db.exec('BEGIN IMMEDIATE');try{db.prepare('DELETE FROM users WHERE id=?').run(hash);db.prepare('DELETE FROM quota WHERE k LIKE ?').run('%:'+hash);db.prepare('DELETE FROM claims WHERE owner=?').run(hash);db.exec('COMMIT');}catch(e){db.exec('ROLLBACK');throw e;}}
export function usageSnapshotExcludesUser(snapshot,user){const hash=createHash('sha256').update(user).digest('hex');if(!Array.isArray(snapshot?.tables))return false;for(const t of snapshot.tables){if(!['users','quota','claims'].includes(t.name))continue;if(!Array.isArray(t.columns)||!Array.isArray(t.rows))return false;const key=t.name==='quota'?'k':t.name==='claims'?'owner':'id',index=t.columns.indexOf(key);if(index<0)return false;for(const row of t.rows)if(t.name==='quota'?String(row[index]).endsWith(':'+hash):row[index]===hash)return false;}return true;}
export function createUserQueue(){const q=new Map();const run=async(user,fn)=>{const previous=q.get(user)||Promise.resolve();const task=previous.then(fn,fn);q.set(user,task);try{return await task;}finally{if(q.get(user)===task)q.delete(user);}};run.busy=user=>q.has(user);return run;}
export function createPrivacyHandler({erase,clock=Date.now}={}){
 const pending=new Map();
 const handle=async function(i){
  const command=i.isChatInputCommand?.()?i.commandName:null;
  if(command==='privacy'){
   await i.reply({content:'🏈Club · Privacy\nApplication ID '+APP_ID+'\n'+POLICY_URL+'\n\nWe count joins and departures in MMOEXP Official Club. A date-specific account hash deduplicates joins and same-day exits. We reconcile the previous day with the member list and check recent moderation logs for possible voluntary exits. We keep hashes for today and yesterday (Beijing time). Pending reviews may keep the affected hash longer, up to the 30-day retention limit. We keep daily totals for 30 days. /privacy-delete clears your local link while aggregate counts remain.\n\nUse /privacy-delete to request deletion of your local data held by this app. This does not automatically delete Discord messages, roles, other bots, external AI provider copies or MMOEXP transaction records. Contact https://www.mmoexp.com/Contact.html for related external requests.',flags:64,allowedMentions:{parse:[]}});return true;
  }
  for(const[k,v]of pending)if(v.expires<=clock())pending.delete(k);
  if(command==='privacy-delete'){
   const id=randomUUID();pending.set(id,{user:i.user.id,guild:i.guildId,expires:clock()+600000});
   await i.reply({content:'Delete your local 🏈Club records for this application across its servers? This removes local quota/cooldown records, coupon-claim linkage, match votes, test-verification state and related in-memory state. Existing website coupons, Discord roles/messages, provider-held copies and other bots are outside this local operation. New actions can create new records. Confirm within 10 minutes.',components:[{type:1,components:[{type:2,style:4,label:'Delete my local Club data',custom_id:'clubprivacy:delete:'+id}]}],flags:64,allowedMentions:{parse:[]}});return true;
  }
  if(i.customId?.startsWith('clubprivacy:delete:')){
   const id=i.customId.slice('clubprivacy:delete:'.length),request=pending.get(id);
   if(!request||request.user!==i.user.id||request.guild!==i.guildId){await i.reply({content:'This confirmation is invalid or expired. Start /privacy-delete again.',flags:64});return true;}
   pending.delete(id);await i.deferReply({flags:64});
   try{const result=await erase(i.user.id);if(result?.verified!==true)throw Error('Unverified deletion');for(const[k,v]of pending)if(v.user===i.user.id)pending.delete(k);await i.editReply({content:'Your local 🏈Club data deletion was verified for the stated scope. External provider data, website entitlements and Discord-native records were not deleted. For those records contact official support and name Application ID '+APP_ID+'.',components:[],allowedMentions:{parse:[]}});}catch{await i.editReply({content:'Deletion is incomplete. Request reference '+id+'. Please contact https://www.mmoexp.com/Contact.html and identify 🏈Club ('+APP_ID+'). We have not confirmed complete deletion.',components:[],allowedMentions:{parse:[]}});}return true;
  }
  return false;
 };
 handle.prune=()=>{for(const[k,v]of pending)if(v.expires<=clock())pending.delete(k);};
 return handle;
}
