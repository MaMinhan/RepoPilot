const casePicker = document.querySelector('#errorCase');
const discoveryButton = document.querySelector('#findDocs');
const docMessage = document.querySelector('#docMessage');
const docReview = document.querySelector('#docReview');
const diagnosis = document.querySelector('#launch');
let currentProposal = null;
let questionContext = '';

async function docApi(path, body) {
 const response = await fetch('/api/v1/' + path, body === undefined ? {} : {
  method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
 });
 const data = await response.json();
 if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '请求失败');
 return data;
}

docApi('error-cases').then(cases => {
 for (const entry of cases) casePicker.add(new Option(entry.title, entry.id));
 casePicker.onchange = () => {
  questionContext = '';
  const entry = cases.find(item => item.id === casePicker.value);
  document.querySelector('#caseDetails').innerHTML = entry ?
    '<details><summary>查看实际报错和复现方式</summary><pre>'+esc(entry.error)+'\n\n'+esc(entry.reproduction)+'</pre></details>' : '';
  if (!entry) return;
  for (const field of ['description','package','version']) diagnosis.elements[field].value = entry[field];
 };
}).catch(error => docMessage.textContent = error.message);

discoveryButton.onclick = async () => {
 const data = new FormData(diagnosis);
 const query = {error:[data.get('description'),data.get('stack_trace'),questionContext].filter(Boolean).join('\n').slice(0,16000),
                package:data.get('package').trim(),version:data.get('version').trim()};
 if (!query.error.trim()) {
  docMessage.textContent = '请填写报错。';
  return;
 }
 discoveryButton.disabled = true;
 docReview.replaceChildren();
 currentProposal = null;
 docMessage.textContent = '正在读取官方文档…';
 try {
  currentProposal = await docApi('document-reviews',query);
  if (!currentProposal.id) {
   docMessage.textContent = currentProposal.question || '暂时没有找到相关的官方文档。';
   if (currentProposal.question) {
    docReview.innerHTML = '<label>补充信息 <input id="docAnswer" maxlength="1000"></label> <button type="button" data-decision="answer">继续搜索</button>';
   }
   return;
  }
  docMessage.textContent = '请审阅候选文档，再决定是否加入知识库。';
  docReview.innerHTML = '<ul class="document-candidates">' + currentProposal.documents.map(doc =>
   '<li><label><input type="checkbox" value="'+doc.index+'" aria-label="选择导入 '+esc(doc.title)+'"></label> <a href="'+esc(doc.url)+'" target="_blank" rel="noreferrer">'+esc(doc.title)+' ↗</a><span>'+esc(doc.reason)+'</span></li>'
  ).join('') + '</ul><button type="button" data-decision="approve">确认导入所选</button> <button type="button" data-decision="reject">拒绝全部</button>';
 } catch (error) {
  docMessage.textContent = error.message;
 } finally {
  discoveryButton.disabled = false;
 }
};

docReview.onclick = async event => {
 const decision = event.target.dataset.decision;
 if (!decision || !currentProposal) return;
 if (decision === 'answer') {
  const answer = docReview.querySelector('#docAnswer').value.trim();
  if (!answer) return;
  questionContext += '\n' + currentProposal.question + '\n用户补充：' + answer;
  await discoveryButton.onclick();
  return;
 }
 const selected = decision === 'approve' ?
  [...docReview.querySelectorAll('input:checked')].map(input => Number(input.value)) : [];
 if (decision === 'approve' && !selected.length) {
  docMessage.textContent = '请至少选择一篇文档。';
  return;
 }
 discoveryButton.disabled = true;
 const buttons = [...docReview.querySelectorAll('button')];
 buttons.forEach(button => button.disabled = true);
 try {
  const result = await docApi('document-reviews/'+currentProposal.id+'/decision',{selected});
  docMessage.textContent = result.imported ? '已导入 '+result.imported+' 篇文档，可以发起分析。' : '已拒绝全部候选文档。';
  docReview.replaceChildren();
  currentProposal = null;
  await refreshKbStats();
 } catch (error) {
  docMessage.textContent = error.message;
  buttons.forEach(button => button.disabled = false);
 } finally {
  discoveryButton.disabled = false;
 }
};
