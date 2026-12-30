const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const test = require('node:test');

for (const cached of [false,true]) test('expired search retries once, browser cache = '+cached, async () => {
  const elements = {};
  const element = () => ({
    options: [], add(option) {this.options.push(option);},
    append(){}, prepend(){}, replaceChildren(){}, after(){}, focus(){}
  });
  const storage = new Map([['active','old'],['repos',JSON.stringify({old:'owner/example · abc1234'})]]);
  const searches = [];
  const response = (data,status=200) => ({ok:status===200,status,json:async()=>data});
  const context = {
    document:{getElementById:id=>elements[id]??=element(),createElement:element},
    window:{API_ORIGIN:'',caches:cached?{open:async()=>({match:async()=>({arrayBuffer:async()=>new Uint8Array([1,2,3])})})}:undefined}, setTimeout,clearTimeout,performance,
    Option:class {constructor(name,value){this.value=value;} remove(){}},
    sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    fetch:async (path,options)=>{
      if(path==='/api/index') return response({status:'ready',repo:'owner/example',commit:'abc1234',files:1,chunks:2,edges:3,suggestions:[],generation:true});
      if(path==='/api/import'){
        assert.equal(cached,false);
        assert.equal(JSON.parse(options.body).url,'https://github.com/owner/example');
        return response({session:'new'});
      }
      if(path.startsWith('/api/restore?')){
        assert.equal(cached,true);
        assert.equal(decodeURIComponent(path.split('=')[1]),'https://github.com/owner/example');
        assert.deepEqual([...options.body],[1,2,3]);
        return response({session:'new'});
      }
      const key=options.headers['X-Session'];
      searches.push([key,JSON.parse(options.body).question]);
      return key==='old'?response({},410):response({evidence:[],answer:'Project description'});
    }
  };
  vm.runInNewContext(fs.readFileSync('frontend/app.js','utf8'),context);
  await new Promise(resolve=>setImmediate(resolve));
  elements.question.value='what is project';
  context.document.getElementById('url').value='https://github.com/other/repo';
  await elements.form.onsubmit({preventDefault(){}});
  assert.deepEqual(searches,[['old','what is project'],['new','what is project']]);
  assert.equal(elements.answer.textContent,'Project description');
  assert.equal(storage.get('active'),'new');
  assert.equal(elements.submit.disabled,false);
});
