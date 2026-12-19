/* Run with node test_esi_shell.js; browser primitives are mocked, no network. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const store=new Map(), listeners=new Map(), children=[];
const nav={dataset:{context:'account-a'},appendChild:e=>children.push(e)};
let url=new URL('https://audit.local/demandeur?ticket=DEMO&x=1#detail');
const document={
  readyState:'loading',
  getElementById:id=>id==='esi-shell'?nav:children.find(e=>e.id===id),
  createElement:()=>({setAttribute(){}}),
  addEventListener(){}
};
const window={addEventListener:(name,fn)=>listeners.set(name,fn),removeEventListener:name=>listeners.delete(name),
  fetch:async()=>({status:401, untouched:true})};
const location={get pathname(){return url.pathname},get search(){return url.search},get href(){return url.href},get origin(){return url.origin}};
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
  console.log('Navigation JS: 9 checks OK (context, isolation, URL, month, dirty guard, 401).');
})().catch(err=>{console.error(err);process.exitCode=1;});
