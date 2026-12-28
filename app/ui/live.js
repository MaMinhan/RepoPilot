const el=id=>document.getElementById(id);
const routeNames=['initial_review','supplemental_search','analysis_revision','final_review'];
let selected=new URLSearchParams(location.search).get('run')||localStorage.getItem('repilot-run')||'';
const reportStages = [['retrieve','准备证据'],['generate','模型生成报告'],['validate','校验引用'],['saved','保存报告']];
function paintReportProgress(run){
 const stage=run.events.filter(e=>e.kind==='report_stage').at(-1)?.name;
 const index=run.original?3:reportStages.findIndex(([id])=>id===stage);
 const container=el('reportProgress');
 container.hidden=index<0;
 if(index<0)return;
 const running=!run.original&&!run.error;
 container.innerHTML='<ol class="report-steps">'+reportStages.map(([,label],i)=>{
   const done=i<index||Boolean(run.original);
   return '<li class="'+(done?'done':i===index?'active':'')+'">'+(done?'✓ ':'')+label+'</li>';
 }).join('')+'</ol>'+(running?'<progress aria-label="'+reportStages[index][1]+'"></progress>':'');
}
let current,liveTab=0,liveNode=0,lastPaint='';
async function api(path='', options={}){
 const r=await fetch('/api/v1/workbench'+path,options);
 if(!r.ok){const e=await r.json();throw Error(e.detail||r.status)}
 return r.json();
}
function choose(key){
 selected=key; current=null;lastPaint='';liveTab=0;liveNode=0;
 localStorage.setItem('repilot-run',key);history.replaceState(null,'',key?'?run='+encodeURIComponent(key):location.pathname);
 el('live').hidden=!key;el('sample').hidden=!!key;el('historyList').value=key;
 el('rawInput').hidden=true;el('reportProgress').hidden=true;
 if(key)fetch('/api/v1/tasks/'+encodeURIComponent(key)+'/input').then(async res=>{
   if(!res.ok)return;
   const source=await res.json();
   if(selected!==key)return;
   el('rawLines').textContent=source.lines.map((line,i)=>(i+1)+'  '+line).join('\n');
   el('rawInput').hidden=false;
 }).catch(()=>{});
 if(key){el('activity').replaceChildren();el('output').hidden=true;el('progress').textContent='读取任务…';refresh()}
 else document.querySelector('header a').hidden=false;
 if(!key)document.querySelector('header a').href='https://github.com/encode/httpx/issues/3782';
}
function paint(){
 const d=current,r=d.result,events=d.events.slice(d.events.findLastIndex(e=>e.kind==='attempt')+1),n=events.filter(x=>x.kind==='node'),calls=events.filter(x=>x.kind==='tool');
 paintReportProgress(d);
 const targets=new Set([...(r?.before.missing_citations||[]), ...(r?.before.reviews||[]).filter(x=>x.support!=='supported'||x.overstates_certainty).map(x=>x.citation.field)]);
 el('taskName').textContent=d.title || new URL(d.url).pathname.slice(1).replace('/issues/',' #');
 document.querySelector('header a').hidden=!d.url;document.querySelector('header a').href=d.url;
 el('progress').textContent=[d.phase, r?({unchanged:'初审通过',needs_review:'仍需复核',revised:'复核通过'})[r.status]:nodes[routeNames.indexOf(n.at(-1)?.name)],d.error].filter(Boolean).join(' · ');
 el('activity').innerHTML='<div class="stats">'+[[n.length,'LangGraph 节点'],[calls.length,'图运行 MCP 调用'],[r?.retrieved_chunks.length??'—','补检命中片段'],[r?targets.size:'—','后续定向修订']].map(([v,k])=>'<div class="stat"><strong>'+v+'</strong>'+k+'</div>').join('')+'</div><nav>'+tabs.map((t,i)=>'<button data-view="'+i+'" aria-pressed="'+(liveTab===i)+'">'+t+'</button>').join('')+'</nav>';
 let html='';
 if(liveTab===0){
 const found=calls.filter(c=>c.node===routeNames[liveNode]);
 html='<h2>LangGraph 执行轨迹</h2><div class="flow">'+routeNames.map((name,i)=>'<button data-step="'+i+'" aria-pressed="'+(i===liveNode)+'">'+(i+1)+' · '+nodes[i]+'<small>'+name+'</small><small>'+(n.some(x=>x.name===name)?'已进入':r?'已跳过':d.error?'未执行':'待执行')+'</small></button>').join('')+'</div><h3>'+nodes[liveNode]+' · '+(n.some(x=>x.name===routeNames[liveNode])?found.length+' 次 MCP 调用':d.error?'未执行':r?'已跳过':'尚未执行')+'</h3>'+found.map(c=>'<details><summary>'+esc(c.name)+' '+esc(c.arguments.evidence_id||'')+'</summary><pre>'+esc(JSON.stringify(c.arguments,null,2))+'</pre></details>').join('');
 }else if(liveTab===3){
 const report=r?.report||d.original;
 if(report)html='<div class="bar"><h2>分析报告</h2>'+(d.review_required&&d.review?.decision!=='approve'?'':'<a href="/ui/report-print.html?run='+encodeURIComponent(d.id)+'" target="_blank" rel="noopener">保存为 PDF</a>')+'</div>'+renderReportSections(report)+
 '<details><summary>原始报告</summary>'+renderReportSections(d.original)+'</details>';
 }else if(r){
 const final=r.after||r.before;
 html='<h2>'+tabs[liveTab]+'</h2>'+final.reviews.filter(x=>liveTab===2||targets.has(x.citation.field)).map(x=>{
 const old=r.before.reviews.filter(y=>y.citation.field===x.citation.field);
 return '<details><summary>'+esc(field(x.citation.field))+verdict(x)+'</summary>'+(liveTab===1?'<div class="cols"><div>'+(old.map(y=>review(y,'初审')).join('')||'<p>原稿缺少有效引用</p>')+'</div>'+review(x,'复核')+'</div>':review(x,'上下文核验')+'<p>已读取邻行：'+esc(x.context_lines.join(', '))+'</p>')+'</details>'
 }).join('')+((final.missing_citations||[]).length?
 '<p>缺少有效引文：'+esc(final.missing_citations.map(field).join('、'))+'</p>':'')+(liveTab===1&&!targets.size?'<p>没有需要定向修订的判断。</p>':'');
 }
 if(liveTab===0){
   const decisions=events.filter(x=>x.kind==='supervisor');
   const labels={verified:'核验通过',limit:'达到轮次上限',no_progress:'报告无变化',retrieve:'补充检索并修订'};
   if(decisions.length)html+='<h3>调度记录</h3><ol>'+decisions.map(x=>'<li>'+(x.round?'第 '+x.round+' 轮':'初审')+' · '+esc(labels[x.decision]||x.decision)+' · '+x.targets.length+' 个待处理字段</li>').join('')+'</ol>';
 }
 if(d.review)html+='<h3>人工审核 · '+esc(d.phase)+'</h3><p>'+esc(d.review.reason)+'</p><small>'+esc(d.review.decided_at)+' UTC</small>';
 if(d.phase==='等待人工审核'){
   if(liveTab===3)html+='<h3>人工审核</h3><p>'+(r.status==='needs_review'?'仍有证据不足或语气过强的判断，请核对引文。':'请核对原稿、修订和证据。')+'决定提交后不可更改。</p><textarea id="reviewReason" required maxlength="2000" placeholder="填写审核依据" aria-label="审核依据"></textarea><p><button data-review="approve">通过报告</button> <button data-review="reject">驳回报告</button></p>';
   else html+='<button data-view="3">查看报告并审核</button>';
 }
 if(d.error&&d.original)html+='<p><button id="retryRun">从已保存报告重新核验</button></p>';
 const cut=d.events.findLastIndex(e=>e.kind==='attempt');
 if(liveTab===0&&cut>=0)html+='<details><summary>前次运行事件</summary><pre>'+esc(JSON.stringify(d.events.slice(0,cut),null,2))+'</pre></details>';
 el('output').hidden=false;el('output').innerHTML=html||'<p>此阶段尚无已保存的结果。</p>';
}
el('live').onclick=e=>{const b=e.target.closest('button');if(!b)return;if(b.id==='example'){choose('');return}if(b.dataset.view!==undefined)liveTab=Number(b.dataset.view);else if(b.dataset.step!==undefined)liveNode=Number(b.dataset.step);else return;if(current)paint()};
async function refresh(){
 const key=selected;
 try{
 const list=await api();el('historyList').innerHTML='<option value="">#3782 · 已保存示例</option>'+list.map(x=>'<option value="'+esc(x.id)+'">'+esc((x.title||new URL(x.url).pathname.slice(1))+' · '+x.phase+' · '+x.created)+'</option>').join('');
 el('historyList').value=selected;if(!key||key!==selected)return;
 const entry=list.find(x=>x.id===key);
 if(current?.id===key && (current.result||current.error) && current.phase===entry?.phase)return;
 const d=await api('/'+encodeURIComponent(key));if(key!==selected)return;
 const version=[key,d.phase,d.events.length,!!d.original,!!d.result].join('/');
 if(lastPaint!==version){if(d.original&&d.error&&!current?.error)liveTab=3;if(current?.events.filter(x=>x.kind==='node').length!==d.events.filter(x=>x.kind==='node').length)liveNode=Math.max(0,routeNames.indexOf(d.events.filter(x=>x.kind==='node').at(-1)?.name));current=d;lastPaint=version;paint()}
 }catch(e){if(key===selected)el('progress').textContent='历史读取失败 · '+e.message}
}
el('output').addEventListener('click',async e=>{if(e.target.id!=='retryRun')return;e.target.disabled=true;try{await api('/'+selected+'/retry',{method:'POST'});await refresh()}catch(err){alert(err.message);e.target.disabled=false}});
el('historyList').onchange=e=>choose(e.target.value);
async function refreshKbStats(){
 try{const s=await fetch('/api/v1/knowledge/stats').then(r=>r.json());el('kbStats').textContent='文档数 '+s.documents+' · 分块数 '+s.chunks;}catch{el('kbStats').textContent='读取失败';}
}
el('kbSyncForm').onsubmit=async e=>{
 e.preventDefault();
 el('kbSyncBtn').disabled=true;el('kbMsg').textContent='同步中…';
 const fd=new FormData(el('kbSyncForm'));
 try{
  const r=await fetch('/api/v1/knowledge/sync',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({package:fd.get('package').trim(),version:fd.get('version').trim(),documents:[{title:(fd.get('title')||'').trim()||null,source_type:'doc',source_url:fd.get('source_url').trim(),content:fd.get('content').trim()}]})});
  if(!r.ok){const err=await r.json();throw Error(err.detail||r.status)}
  const res=await r.json();
  el('kbMsg').textContent='已同步 '+res.package+' '+res.version+'（'+res.documents_indexed+' 篇文档）';
  el('kbSyncForm').reset();
  await refreshKbStats();
 }catch(err){el('kbMsg').textContent='同步失败：'+err.message}finally{el('kbSyncBtn').disabled=false}
};
el('launch').onsubmit=async e=>{e.preventDefault();el('start').disabled=true;try{
 const {id}=await api('',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries([...new FormData(el('launch'))].map(([k,v])=>[k,v.trim()]).filter(([,v])=>v)))});choose(id);refreshKbStats();
 }catch(err){alert('创建任务失败 · '+err.message)}finally{el('start').disabled=false}};
refreshKbStats();choose(selected);async function poll(){await refresh();setTimeout(poll,1500)}poll();

el('output').addEventListener('click', async e=>{
 const decision=e.target.dataset.review;
 if(!decision)return;
 const reason=el('reviewReason').value.trim();
 if(!reason){el('reviewReason').focus();return}
 const key=selected;
 if(!confirm(decision==='approve'?'确认通过此报告？':'确认驳回此报告？'))return;
 try{
   await api('/'+encodeURIComponent(key)+'/review',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({decision,reason})});
   await refresh();
 }catch(error){alert(error.message)}
});
