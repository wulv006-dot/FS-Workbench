import {value, brandBoard, rankLabel, landingCheck, latestRow, latestEstimate} from './model.mjs';

const devices={mobile:'移动端',desktop:'桌面端',both:'双端对比'};
const filters={device:'mobile',country:'',group:'',keyword:'',window:'30'};
const allDevices=()=>filters.device==='both'?['mobile','desktop']:[filters.device];
const signed=n=>n==null?'—':(n>0?'+':'')+value(n);
const ruleText={R1:'核心词连续掉出前十',R2:'中位名次变差',R3:'桌面命中页变了',R4:'采集失败偏多，不算掉排',R5:'当日未收到新排名'};
const groups={'coins-core':'核心词','coins-buy':'购买词','coins-cheap':'价格词','coins-platform':'平台词','points-items':'点数与商品'};
const name=g=>groups[g]??g;

// Share a successful read within this view, but never memoize a rejected request.
function shared(read) {
  let pending;
  return ()=>pending??=(read().catch(error=>{pending=null;throw error;}));
}

// All async work paints only its own still-mounted card. The ledger is live; every other read is pinned.
export function rankView(view,ui) {
  const {client,panel,scope,text,button,table,details,chart,keyValues,viewButton,render}=ui;
  const load=(kind,params)=>client.all(kind,scope,params);
  const elem=(tag,content,cls)=>text(tag,content,cls);
  const note=s=>elem('p','怎么读：'+s,'card-note');
  function box(title,how,root=panel) {
    const card=elem('section',null,'rank-card');card.append(elem('h2',title));const body=elem('div',null,'rank-body');card.append(body,note(how));root.append(card);return body;
  }
  function fill(root,read,paint) {
    root.replaceChildren(elem('p','正在读取…','muted'));
    Promise.resolve().then(read).then(rows=>{if(root.isConnected){root.replaceChildren();paint(rows);}}).catch(e=>{if(root.isConnected)root.replaceChildren(elem('p',e.message,'error'),button('重新读取',()=>fill(root,read,paint)));});
  }
  function select(root,label,options,selected,change) {
    const wrap=elem('label',label),control=elem('select');
    for(const [v,t] of options){const opt=elem('option',t);opt.value=v;control.append(opt);}control.value=selected;control.onchange=()=>change(control.value);wrap.append(control);root.append(wrap);return control;
  }
  function controls(){const row=elem('div',null,'rank-controls');panel.append(row);return row;}
  function devicePicker(row){select(row,'排名设备',Object.entries(devices),filters.device,v=>{filters.device=v;render();});}
  function countries(row,rows,draw) {
    const codes=[...new Set(rows.map(r=>r.country).filter(Boolean))].sort();
    if(!codes.length){row.append(elem('p','快照没有国家排名样本。','muted'));return;}
    if(!codes.includes(filters.country))filters.country=codes[0];
    select(row,'国家',codes.map(c=>[c,c.toUpperCase()]),filters.country,v=>{filters.country=v;filters.group='';filters.keyword='';render();});draw();
  }
  function message(root,s){root.append(elem('p',s,'muted'));}
  const available=scope==='FC27'&&(client.meta.sources?.reino==='configured'||Boolean(client.meta.rank_contract));
  if(view==='actions'){
    if(scope==='FC27'){
      const ledger=box('SEO 行动台','登记写在 FS 控制库，不会改 Reino 的词。保存后可刷新核对。');
      fill(ledger,()=>client.get('actions'),data=>actionForm(ledger,data));
      const result=box('14 天与 28 天效果','把动过的词和同国没动过的词各自的名次变化相减。负数表示进步；同国点击另列，不证明购买由这个动作带来。');
      fill(result,()=>load('action-effects'),rows=>{
        if(!rows.length)return message(result,client.meta.action_effects_status==='unavailable'?'本次评估不可用，经营快照仍可查看。':'此快照还没有到期评估。');
        if(client.meta.action_effects_status==='unavailable')message(result,'本次未能更新评估，以下沿用此前已冻结的证据。');
        const days=pair=>pair?`${pair[0]} / ${pair[1]} 天`:'—';
        result.append(elem('p',`此快照有 ${rows.length} 条评估记录。同一词在前后各 7 天都至少要有 3 天有效，两组都有可比词才给结论。`),table(['动作编号','国家','到期日','窗口','设备','处理词 / 对照词','处理组有效日（前 / 后）','对照组有效日（前 / 后）','两组变化差','同国点击变化','结论'],rows.map(r=>[r.action_id,r.country,r.days?r.source_date:'—',r.days?r.days+' 天':'—',devices[r.device]??'—',r.treated_count==null?'—':`${r.treated_count} / ${r.control_count}`,days(r.valid_days?.treated),days(r.valid_days?.control),signed(r.difference),signed(r.click_change),r.status==='unavailable'?'此行动无法评估':r.verdict??'数据不足']),'已冻结的效果评估'));
      });
      const health=box('Reino 同步健康','有效率只看已采样的两端；灰色失败和没有记录都不解释为掉排。');
      fill(health,()=>load('reino-health'),rows=>{const h=rows[0];if(!h)return message(health,'此快照没有 Reino 同步记录。');health.append(elem('p',`最近观测：${h.latest_observation??'—'}；${h.failed_words?.length??'—'} 条失败。`),keyValues([['来源状态',h.status],['上次同步',h.sync_last_run_at??'—'],['有效率',value(h.valid_rate,true)],['实际深度',value(h.min_effective_depth)+' – '+value(h.max_effective_depth)]]));if(h.failed_words?.length)health.append(details('查看失败词',table(['国家','词','设备'],h.failed_words.map(w=>[w.country,w.keyword,devices[w.device]]),'失败采样')));});
    }
    const refs=box('来源与校验','所有报表读取同一快照，CSV 可按快照编号复核。');refs.append(elem('p','经营数据和排名使用各自的源日期，不混作同一天。'),viewButton('sources','查看各来源覆盖和快照校验'),viewButton('ai','AI 设置'));
    if(scope==='FC27'){const link=elem('a','导出排名明细 CSV','action-link');link.href=client.exportURL(scope)+'&view=rank-keywords';refs.append(link);}return;
  }
  if(!available){message(panel,'此游戏或历史快照没有 Reino 排名。');panel.append(viewButton('rankings','旧版排名明细'),viewButton('timeline','游戏日程'));return;}
  const row=controls();devicePicker(row);
  if(view==='overview'){
    const link=elem('a','去 Reino 改词 ↗','action-link');link.href='https://rank.reino.gg/projects/83447aa3-e8aa-4457-bcaf-777f235eb0b3/board';link.target='_blank';link.rel='noopener noreferrer';row.append(link);
    const strip=elem('div',null,'rank-chain');panel.append(strip);
    const rank=box('排名｜能看见多少','能见度是按曝光加权的预计点击份额，越高越好。前十覆盖按有效样本计算。',strip);
    fill(rank,()=>Promise.all(allDevices().map(device=>load('rank-trends',{device,window:30}))),series=>{series.forEach((rows,i)=>{const r=rows.filter(x=>x.monitored!=null).at(-1);rank.append(elem('p',devices[allDevices()[i]]+' · '+(r?.source_date??'无观测'),'muted'),elem('strong',value(r?.visibility),'chain-value'),elem('p',`能见度；${r?.valid?`${r.top10} / ${r.valid} 个有效词进前十`:'没有有效样本'}`),chart(rows,v=>v.visibility,'近 30 天'+devices[allDevices()[i]]+'能见度','search'));});});
    const search=box('搜索｜被看见到被点击','GSC 是谷歌站长平台。这里是整个游戏的曝光和点击，不按排名设备切分。',strip);
    const visit=box('到站｜访问与购买','GA4 是站内访问统计。购买是事件次数，不等于逐笔已付款订单。',strip);
    const sales=box('成交｜金额预估','购买次数乘以同日后台客单价，得到预估美元金额，不能代替实收。',strip);
    const history=shared(()=>load('history'));
    fill(search,history,rows=>{ui.coverageStrip(rows);const r=latestRow(rows,'gsc');search.append(elem('strong',value(r?.metrics.gsc.clicks),'chain-value'),elem('p',`${value(r?.metrics.gsc.impressions)} 次展示带来这些点击。`),elem('small',r?.source_date??'暂无已发布日'),chart(rows,v=>v.metrics.gsc?.clicks,'近 30 天自然搜索点击','search'));});
    fill(visit,history,rows=>{const r=rows.at(-1);visit.append(elem('strong',value(r?.metrics.ga4?.sessions),'chain-value'),elem('p',`自然搜索会话，记录 ${value(r?.metrics.ga4?.purchase_events)} 次购买。`),elem('small',r?.source_date),chart(rows,v=>v.metrics.ga4?.sessions,'近 30 天自然搜索会话','search'));});
    fill(sales,history,rows=>{
      const targetDay=client.meta.report_date, target=rows.find(r=>r.source_date===targetDay);
      const estimate=latestEstimate(rows);
      sales.append(elem('strong',estimate?'$'+value(estimate.estimate.revenue_usd):'—','chain-value'));
      if(estimate) sales.append(elem('small',estimate.source_date));
      if(estimate?.source_date!==targetDay){
        const missing=[];
        if(target?.metrics.ga4?.purchase_events==null) missing.push('GA4 购买次数');
        if(target?.metrics.admin?.admin_customer_price_usd==null) missing.push('后台客单价');
        sales.append(elem('p',missing.length?`${targetDay} 缺少${missing.join('和')}，暂无法估算。`:`${targetDay} 暂无可用估算。`));
      }
      sales.append(chart(rows,v=>v.estimate?.revenue_usd,'近 30 天预估成交额（美元）','sales'),viewButton('orders','核对成交明细'));
    });
    const matrix=box('哪些国家和词组进了前十？','每格是一个国家、词组和设备。深色表示更多有效词进前十；灰色提示失败。选择格子可核对两端、落地页及竞品。');
    fill(matrix,()=>load('rank-matrix'),rows=>{
      const selected=rows.filter(r=>allDevices().includes(r.device));if(!selected.length)return message(matrix,'尚无国家 × 分组观测。');
      matrix.append(elem('p',`最近观测 ${selected[0].source_date}，共 ${new Set(selected.map(r=>r.country)).size} 个国家。`));
      const drill=elem('div',null,'rank-drill');drill.tabIndex=-1;
      const groupNames=[...new Set(selected.map(r=>r.group))].sort();
      for(const c of [...new Set(selected.map(r=>r.country))]){
        const band=elem('div',null,'heat-row'), grid=elem('div',null,'heat-groups');
        band.append(elem('h3',c.toUpperCase()),grid);
        for(const group of groupNames){
          const pair=elem('div',null,'heat-group');
          for(const device of allDevices()){
            const label=name(group)+' / '+devices[device];
            const r=selected.find(s=>s.country===c&&s.group===group&&s.device===device);
            if(!r){
              const missing=elem('div',null,'heat-cell heat-empty heat-placeholder');
              missing.append(elem('span',label),elem('small','缺样本'));
              pair.append(missing);
              continue;
            }
            const cell=button('',()=>{const content=elem('div');drill.replaceChildren(elem('h3',`${c.toUpperCase()} / ${name(r.group)} · 两端词表`),content);drill.focus();fill(content,()=>load('rank-keywords',{country:c,group:r.group}),words=>keywordDetail(content,words));},'heat-cell '+(r.failed?'heat-failed':!r.valid?'heat-empty':r.top10/r.valid>=.5?'heat-high':r.top10?'heat-mid':'heat-low'));
            cell.append(elem('span',label),elem('strong',r.valid?`前十 ${r.top10} 词`:'无有效样本'),elem('small',`最佳 ${r.best_rank==null?'—':'#'+r.best_rank}，前十较上周 ${r.week_comparable_top10?`${signed(r.week_change.top10)}（${r.week_comparable_top10} 个可比词）`:'样本不足'}`));
            if(r.failed)cell.append(elem('small',`${r.failed} 条失败`));
            pair.append(cell);
          }
          grid.append(pair);
        }
        matrix.append(band);
      }
      matrix.append(drill);
      const countries=elem('div');
      const disclosure=details('核对各国能见度与前 3 / 10 / 20 覆盖',countries);
      disclosure.ontoggle=()=>{
        if(!disclosure.open||countries.hasChildNodes()) return;
        fill(countries,()=>load('rank-overview'),rs=>countries.append(table(['国家','设备','有效 / 监控','能见度','较上周','前 3','前 10','前 20'],rs.filter(r=>allDevices().includes(r.device)).map(r=>[r.country.toUpperCase(),devices[r.device],`${r.valid} / ${r.monitored}`,value(r.visibility),signed(r.week_change?.visibility),r.valid?r.top3:'—',r.valid?r.top10:'—',r.valid?r.top20:'—']),'各国排名概览')));
      };
      matrix.append(disclosure);
    });
    const alerts=box('今天先查什么？','先查掉出前十和落地页变化。同步迟到和采集失败是数据提醒，不是掉排。');
    fill(alerts,()=>load('alerts'),rows=>{const a=rows.filter(r=>!r.device||allDevices().includes(r.device));if(!a.length)return message(alerts,'本快照在所选设备没有触发提醒。');alerts.append(elem('p',`有 ${a.length} 条待核对。`),table(['提醒','国家 / 词组','词','设备','证据日期','之前 → 之后','找谁核实'],a.map(r=>[r.rule+' '+ruleText[r.rule],[r.country,r.group].filter(Boolean).join(' / '),r.keyword,devices[r.device],r.evidence_dates?.join(' / '),`${r.before??'—'} → ${r.after??'—'}`,r.owner]),'快照告警'));});return;
  }
  const area=elem('div');panel.append(area);
  fill(area,()=>load('rank-matrix'),matrix=>countries(row,matrix,()=>{
    if(view==='competition'){
      for(const d of allDevices()){
        const board=box(devices[d]+'｜品牌份额','在同国同端，把各品牌在前 3 或前 10 内的加权点击机会换算成占比。横条越长，份额越大。',area);
        const emerging=box(devices[d]+'｜新冒头竞品','表外域名在过去七天没出现、这次出现才列入；不是全网新增。',area);
        const match=box(devices[d]+'｜逐词对阵','按同国整体份额选前五竞品，再逐词对比实际自然名次。未采到与不在实际深度内分开。',area);
        const brands=shared(()=>load('competitors',{country:filters.country,device:d}));
        fill(board,brands,rs=>{const cols=elem('div',null,'brand-columns');for(const [key,label] of [['share_top3','前 3'],['share_top10','前 10']]){const list=elem('div');list.append(elem('h3',label));const sorted=brandBoard(rs,key);if(!sorted.length)message(list,'没有可比份额。');for(const b of sorted){const line=elem('div',null,'share-row'),bar=elem('progress');bar.max=100;bar.value=b[key];bar.setAttribute('aria-label',b.brand+' '+label+'份额');line.append(elem('span',b.brand),bar,elem('strong',value(b[key])+'%'));list.append(line);}cols.append(list);}board.append(cols);});
        fill(emerging,brands,rs=>{const items=rs.filter(r=>r.emerging);message(emerging,items.length?items.map(r=>r.brand+' '+value(r.share)+'%').join('、'):'本次没有新冒头域名。');});
        fill(match,()=>Promise.all([brands(),load('rank-keywords',{country:filters.country,device:d})]),([rs,words])=>{const top=brandBoard(rs.filter(r=>r.brand!=='MMOEXP'),'share').slice(0,5);match.append(table(['词','MMOEXP',...top.map(b=>b.brand)],words.map(w=>[w.keyword,rankLabel(w),...top.map(b=>w.state!=='valid'?rankLabel(w):w.competitors.find(c=>c.brand===b.brand)?.rank??'深度内未见')]),'逐词对阵'));});
      }
    }else{
      const gs=[...new Set(matrix.filter(r=>r.country===filters.country).map(r=>r.group))];if(!gs.includes(filters.group))filters.group='';
      select(row,'词组',[['','全部'],...gs.map(g=>[g,name(g)])],filters.group,v=>{filters.group=v;filters.keyword='';render();});
      const label=elem('label','精确关键词'),input=elem('input');input.value=filters.keyword;input.placeholder='全部监控词';label.append(input);row.append(label,button('应用词筛选',()=>{filters.keyword=input.value.trim();render();}));
      select(row,'时间窗口',[['30','近 30 天'],['90','近 90 天']],filters.window,v=>{filters.window=v;render();});
      const params={country:filters.country,window:filters.window,...(filters.group?{group:filters.group}:{}),...(filters.keyword?{keyword:filters.keyword}:{})};
      const calendar=load('calendar').catch(()=>null);
      for(const d of allDevices()){
        const trend=box(devices[d]+'｜排名与同国搜索','上图能见度越高越好。下图的点击与曝光使用同一数量刻度，两图共用源日日期轴；断线是缺数据，不是零。',area);
        fill(trend,()=>Promise.all([load('rank-trends',{...params,device:d}),calendar]),([rs,cal])=>{if(!rs.length)return message(trend,'没有已发布的趋势窗口。');const events=(cal??[]).filter(e=>e.event_date&&e.event_date<=rs.at(-1).source_date&&(e.event_end_date??e.event_date)>=rs[0].source_date);let last=rs.filter(r=>r.visibility!=null).at(-1);trend.append(elem('p',last?`最近可比日 ${last.source_date}：能见度 ${value(last.visibility)}。`:'本窗口没有有效排名。'));
          trend.append(elem('h3','排名能见度'),chart(rs,r=>r.visibility,'排名能见度','search',events),elem('h3','同国 GSC 点击和曝光'),chart(rs,r=>r.clicks,'同国点击和曝光','search',events,r=>r.impressions));
          message(trend,cal==null?'日程暂不可用。':events.length?events.map(e=>e.event_date+' '+e.title).join('；'):'此窗口没有已定日期的游戏事件。');trend.append(viewButton('timeline','完整游戏日程'),details('按日核对图中数字',table(['源日','能见度','同国点击','同国曝光'],rs.map(r=>[r.source_date,value(r.visibility),value(r.clicks),value(r.impressions)]),'共享日期轴')));
        });
      }
    }
  }));

  function keywordDetail(root,words){
    const pairs=new Map();for(const w of words){if(!pairs.has(w.keyword_id))pairs.set(w.keyword_id,{});pairs.get(w.keyword_id)[w.device]=w;}
    function rivals(w){return w?.state==='valid'?[...(w.competitors??[])].sort((a,b)=>a.rank-b.rank).slice(0,3).map(c=>c.brand+' #'+c.rank).join('、')||'深度内未见':rankLabel(w);}
    root.append(table(['词','移动','桌面','移动前三竞品','桌面前三竞品','桌面落地页','与主金币页对比'],[...pairs.values()].map(({mobile:m,desktop:d})=>[(m??d).keyword,rankLabel(m),rankLabel(d),rivals(m),rivals(d),d?.url_kind==='exact'?d.url:d?.url_kind==='breadcrumb'?'仅面包屑':d?.url_kind==='root_only'?'仅根域名':'—',landingCheck(d)]),'两端实际自然名次'));
  }
  function actionForm(root,data){
    if(data.rows.length)root.append(table(['编号','日期','国家','词 / 组','页面','动作','备注','负责人'],data.rows.map(a=>[a.id,a.date,a.country,a.keyword||a.group,a.page,a.action_type,a.note,a.owner]),'已登记动作（实时）'));else message(root,'还没有登记动作。');
    if(!data.can_manage){message(root,'当前为只读权限，不能登记。');return;}
    const form=elem('form',null,'rank-form');const fields={};
    for(const [k,t,type,max] of [['date','动作日期','date',10],['country','国家代码','text',2],['group','词组（与词二选一）','text',160],['keyword','关键词（与组二选一）','text',160],['page','页面','text',1024],['action_type','动作类型','text',120],['owner','负责人','text',128],['note','备注','text',2000]]){const label=elem('label',t),input=elem('input');fields[k]=input;input.type=type;input.maxLength=max;input.required=!['group','keyword','note'].includes(k);label.append(input);form.append(label);}
    fields.country.pattern='[A-Za-z]{2}';fields.date.value=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());const save=elem('button','登记动作');save.type='submit';const reply=elem('p');reply.setAttribute('role','status');form.append(save,reply);root.append(form);
    form.onsubmit=async e=>{e.preventDefault();if(save.disabled)return;const action=Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value.trim()]));if(Boolean(action.group)===Boolean(action.keyword)){reply.textContent='请只填写词组或关键词其中一个。';return;}save.disabled=true;
      try{
        const receipt=await client.get('actions',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,expected_revision:data.revision})});
        fill(root,()=>client.get('actions'),fresh=>{
          if(receipt.revision!==data.revision+1 || !receipt.row?.id || !Number.isInteger(fresh.revision) || fresh.revision<receipt.revision ||
             !fresh.rows.some(r=>r.id===receipt.row.id&&r.revision===receipt.revision))throw Error('未核对到本次登记，请重新读取，不要重复提交。');
          actionForm(root,fresh);message(root,'登记成功，已从控制库读回。');
        });
      }
      catch(err){reply.textContent=err.message+'。请先重新读取并核对原动作，不要重复登记。';form.append(button('重新读取行动记录',()=>fill(root,()=>client.get('actions'),fresh=>actionForm(root,fresh))));}
    };
  }
}
