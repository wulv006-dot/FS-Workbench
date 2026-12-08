'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
class Store {
 constructor(file,keyFile,{progressDelay=3000,onProgressError=console.error}={}){
  this.file=file;this.key=fs.readFileSync(keyFile);if(this.key.length!==32)throw Error('Invalid data key');
  fs.mkdirSync(path.dirname(file),{recursive:true,mode:0o700});
  this.data=fs.existsSync(file)?this.read():{v:1,campaigns:{},settings:{},audit:[]};
  this.revision=0;
  this.durableRevision=0;
  this.progressDirty=false;
  this.progressTimer=null;
  this.progressWrite=null;
  this.progressDelay=progressDelay;
  this.onProgressError=onProgressError;
 }
 read(){const b=fs.readFileSync(this.file);if(b.subarray(0,4).toString()!=='LL01')throw Error('Encrypted state required');
  const d=crypto.createDecipheriv('aes-256-gcm',this.key,b.subarray(4,16));d.setAuthTag(b.subarray(16,32));
  return JSON.parse(Buffer.concat([d.update(b.subarray(32)),d.final()]).toString('utf8'));}
 encrypt(next){const iv=crypto.randomBytes(12),c=crypto.createCipheriv('aes-256-gcm',this.key,iv);
  const cipher=Buffer.concat([c.update(JSON.stringify(next),'utf8'),c.final()]);
  return Buffer.concat([Buffer.from('LL01'),iv,c.getAuthTag(),cipher]);
 }
 save(next){
  const temp=this.file+'.tmp';let fd;
  try{
   fd=fs.openSync(temp,'w',0o600);fs.writeFileSync(fd,this.encrypt(next));fs.fsyncSync(fd);
   fs.closeSync(fd);fd=undefined;fs.renameSync(temp,this.file);
   this.data=next;
   this.durableRevision=++this.revision;
   this.progressDirty=false;
   clearTimeout(this.progressTimer);
   this.progressTimer=null;
  }
  finally{if(fd!==undefined)fs.closeSync(fd);}
 }
 // The synchronous transaction includes all pending chat progress in its snapshot.
 update(fn){const next=structuredClone(this.data);const result=fn(next);this.save(next);return result;}
 recordProgress(fn){
  if(!fn(this.data))return;
  this.revision++;
  this.progressDirty=true;
  this.scheduleProgress();
 }
 scheduleProgress(){
  if(!this.progressDirty||this.progressTimer||this.progressWrite)return;
  this.progressTimer=setTimeout(()=>{
   this.progressTimer=null;
   this.flushProgress().catch(this.onProgressError);
  },this.progressDelay).unref();
 }
 flushProgress(){
  if(this.progressWrite)return this.progressWrite;
  if(!this.progressDirty)return Promise.resolve();
  clearTimeout(this.progressTimer);
  this.progressTimer=null;
  this.progressWrite=this.writeProgress().finally(()=>{
   this.progressWrite=null;
   this.scheduleProgress();
  });
  return this.progressWrite;
 }
 async writeProgress(){
  const revision=this.revision,bytes=this.encrypt(this.data),temp=this.file+'.progress.tmp';
  const fd=await fs.promises.open(temp,'w',0o600);
  try{await fd.writeFile(bytes);await fd.sync();}
  finally{await fd.close();}
  // Publish atomically in this turn so a newer synchronous transaction always wins.
  if(revision>this.durableRevision){
   fs.renameSync(temp,this.file);
   this.durableRevision=revision;
   this.progressDirty=this.revision!==revision;
  }else{
   await fs.promises.unlink(temp);
  }
 }
 flushProgressSync(){if(this.progressDirty)this.save(this.data);}
 audit(action,id){this.update(s=>{s.audit.push({at:Date.now(),action,id});s.audit=s.audit.filter(x=>x.at>Date.now()-7*86400000);});}
}
module.exports={Store};
