/* Shared article selection for Packing creation. No database writes before validation. */
window.selectPackingArticles = function(dossier, initial = {}, seeds = []) {
  return new Promise((resolve, reject) => {
    const dialog = document.createElement('dialog');
    dialog.style.cssText='width:min(650px,92vw);max-height:85vh;overflow:auto;padding:20px;border:1px solid #aeb9c4;border-radius:12px;background:white;color:#243447;z-index:99999';
    dialog.innerHTML='<h2 style="margin-top:0">Articles associés au Packing</h2><p>Rechercher tout ou partie du N° inventaire ou N° ESI.</p><div style="display:flex;gap:8px;flex-wrap:wrap"><input aria-label="Référence" placeholder="N° inventaire ou ESI" style="flex:1;padding:9px;min-width:150px"><button type="button" data-action="search">Rechercher</button></div><label style="display:block;margin:10px 0"><input type="checkbox" data-global> Étendre à tous les dossiers</label><p data-status role="status"></p><div data-results style="max-height:220px;overflow:auto"></div><button type="button" data-action="add" style="margin:8px 0">Valider la référence saisie</button><hr><strong>Articles sélectionnés</strong><div data-selected></div><div style="display:flex;gap:10px;justify-content:flex-end;margin-top:18px"><button type="button" data-action="cancel">Annuler</button><button type="button" data-action="done">Confirmer la sélection</button></div>';
    document.body.append(dialog);
    const query=dialog.querySelector('input'), global=dialog.querySelector('[data-global]'), status=dialog.querySelector('[data-status]'), results=dialog.querySelector('[data-results]'), chosen=dialog.querySelector('[data-selected]');
    const ids=new Map((initial.items||[]).map(a=>[a.esi_id,a])), fresh=new Map((initial.new||[]).map(r=>[r.toLowerCase(),r]));
    let seq=0, timer, busy=false, closed=false;
    const queue=[...new Set(seeds.filter(Boolean))];
    const norm=x=>String(x||'').trim().toLowerCase();
    const label=a=>[a.oeuvre_reference||a.reference,a.esi_id,a.oeuvre_titre||a.description,'Dossier '+a.dossier,a.ref_caisse?'Packing '+a.ref_caisse:''].filter(Boolean).join(' · ');
    function line(host, text, action, fn){const row=document.createElement('div');row.style.cssText='display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 0;border-bottom:1px solid #eee';const span=document.createElement('span');span.textContent=text;const button=document.createElement('button');button.type='button';button.textContent=action;button.onclick=fn;row.append(span,button);host.append(row);}
    function render(){chosen.replaceChildren();ids.forEach((a,id)=>line(chosen,label(a),'Retirer',()=>{ids.delete(id);render()}));fresh.forEach((r,k)=>line(chosen,r+' — nouvel article à créer','Retirer',()=>{fresh.delete(k);render()}));if(!ids.size&&!fresh.size)chosen.textContent='Aucun article sélectionné.';}
    async function lookup(ref, all=global.checked){const r=await fetch('/api/articles/packing-inventory?'+new URLSearchParams({dossier,q:ref,global:all?'1':'0'}));const j=await r.json();if(!r.ok||!j.ok)throw Error(j.error||'Recherche impossible');return j.articles;}
    function pick(a){ids.set(a.esi_id,a);for(const k of ['reference','oeuvre_reference','esi_id'])fresh.delete(norm(a[k]));render();query.value='';results.replaceChildren();status.textContent='Article ajouté.';seq++;if(!busy&&queue.length)perform(nextSeed);}
    async function search(){const ref=query.value.trim(), token=++seq;results.replaceChildren();if(!ref){status.textContent='';return;}status.textContent='Recherche…';try{const rows=await lookup(ref);if(token!==seq||closed)return;status.textContent=rows.length+' résultat(s)';for(const a of rows)line(results,label(a),ids.has(a.esi_id)?'Sélectionné':'Ajouter',()=>pick(a));}catch(e){if(token===seq)status.textContent=e.message;}}
    async function accept(ref){if(!ref)return true;const rows=await lookup(ref);const exact=rows.filter(a=>['reference','oeuvre_reference','esi_id'].some(k=>norm(a[k])===norm(ref)));if(exact.length===1){pick(exact[0]);return true;}if(exact.length>1||rows.length){query.value=ref;await search();status.textContent='Sélectionnez un article correspondant ou précisez la référence.';return false;}if(window.confirm('La référence '+ref+' est inconnue. Créer cet article et le rattacher au Packing ?'))fresh.set(norm(ref),ref);query.value='';results.replaceChildren();status.textContent='';render();return true;}
    async function nextSeed(){while(queue.length){const seed=queue.shift();if(!(await accept(seed)))return false;}return true;}
    function finish(value){closed=true;clearTimeout(timer);dialog.close();dialog.remove();resolve(value);}
    async function perform(fn){if(busy)return;busy=true;try{await fn()}catch(e){status.textContent=e.message}finally{busy=false}}
    dialog.querySelector('[data-action=search]').onclick=search;
    dialog.querySelector('[data-action=add]').onclick=()=>perform(async()=>{if(await accept(query.value.trim()))await nextSeed();});
    dialog.querySelector('[data-action=done]').onclick=()=>perform(async()=>{if(query.value.trim()&&!(await accept(query.value.trim())))return;if(!(await nextSeed()))return;finish({ids:[...ids.keys()],items:[...ids.values()],new:[...fresh.values()]});});
    dialog.querySelector('[data-action=cancel]').onclick=()=>{if(!busy)finish(null)};
    dialog.addEventListener('cancel',e=>{e.preventDefault();if(!busy)finish(null)});
    query.oninput=()=>{seq++;clearTimeout(timer);timer=setTimeout(search,300)};global.onchange=search;query.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();perform(()=>accept(query.value.trim()))}};
    render();dialog.showModal();query.focus();
    perform(nextSeed);
  });
};
