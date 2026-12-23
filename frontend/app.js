const el = id => document.getElementById(id);
function node(tag, text, cls) {
  const item = document.createElement(tag);
  item.textContent = text;
  if (cls) item.className = cls;
  return item;
}
async function api(path, payload) {
  const res = await fetch(window.API_ORIGIN + '/api/' + path, payload && {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
  });
  const result = await res.json();
  if (!res.ok) throw Error(typeof result.detail === 'string' ? result.detail : result.error || 'Check your search and try again.');
  return result;
}
const short = name => name.split('.').slice(-2).join('.');
function shortcut(name) {
  const button = node('button', short(name));
  button.type = 'button';
  button.title = name;
  button.onclick = () => {
    if (el('submit').disabled) return;
    el('question').value = name;
    el('form').requestSubmit();
  };
  return button;
}
function showCode(row) {
  el('file').textContent = row.path + ' · L' + row.start + '–' + row.end;
  el('code').replaceChildren();
  const lines = row.body.replace(/\n$/, '').split('\n');
  const offset = lines.length - (row.end-row.start+1);
  lines.forEach((line, i) => {
    const div = node('span', '', 'line');
    div.append(node('span', i < offset ? '·' : row.start+i-offset, 'number'));
    for (const part of line.split(/(#.*|"[^"]*"|'[^']*'|\b(?:class|def|return|async|await|yield|from|import|if|else|elif|try|except|raise|pass|for|in|with|as|not|and|or|None|True|False)\b)/g).entries()) {
      const [index, token] = part;
      div.append(node('span', token, !(index%2) ? '' : token.startsWith('#') ? 'comment' : /^["']/.test(token) ? 'lit' : 'kw'));
    }
    el('code').append(div);
  });
  el('code').scrollTop = 0;
  el('copy').textContent = 'Copy';
  el('copy').onclick = async () => {
    try { await navigator.clipboard.writeText(row.body); el('copy').textContent = 'Copied'; }
    catch { el('copy').textContent = 'Select code manually'; }
  };
}
function display(data) {
  el('answer').hidden = !data.answer;
  el('answer').textContent = data.answer || '';
  el('hits').textContent = data.evidence.length;
  el('list').replaceChildren();
  data.evidence.forEach((row,i) => {
    const item = node('button','','hit');
    item.append(node('strong', short(row.symbol)),node('span',row.path+' · '+row.start+'–'+row.end));
    row.via.forEach(tag => item.append(node('em',tag)));
    item.onclick = () => {
      document.querySelector('.selected')?.classList.remove('selected');
      item.classList.add('selected');
      showCode(row);
      const edges = data.edges.filter(e => [e.src,e.dst].includes(row.symbol));
      el('count').textContent = edges.length;
      el('links').replaceChildren();
      for (const edge of edges) {
        const link = node('div','','edge');
        link.append(shortcut(edge.src), node('span',edge.kind+' →'), shortcut(edge.dst),node('i',edge.confidence === 'RESOLVED_STATIC' ? 'Static' : 'Heuristic'));
        el('links').append(link);
      }
      if (!edges.length) el('links').append(node('div','No connected symbols in this view.', 'edge'));
    };
    el('list').append(item);
    if (!i) item.click();
  });
  el('results').hidden = !data.evidence.length;
  el('list').scrollTop = 0;
}
let budget;
el('form').onsubmit = async event => {
  event.preventDefault();
  const start = performance.now();
  el('submit').disabled = true;
  el('message').textContent = 'Searching the index…';
  try {
    const data = await api('search',{question:el('question').value,rerank:el('rank').checked,generate:el('ai').checked});
    const tokens = data.evidence.reduce((n,r)=>n+r.tokens,0);
    el('message').textContent = tokens ? Math.round(performance.now()-start)+' ms   ·   '+tokens+' / '+budget+' evidence tokens' : 'No matches. Try a different symbol.';
    display(data);
  } catch (e) {
    el('message').textContent = e.message;
    el('results').hidden = el('answer').hidden = true;
  } finally { el('submit').disabled = false; }
};
el('ai').onchange = () => {
  el('rank').checked = el('rank').disabled = el('ai').checked;
};
const startupNotice = setTimeout(() => {
  el('message').textContent = 'The search server is waking up. This can take a minute…';
}, 2500);
api('index').then(index => {
  clearTimeout(startupNotice);
  el('message').textContent = '';
  budget = index.budget;
  el('repo').textContent = index.repo || 'No index';
  el('mode').textContent = index.dense ? 'Hybrid search' : 'Lexical search';
  el('aiLabel').hidden = !index.generation;
  for (const key of ['files','chunks','edges']) {
    const stat = node('div', key);
    stat.prepend(node('b',index[key].toLocaleString()));
    el('stats').append(stat);
  }
  for (const name of index.suggestions.slice(0,3)) el('ideas').append(shortcut(name));
  if (!index.files) el('message').textContent = 'Index a Python repository with the ingestion CLI to start.';
  else el('ideas').firstChild?.click();
}).catch(() => {
  clearTimeout(startupNotice);
  el('repo').textContent = 'Offline';
  const retry = node('button', 'Retry');
  retry.onclick = () => location.reload();
  el('message').replaceChildren('Could not reach the search server. ', retry);
});
