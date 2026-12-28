(() => {
 const form = document.querySelector('#mcpHostForm');
 const text = document.querySelector('#mcpHostText');
 const send = document.querySelector('#mcpHostSend');
 const reset = document.querySelector('#mcpHostReset');
 const status = document.querySelector('#mcpHostStatus');
 const result = document.querySelector('#mcpHostResult');
 let session = localStorage.getItem('repilot-mcp-session');

 async function request(path, body) {
  const response = await fetch('/api/v1/mcp-host/sessions' + path, body === undefined ? {} : {
   method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) {
   if (response.status === 404) clearSession();
   throw Error(typeof data.detail === 'string' ? data.detail : '请求失败');
  }
  return data;
 }

 function clearSession() {
  session = null;
  localStorage.removeItem('repilot-mcp-session');
  status.textContent = '';
  result.replaceChildren();
 }

 function render({turn, result: output}) {
  if (!turn) return;
  status.textContent = '第 ' + turn + ' 轮 · ' + (output.intent === 'compare' ? '报错对比' : '诊断线索');
  const comparison = output.comparison;
  result.innerHTML = '<p>异常：' + esc(output.errors.join('、') || '待补充') +
    ' · 版本：' + esc(output.versions.join('、') || '待补充') + '</p>' +
    output.questions.map(question => '<p>' + esc(question) + '</p>').join('') +
    (comparison ? '<p>新增：' + esc(comparison.new.join('、') || '无') +
      ' · 本轮未再提及：' + esc(comparison.resolved_in_input.join('、') || '无') +
      ' · 重复：' + esc(comparison.repeated.join('、') || '无') + '</p>' : '') +
    '<details><summary>MCP 调用记录</summary><pre>' +
    esc(JSON.stringify(output.tool_calls, null, 2)) + '</pre></details>';
 }

 reset.onclick = clearSession;
 form.onsubmit = async event => {
  event.preventDefault();
  send.disabled = reset.disabled = true;
  status.textContent = '正在运行 MCP 工具…';
  try {
   if (!session) {
    session = (await request('', {})).id;
    localStorage.setItem('repilot-mcp-session', session);
   }
   render(await request('/' + encodeURIComponent(session) + '/turns', {text: text.value.trim()}));
  } catch (error) {
   status.textContent = error.message;
  } finally {
   send.disabled = reset.disabled = false;
  }
 };
 if (session) {
  const saved = session;
  request('/' + encodeURIComponent(saved)).then(data => {
   if (session === saved && !send.disabled) render(data);
  }).catch(error => {
   if (session === saved) status.textContent = error.message;
  });
 }
})();
