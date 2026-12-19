/* Run with node test_esi_shell.js; browser primitives are mocked, no network. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const store=new Map(), listeners=new Map(), children=[];
const nav={dataset:{context:'account-a'},appendChild:e=>children.push(e)};
let url=new URL('https://audit.local/demandeur?ticket=DEMO&x=1#detail');
const attributes=new Map();let reloads=0,response={status:401,untouched:true};
const document={
  documentElement:{setAttribute:(key,value)=>attributes.set(key,value)},
  readyState:'loading',
  getElementById:id=>id==='esi-shell'?nav:children.find(e=>e.id===id),
  createElement:()=>({setAttribute(){}}),
  addEventListener(){}
};
const window={addEventListener:(name,fn)=>listeners.set(name,fn),removeEventListener:name=>listeners.delete(name),
  fetch:async()=>response};
const location={reload(){reloads++},get pathname(){return url.pathname},get search(){return url.search},get href(){return url.href},get origin(){return url.origin}};
const history={state:{},replaceState:(_,__,value)=>{url=new URL(value,url)}};
const sessionStorage={getItem:key=>store.get(key)||null,setItem:(key,value)=>store.set(key,value)};
vm.runInContext(fs.readFileSync('static/esi-shell.js','utf8'),vm.createContext({window,document,URL,location,history,sessionStorage,Date,JSON}));
const api=window.ESINavigation;
api.writeContext('list',{search:'AUDIT',module:'devis'});
assert.equal(api.readContext('list').search,'AUDIT');
nav.dataset.context='account-b';assert.equal(api.readContext('list').search,undefined);
nav.dataset.context='account-a';
url=new URL('https://audit.local/articles');assert.equal(api.readContext('list').search,undefined);
url=new URL('https://audit.local/demandeur?ticket=DEMO&x=1#detail');
api.clearParam('ticket');assert.equal(location.search,'?x=1');assert.equal(url.hash,'#detail');
assert.equal(api.monthKey(api.month('2026-12')),'2026-12');
api.markDirty('one');api.markDirty('two');assert.ok(listeners.has('beforeunload'));api.markDirty('one',false);assert.ok(listeners.has('beforeunload'));api.markDirty('two',false);assert.ok(!listeners.has('beforeunload'));
(async()=>{
  const result=await window.fetch('/api/tickets');
  assert.equal(result.untouched,true);assert.equal(children.length,1);assert.ok(children[0].href.startsWith('/login?next='));
  await window.fetch('/api/tickets');assert.equal(children.length,1);
  children.length=0;
  await window.fetch('https://outside.invalid/api/tickets');assert.equal(children.length,0);
  await window.fetch('/agent-pymo/api/articles');assert.equal(children.length,1);children.length=0;
  await window.fetch('/devis-caisses/api/config');assert.equal(children.length,1);children.length=0;
  response={status:200,redirected:true,url:'https://audit.local/login?next=%2Fconstats'};
  await window.fetch('/constats/objets');assert.equal(children.length,1);children.length=0;
  response={status:200,redirected:true,url:'https://outside.invalid/login'};
  await window.fetch('/constats/objets');assert.equal(children.length,0);
  listeners.get('pagehide')({persisted:false});assert.equal(attributes.size,0);
  listeners.get('pagehide')({persisted:true});assert.equal(attributes.get('data-esi-restoring'),'1');
  listeners.get('pageshow')({persisted:false});assert.equal(reloads,0);
  api.markDirty('snapshot');assert.ok(listeners.has('beforeunload'));
  listeners.get('pageshow')({persisted:true});assert.equal(reloads,1);assert.ok(!listeners.has('beforeunload'));
  console.log('Navigation JS: 19 contrôles OK (contexte, isolation, URL, édition, expiration, historique).');
})().catch(err=>{console.error(err);process.exitCode=1;});
