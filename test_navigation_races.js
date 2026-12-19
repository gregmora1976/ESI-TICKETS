/* Simulations déterministes des fonctions JS réelles ; sans données ni réseau. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const articles=fs.readFileSync('templates/articles.html','utf8');
const manager=fs.readFileSync('templates/gestionnaire.html','utf8');
function section(s,start,end){const a=s.indexOf(start),b=s.indexOf(end,a+start.length);assert.ok(a>=0&&b>a,`${start} / ${end}`);return s.slice(a,b)}
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}}
async function testArticles(){
  const requests=[],renders=[],dirty=[],elements=new Map();let allowExit=false;
  const el=id=>{if(!elements.has(id)){const classes=new Set();elements.set(id,{classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x)},setAttribute(){},innerHTML:'',textContent:''})}return elements.get(id)};
  const c=vm.createContext({document:{getElementById:el},window:{ESINavigation:{markDirty:(...a)=>dirty.push(a),clearParam(){}}},confirm:()=>allowExit,fetch:url=>{const d=deferred();requests.push({url,...d});return d.promise},apiJson:async r=>r.data,renderArticleDetail:d=>renders.push(d.article.esi_id),esc:String,encodeURIComponent,URL});
  vm.runInContext(section(articles,'let articleDetailGeneration=','function articlePhotoUrl('),c);
  vm.runInContext(section(articles,'async function openArticleDetail(','function selectedEsiIds('),c);
  const p1=vm.runInContext("openArticleDetail('ESI-1')",c),p2=vm.runInContext("openArticleDetail('ESI-2')",c);
  requests[1].resolve({ok:true,data:{article:{esi_id:'ESI-2'}}});await p2;
  requests[0].resolve({ok:true,data:{article:{esi_id:'ESI-1'}}});await p1;
  assert.deepEqual(renders,['ESI-2']);
  vm.runInContext('setArticleEditing(true)',c);
  await vm.runInContext("openArticleDetail('ESI-3')",c);assert.equal(requests.length,2);
  vm.runInContext('closeArticleModal()',c);assert.ok(el('articleModalBackdrop').classList.contains('open'));
  allowExit=true;const p3=vm.runInContext("openArticleDetail('ESI-3')",c);assert.equal(requests.length,3);
  vm.runInContext('closeArticleModal()',c);requests[2].resolve({ok:true,data:{article:{esi_id:'ESI-3'}}});await p3;
  assert.deepEqual(renders,['ESI-2']);assert.ok(!el('articleModalBackdrop').classList.contains('open'));
  assert.equal(dirty.at(-1)[1],false);
  vm.runInContext('articleSaving=true',c);await vm.runInContext("openArticleDetail('ESI-4')",c);assert.equal(requests.length,3);
}
async function testManager(){
  const logs=[],calls=[];const state={editMode:false,tickets:[],selectedTicketId:null};let chat=deferred();
  const c=vm.createContext({state,window:{location:{search:''}},URLSearchParams,fetch:()=>{const d=deferred();calls.push(d);return d.promise},esiChatActivity:()=>chat.promise,renderTable:()=>logs.push('table'),renderDetail:()=>logs.push('detail'),updateCounts:()=>logs.push('counts'),showNotice(){}});
  const src=section(manager,'async function refreshTickets(){','function renderTableHead()');vm.runInContext(src,c);
  state.editMode=true;await vm.runInContext('refreshTickets()',c);assert.equal(calls.length,0);
  state.editMode=false;const p=vm.runInContext('refreshTickets()',c);state.editMode=true;calls[0].resolve({ok:true,json:async()=>[{id:'X',module:'Fiche de caisse'}]});await p;
  assert.deepEqual(logs,[]);assert.deepEqual(state.tickets,[]);
  state.editMode=false;const p2=vm.runInContext('refreshTickets()',c);calls[1].resolve({ok:true,json:async()=>[{id:'X',module:'Fiche de caisse'}]});await new Promise(r=>setImmediate(r));state.editMode=true;chat.resolve();await p2;assert.deepEqual(logs,[]);
  state.editMode=false;chat=deferred();const p3=vm.runInContext('refreshTickets()',c);calls[2].resolve({ok:true,json:async()=>[{id:'X',module:'Fiche de caisse'}]});chat.resolve();await p3;assert.deepEqual(logs,['table','detail','counts']);
  c.document={getElementById:()=>({addEventListener(){}})};
  c.confirm=()=>true;
  vm.runInContext(section(manager,'let managerSaveInFlight=',"document.getElementById('closeTicketDetail')"),c);
  vm.runInContext('managerSaveInFlight=true',c);
  assert.equal(await vm.runInContext("selectTicketForNavigation('X')",c),false);
  assert.equal(state.selectedTicketId,null);
}
(async()=>{await testArticles();await testManager();console.log('Navigation : 12 contrôles de concurrence et d’abandon OK (fiche article et ticket).')})().catch(err=>{console.error(err);process.exitCode=1});
