'use strict';
const library={selected:new Map(),offset:0,items:[],query:'',source:'',epoch:0,target:'multi_reference'};
async function openStories(){
 $('#main').innerHTML=title(tr('故事庫','Stories'),tr('勾選提示詞，選擇工作流，再到「建立任務」選素材。','Select prompts and a workflow, then choose references in Create task.'),
 `<div class="actions">${btn('story-new',tr('新增故事','New story'))}<label class="file-button">${tr('匯入 TXT / JSON','Import TXT / JSON')}<input id="story-files" type="file" accept=".txt,.json" multiple></label>${btn('story-folder',tr('匯入資料夾','Import folder'))}${btn('story-export',tr('批量匯出','Export'))}</div>`)+
 `<div class="story-layout"><div>
 <div class="toolbar"><input type="search" id="story-query" value="${esc(library.query)}" placeholder="${tr('搜尋故事編號、情節、台詞','Find title or dialogue')}"><select id="story-source"></select><select id="story-asset">${opt('',tr('全部關聯','Any asset'))}${vm.assets.map(a=>opt(a.id,a.name,library.asset===a.id)).join('')}</select>${btn('story-search',tr('搜尋','Search'))}</div>
 <div class="batch-tools"><strong id="story-total"></strong>${btn('story-check',tr('選取本頁','Select page'))}${btn('story-clear',tr('清空選取','Clear'))}${btn('story-delete-many',tr('刪除選取項目','Delete selected'),'','danger')}${btn('story-prev','←')}<span id="story-page"></span>${btn('story-next','→')}</div>
 <div id="story-list" class="panel"></div></div>
 <aside class="panel story-rail">
 <h2>${tr('批次匯入提示詞','Import prompts')}</h2><div id="story-picked"></div>
 <label>${tr('匯入到哪種生成工作','Target workflow')}
 <select id="story-target">${Object.entries(taskCatalog).filter(([,d])=>d.form?.fields.includes('prompt')).map(([k,d])=>opt(k,d.label,k===library.target)).join('')}</select></label>
 <p class="help" id="import-help"></p>
 ${btn('story-import',tr('匯入到建立任務 →','Import to Create task →'),'','primary')}
 <small>${tr('只匯入 Positive。素材及生成設定在建立任務選擇，原始提示詞會保留。','Imports positive prompts only. Choose assets and settings in Create task. Originals are preserved.')}</small>
 </aside></div>`;
 showPicked();await searchStory();
}
function showImportHelp(){
 const n=library.selected.size;
 const button=$('[data-action=story-import]');
 button.disabled=!n;
 $('#import-help').textContent=library.target==='multi_reference'
  ?tr(`共用同一組人物與素材，分別生成 ${n} 部影片。`,`Use the same references for ${n} independent clips.`)
  :library.target==='native_long_video'
   ?tr('可各自生成，或在建立任務勾選「依序續接成一部影片」。','Generate separately or choose “Chain into one video” in Create task.')
   :tr('每則提示詞依所選工作流的素材配對規則生成。','Each prompt uses this workflow’s input combinations.');
}
function showPicked(){
 showImportHelp();
 library.saved??=new Map();
 for(const x of library.items)if(library.selected.has(x.id))library.saved.set(x.id,x);
 for(const id of library.saved.keys())if(!library.selected.has(id))library.saved.delete(id);
 $('#story-picked').innerHTML=`<p>${tr('已選 ','Selected ')}${library.selected.size}</p><ol>${[...library.selected].map(([id,name])=>`<li>${esc(name)} ${btn('story-up','↑',id)}${btn('story-remove','×',id)}</li>`).join('')}</ol>`;
 $$('[data-story]').forEach(el=>el.checked=library.selected.has(el.dataset.story));
}
async function searchStory(){
 const epoch=++library.epoch;
 const r=await api('stories.list',{search:library.query,source:library.source,offset:library.offset,asset:library.asset,limit:40});
 if(vm.page!=='stories'||epoch!==library.epoch)return;
 if(!r.items.length&&library.offset){library.offset=Math.max(0,Math.ceil(r.total/40)-1)*40;return searchStory();}
 library.items=r.items;
 $('#story-source').innerHTML=opt('',tr('全部來源','All sources'))+r.sources.map(s=>opt(s,s,library.source===s)).join('');
 $('#story-total').textContent=tr('故事 ','Stories ')+r.total;
 $('#story-page').textContent=(library.offset/40+1)+' / '+Math.max(1,Math.ceil(r.total/40));
 $('[data-action="story-prev"]').hidden=!library.offset;
 $('[data-action="story-next"]').hidden=library.offset+40>=r.total;
 $('#story-list').innerHTML=r.items.map(x=>`<article class="story-row"><input type="checkbox" data-story="${x.id}" aria-label="${esc(x.name)}"><div><strong>${esc(x.name)}</strong> <small>${x.seconds}s · ${esc(x.source)}</small>
 <small class="excerpt">${esc(x.preview)}</small>${x.assets.length?`<small class="linked">${tr('關聯 ','Linked ')}${x.assets.map(id=>esc(assetById(id)?.name||id.slice(0,8))).join(' · ')}</small>`:''}</div>
 <span class="story-actions">${btn('story-edit',tr('查看 / 編輯','Edit'),x.id)}${btn('story-delete',tr('刪除','Delete'),x.id,'danger')}</span></article>`).join('')||tr('找不到故事','No stories');
 showPicked();
}
async function deleteStories(ids){
 if(!ids.length)throw Error(tr('請先選擇故事','Select stories first'));
 const items=ids.map(id=>library.items.find(x=>x.id===id)||library.saved?.get(id));
 if(items.some(x=>!x))throw Error(tr('請重新選取故事','Reselect these stories'));
 library.deleting=Object.fromEntries(items.map(x=>[x.id,x.revision]));
 showDialog(tr('刪除故事','Delete stories')+' · '+items.length,`<p>${tr('將永久刪除下列故事庫紀錄。原始檔、人物素材、已建立的草稿與影片會保留。','Permanently remove these library records. Source files, cast, existing drafts and videos will remain.')}</p>
 <ol class="delete-list">${items.map(x=>`<li>${esc(x.name)} · ${esc(x.source)}</li>`).join('')}</ol>
 <div class="actions">${btn('close-dialog',tr('取消','Cancel'))}${btn('story-delete-confirm',tr('確認刪除','Confirm deletion'),'','danger')}</div>`);
}
async function editStory(id){
 const x=id?await api('stories.get',{id}):{name:'',seconds:15,positive:'',negative:'',assets:[]};
 library.edit=x;
 showDialog(tr('故事提示詞','Story prompt'),`<div class="form-grid"><label>${tr('名稱','Title')}<input id="story-name" value="${esc(x.name)}"></label>
 <label>${tr('秒數','Seconds')}<input id="story-seconds" type="number" step="0.1" value="${x.seconds}"></label></div>
 <label>Positive<textarea id="positive" rows="14">${esc(x.positive)}</textarea></label>
 <label>Negative<textarea id="negative" rows="2">${esc(x.negative)}</textarea></label>
 <p class="help">${tr('素材關聯只作提示，可另選人物。Negative 隨故事保留，工作流須有對應欄位才會送出。','Asset links are optional. Negative is stored and used only by compatible workflows.')}</p>
 <div class="actions">${btn('story-save',tr('儲存','Save'),'','primary')}${id?btn('story-copy',tr('另存副本','Save as copy'))+btn('story-archive',tr('封存','Archive')):''}</div>`);
}
async function saveStory(copy=false){
 const data={...library.edit,name:$('#story-name').value,seconds:+$('#story-seconds').value,positive:$('#positive').value,negative:$('#negative').value};
 if(copy){data.parent=data.id;delete data.id;data.source='manual';}
 const result=await api('stories.save',data);
 library.saved.set(result.id,await api('stories.get',{id:result.id}));
 library.selected.set(result.id,data.name);$('#dialog').close();await searchStory();
}
Object.assign(actions,{
 'story-search':()=>{library.offset=0;library.query=$('#story-query').value;library.source=$('#story-source').value;library.asset=$('#story-asset').value;return searchStory();},
 'story-next':()=>{library.offset+=40;return searchStory();},
 'story-prev':()=>{library.offset=Math.max(0,library.offset-40);return searchStory();},
 'story-check':()=>{library.items.forEach(x=>library.selected.set(x.id,x.name));showPicked();},
 'story-clear':()=>{library.selected.clear();showPicked();},
 'story-remove':b=>{library.selected.delete(b.dataset.id);showPicked();},
 'story-up':b=>{const pairs=[...library.selected],i=pairs.findIndex(x=>x[0]===b.dataset.id);if(i>0){pairs.splice(i-1,0,pairs.splice(i,1)[0]);library.selected=new Map(pairs);showPicked();}},
 'story-delete':b=>deleteStories([b.dataset.id]),
 'story-delete-many':()=>deleteStories([...library.selected.keys()]),
 'story-delete-confirm':async()=>{
  await api('stories.delete',{revisions:library.deleting});
  for(const id of Object.keys(library.deleting))library.selected.delete(id);
  $('#dialog').close();await searchStory();
 },
 'story-new':()=>editStory(),
 'story-edit':b=>editStory(b.dataset.id),
 'story-save':()=>saveStory(),
 'story-copy':()=>saveStory(true),
 'story-archive':async()=>{if(!confirm(tr('封存此故事？','Archive this story?')))return;await api('stories.save',{...library.edit,archive:true});library.selected.delete(library.edit.id);$('#dialog').close();await searchStory();},
 'story-folder':async()=>{
  const folder=prompt(tr('Hub 主機的 TXT 資料夾（僅讀取最上層）','Absolute TXT folder on Hub host (top level)'));
  if(!folder)return;const r=await api('stories.import',{folder});await searchStory();alert(tr('新增 ','Added ')+r.added+' / '+r.read);
 },
 'story-export':()=>showDialog(tr('批量匯出','Export'),`<div class="field"><select id="export-scope">${library.selected.size?opt('pick',tr('所選 ','Selection ')+library.selected.size):''}${opt('all',tr('全部故事','Entire library'))}</select>
 <select id="export-type">${opt('txt','H3 TXT')+opt('json',tr('JSON · 含素材關聯','JSON with links'))}</select></div>${btn('export-now',tr('下載','Download'))}`),
 'export-now':async()=>{
  const format=$('#export-type').value;
  const text=await api('stories.export',{ids:[...library.selected.keys()],all:$('#export-scope').value==='all',format});
  const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));link.download='Tela-stories.'+format;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),20000);$('#dialog').close();
 },
 'story-import':async()=>{
  const ids=[...library.selected.keys()],kind=$('#story-target').value;
  if(!ids.length)return;
  const rows=JSON.parse(await api('stories.export',{ids,format:'json'}));
  if(vm.page!=='stories')return;
  vm.pendingPrompts={kind,rows:rows.map(({name,positive,seconds})=>({name,positive,seconds})),index:0,chain:false};
  location.hash='compose';
 }
});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.id==='story-query')actions['story-search']().catch(error);});
document.addEventListener('change',e=>{
 const el=e.target;
 if(el.dataset.story){
  const id=el.dataset.story;
  if(el.checked)library.selected.set(id,library.items.find(x=>x.id===id).name);else library.selected.delete(id);
  showPicked();
 }
 if(el.id==='story-target'){library.target=el.value;showImportHelp();}
 if(['story-source','story-asset'].includes(el.id))actions['story-search']().catch(error);
 if(el.id==='story-files')busy(null,async()=>{
  let added=0;
  try{for(const f of el.files){
   let text=await f.text();
   if(f.name.toLowerCase().endsWith('.json')){
    const rows=JSON.parse(text);if(!Array.isArray(rows))throw Error('Expected JSON array');
    const map=new Map();
    rows.sort((a,b)=>Number(!!a.parent)-Number(!!b.parent));
    for(let i=0;i<rows.length;i+=150){
     const part=rows.slice(i,i+150).map(x=>({...x,parent:map.get(x.parent)||x.parent}));
     const res=await api('stories.import',{filename:f.name,text:JSON.stringify(part)});added+=res.added;
     Object.entries(res.mapping||{}).forEach(([k,v])=>map.set(k,v));
    }
   }else added+=(await api('stories.import',{filename:f.name,text})).added;
  }alert(tr('新增故事 ','Stories added ')+added);}
  finally{el.value='';await searchStory();}
 });
});
