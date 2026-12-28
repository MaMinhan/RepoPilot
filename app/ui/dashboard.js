const {graph, revision, compare} = snapshot;
const tabs = ['执行轨迹','判断修订','上下文核验','分析报告'];
const nodes = ['初审','补充检索','分析修订','复核'];
const fields = {issue_category:'问题分类',severity:'严重度',summary:'摘要',information_sufficiency:'信息充分性',possible_causes:'可能原因',recommended_actions:'建议措施'};
const labels = {supported:'支持',partial:'部分支持',insufficient:'证据不足'};
const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function field(key){const [name,i]=key.split('.');return (fields[name]||name)+(i===undefined?'':' '+(Number(i)+1))}
function verdict(r){return '<span class="tag '+(r.support==='supported'&&!r.overstates_certainty?'':'warn')+'">'+esc(labels[r.support])+(r.overstates_certainty?' · 语气过强':'')+'</span>'}
const stats=document.querySelector('#stats'),nav=document.querySelector('#nav'),panel=document.querySelector('#panel');
stats.innerHTML=[[graph.node_trace.length,'LangGraph 节点'],[graph.tool_calls.length,'图运行 MCP 调用'],[graph.retrieved_chunks.length,'补检命中片段'],[Object.keys(revision.targets).length,'后续定向修订']].map(([n,t])=>'<div class="stat"><strong>'+n+'</strong>'+t+'</div>').join('');
let tab=0,node=0,filter='all';
function review(r,title){return '<div class="box"><b>'+title+'</b>'+verdict(r)+'<p>'+esc(r.claim)+'</p><blockquote>'+esc(r.citation.quote)+'</blockquote><a target="_blank" rel="noreferrer" href="'+esc(r.citation.source_url)+'">'+esc(r.citation.evidence_id)+' · 第 '+r.citation.line+' 行 ↗</a><p>'+esc(r.reason)+'</p></div>'}
function render(){
 nav.innerHTML=tabs.map((t,i)=>'<button aria-pressed="'+(i===tab)+'" data-tab="'+i+'">'+t+'</button>').join('');
 if(tab===0){const calls=graph.tool_calls.filter(c=>c.node===graph.node_trace[node]);panel.innerHTML='<h2>LangGraph 执行轨迹</h2><div class="flow">'+graph.node_trace.map((n,i)=>'<button data-node="'+i+'" aria-pressed="'+(node===i)+'">'+(i+1)+' · '+nodes[i]+'<small>'+esc(n)+'</small></button>').join('')+'</div><h3>'+nodes[node]+' · '+calls.length+' 次 MCP 调用</h3>'+calls.map(c=>'<details><summary><code>'+esc(c.tool)+'</code>　'+esc(c.arguments.evidence_id||"仓库混合检索")+'</summary><pre>'+esc(JSON.stringify(c.arguments,null,2))+'</pre></details>').join('')+(calls.length?'':'<p class="empty">分析 Agent 使用前一节点返回的证据生成修订稿。</p>');}
 else if(tab===1||tab===2){const revising=tab===1, left=revising?revision.before:compare.single.review,right=revising?revision.after:compare.context.review;
 panel.innerHTML='<div class="bar"><h2>'+(revising?'五项判断修订前后':'单行与上下文核验')+'</h2><select aria-label="筛选核验结果"><option value="all">全部判断</option><option value="open">仍需复核</option></select></div>'+right.reviews.filter(r=>(!revising||Object.hasOwn(revision.targets,r.citation.field))&&(filter==='all'||r.support!=='supported'||r.overstates_certainty)).map(r=>{const old=left.reviews.find(x=>x.citation.field===r.citation.field);return '<details><summary>'+esc(field(r.citation.field))+verdict(r)+'</summary><div class="cols">'+review(old,revising?'修订前':'只读单行')+review(r,revising?'修订后':'读取上下文')+'</div></details>'}).join('')+(revising?'<p class="meta">模型评级与人工复核分开记录。信息充分性虽获模型支持，但脚本及运行命令只能证明提供了复现材料，本轮未执行脚本。</p>':'');panel.querySelector('select').value=filter;}
 else{const r=revision.report;panel.innerHTML='<h2>修订稿</h2><p class="meta">模型输出 · '+esc(r.issue_category)+' / '+esc(r.severity)+'</p>'+['summary','information_sufficiency','possible_causes','recommended_actions','reply_draft'].map(k=>'<h3>'+esc(fields[k]||'回复草稿')+'</h3>'+[].concat(r[k]).map(v=>'<p>'+esc(v)+'</p>').join('')).join('');}}
nav.onclick=e=>{if(e.target.dataset.tab!==undefined){tab=Number(e.target.dataset.tab);filter='all';render()}};
panel.onclick=e=>{const b=e.target.closest('[data-node]');if(b){node=Number(b.dataset.node);render()}};
panel.onchange=e=>{filter=e.target.value;render()};render();
