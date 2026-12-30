const el = id => document.getElementById(id);
function node(tag, text, cls) {
  const item = document.createElement(tag);
  item.textContent = text;
  if (cls) item.className = cls;
  return item;
}
let active = sessionStorage.getItem('active') || '';
let revision = 0;
async function api(path, payload, key=active) {
  const headers = {};
  if (key) headers['X-Session'] = key;
  if (payload) headers['Content-Type'] = 'application/json';
  const res = await fetch(window.API_ORIGIN + '/api/' + path, {
    method:payload?'POST':'GET', headers, body:JSON.stringify(payload), cache:'no-store'
  });
  const result = await res.json().catch(()=>({detail:'Server unavailable. Retry shortly.'}));
  if (res.status===410) {
    const error = new Error('Temporary index unavailable. Analyze the repository again.');
    error.expired = true;
    throw error;
  }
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
el('form').onsubmit = async (event, retry=true) => {
  event.preventDefault();
  if (el('submit').disabled) return;
  const version = revision;
  const start = performance.now();
  el('submit').disabled = true;
  el('message').textContent = 'Searching the index…';
  try {
    const data = await api('search',{question:el('question').value,rerank:el('rank').checked,generate:el('ai').checked});
    if (version !== revision) return;
    const tokens = data.evidence.reduce((n,r)=>n+r.tokens,0);
    el('message').textContent = tokens ? Math.round(performance.now()-start)+' ms   ·   '+tokens+' / '+budget+' evidence tokens' : 'No matches. Try a different symbol.';
    display(data);
  } catch (e) {
    if (version !== revision) return;
    if (e.expired && retry && active) {
      const question=el('question').value;
      if (await recover(active)) {
        el('question').value=question;
        return el('form').onsubmit(event,false);
      }
      return;
    }
    el('message').textContent = e.message;
    el('results').hidden = el('answer').hidden = true;
  } finally { if (version === revision) el('submit').disabled = false; }
};
el('ai').onchange = () => {
  el('rank').checked = el('rank').disabled = el('ai').checked;
};
const startupNotice = setTimeout(() => {
  el('message').textContent = 'The search server is waking up. This can take a minute…';
}, 2500);
const saved = JSON.parse(sessionStorage.getItem('repos') || '{}');
const picker = el('switch');
const closeRepo = node('button','Close repo');
closeRepo.type='button';
picker.after(closeRepo);
closeRepo.onclick=async()=>{
  const key=active;
  try {
    await api('close',{},key);
    forget(key);
    if(active===key) selectRepo('');
    el('progress').textContent='Temporary index removed.';
  } catch(err) {
    if (err.expired) {
      forget(key);
      if(active===key) selectRepo('');
    }
    el('progress').textContent=err.message;
  }
};
function remember(key, name) {
  saved[key] = name;
  sessionStorage.setItem('repos',JSON.stringify(saved));
  picker.add(new Option(name,key));
}
function forget(key) {
  delete saved[key];
  sessionStorage.setItem('repos',JSON.stringify(saved));
  Array.from(picker.options).find(o=>o.value===key)?.remove();
  if (key===active) {
    sessionStorage.removeItem('active');
    picker.selectedIndex=-1;
  }
}
for (const [key,name] of Object.entries(saved)) remember(key,name);
async function recover(key) {
  const repo=saved[key]?.split(' · ')[0];
  if (!repo || el('analyze').disabled) {
    el('progress').textContent='Temporary index unavailable. Analyze the repository again.';
    el('message').textContent='';
    return false;
  }
  const question=el('question').value;
  el('url').value='https://github.com/'+repo;
  el('stats').replaceChildren();
  el('ideas').replaceChildren();
  el('results').hidden=el('answer').hidden=true;
  el('mode').textContent='Restoring…';
  el('message').textContent='Session expired. Checking saved index for '+repo+'…';
  picker.disabled=closeRepo.disabled=el('question').disabled=true;
  try {
    const restored=await analyze(null,key);
    if (restored) {
      forget(key);
      el('question').value=question;
      return true;
    }
    el('mode').textContent='Unavailable';
    el('message').textContent='Your question is saved here. Retry when the import is available.';
    return false;
  } finally {
    picker.disabled=closeRepo.disabled=el('question').disabled=false;
  }
}
async function selectRepo(key,index) {
  const version=++revision;
  sessionStorage.setItem('active',active=key);
  picker.value=key;
  closeRepo.hidden=!key;
  el('submit').disabled=true;
  el('results').hidden=el('answer').hidden=true;
  el('question').value='';
  el('ideas').replaceChildren();
  el('stats').replaceChildren();
  el('repo').textContent='Connecting…';
  el('mode').textContent='';
  try {
  index ??= await api('index');
  if (version!==revision) return;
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
  el('submit').disabled=!index.files;
  if (!index.files) el('message').textContent = 'Analyze a Python repository to start.';
  else if (!key && !el('ai').checked) el('ideas').firstChild?.click();
  } catch (err) {
  if (version!==revision) return;
  clearTimeout(startupNotice);
  if (err.expired && key) return recover(key);
  el('repo').textContent = 'Offline';
  const retry = node('button', 'Retry');
  retry.onclick = () => location.reload();
  el('message').replaceChildren(err.message+' ', retry);
  }
}
picker.onchange=()=>selectRepo(picker.value);
selectRepo(active);
// Only signed public-code vectors are retained. Session tokens stay in sessionStorage.
const cacheName='tracegraph-embeddings-v1';
function cachePath(url) {
  return '/_vectors/'+encodeURIComponent(url.toLowerCase().replace(/\/+$/,'').replace(/\.git$/,''));
}
async function importRepo(url) {
  let saved;
  try {
    const cache=await window.caches.open(cacheName);
    const hit=await cache.match(cachePath(url));
    if (hit) saved=await hit.arrayBuffer();
  } catch { /* Private browsing or unavailable storage. */ }
  if (saved) {
    el('progress').textContent='Checking GitHub for changes…';
    const response=await fetch(window.API_ORIGIN+'/api/restore?url='+encodeURIComponent(url),{
      method:'POST',body:saved,headers:{'Content-Type':'application/octet-stream'}
    });
    if (response.ok) return (await response.json()).session;
    if (response.status===429) throw Error('Import capacity is busy. Try again shortly.');
  }
  return (await api('import',{url},'')).session;
}
async function saveVectors(key,index) {
  if (!window.caches || index.reused===undefined) return;
  try {
    const cache=await window.caches.open(cacheName);
    const path=cachePath('https://github.com/'+index.repo);
    const old=await cache.match(path);
    if (old && old.headers.get('X-Commit')===index.commit && index.reused===index.chunks) return;
    const response=await fetch(window.API_ORIGIN+'/api/embeddings',{headers:{'X-Session':key}});
    if (!response.ok) return;
    await cache.put(path,new Response(await response.arrayBuffer(),{headers:{'X-Commit':index.commit}}));
    const keys=await cache.keys();
    for (const item of keys.slice(0,-4)) await cache.delete(item);
  } catch { /* Search remains available without a local cache. */ }
}
async function analyze(key,expiredKey) {
  const status=el('progress');
  el('analyze').disabled=true;
  status.textContent='Starting import…';
  try {
    if (!key) key=await importRepo(el('url').value.trim());
    sessionStorage.setItem('pending',key);
    let failures=0;
    while (true) {
      let index;
      try { index=await api('index',undefined,key); failures=0; }
      catch(err) {
        if (++failures>=3 || err.expired) throw err;
        await new Promise(resolve=>setTimeout(resolve,3000));
        continue;
      }
      if (index.status==='failed') throw Error(index.message);
      if (index.status==='ready') {
        const label=index.repo+' · '+index.commit.slice(0,7);
        const duplicates=Object.keys(saved).filter(id=>id!==key && saved[id]===label);
        remember(key,label);
        await selectRepo(key,index);
        for(const id of duplicates) {
          forget(id);
          if (id!==expiredKey) api('close',{},id).catch(()=>{});
        }
        saveVectors(key,index);
        status.textContent=(index.cached?'Restored ':'Indexed ')+index.repo+' · '+(index.reused||0)+' of '+index.chunks+' embeddings reused. Ask a question below.';
        el('question').focus();
        return true;
      }
      status.textContent=index.message+' · You can keep searching the current index.';
      await new Promise(resolve=>setTimeout(resolve,index.message?.startsWith('Downloading')?1000:2500));
    }
  } catch(err) { status.textContent=err.message; }
  finally { sessionStorage.removeItem('pending'); el('analyze').disabled=false; }
}
el('importer').onsubmit=event=>{event.preventDefault(); if(!el('analyze').disabled) analyze();};
if (sessionStorage.pending) analyze(sessionStorage.pending);
