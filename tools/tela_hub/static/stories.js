'use strict';
const library={selected:new Map(),offset:0,items:[],query:'',source:'',epoch:0,cast:new Set()};
async function openStories(){
 $('#main').innerHTML=title(tr('故事庫','Stories'),tr('選取順序就是片段順序。可改配其他人物，再次強化。','Select in playback order. Recast and enhance at any time.'),
 `<div class="actions">${btn('story-new',tr('新增故事','New story'))}<label class="file-button">${tr('匯入 TXT / JSON','Import TXT / JSON')}<input id="story-files" type="file" accept=".txt,.json" multiple></label>${btn('story-folder',tr('匯入資料夾','Import folder'))}${btn('story-export',tr('批量匯出','Export'))}</div>`)+
 `<div class="story-layout"><div>
 <div class="toolbar"><input type="search" id="story-query" value="${esc(library.query)}" placeholder="${tr('搜尋故事編號、情節、台詞','Find title or dialogue')}"><select id="story-source"></select><select id="story-asset">${opt('',tr('全部關聯','Any asset'))}${vm.assets.map(a=>opt(a.id,a.name,library.asset===a.id)).join('')}</select>${btn('story-search',tr('搜尋','Search'))}</div>
 <div class="batch-tools"><strong id="story-total"></strong>${btn('story-check',tr('選取本頁','Select page'))}${btn('story-clear',tr('清空選取','Clear'))}${btn('story-delete-many',tr('刪除選取項目','Delete selected'),'','danger')}${btn('story-prev','←')}<span id="story-page"></span>${btn('story-next','→')}</div>
 <div id="story-list" class="panel"></div></div>
 <aside class="panel story-rail"><h2>${tr('長故事製作','Story sequence')}</h2><div id="story-picked"></div>
 ${btn('story-build',tr('選擇人物與生成方式','Cast and plan'),'','primary')}
 <hr><h3>Vid Auto Prompt</h3><p class="help">${tr('連接獨立服務，使用內建人物或由 LLM 規劃長故事。','Connect to the separate service for characters and LLM planning.')}</p>
 ${btn('vap',tr('啟動或連接','Launch or connect'))}<div id="vap-state"></div>
 <hr><div class="section-head"><h3>${tr('最近流程','Recent runs')}</h3>${btn('runs','↻')}</div><div id="runs"></div></aside></div>`;
 showPicked();vapState();await Promise.all([searchStory(),refreshRuns()]);
}
function showPicked(){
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
function vapState(){
 const host=$('#vap-state');if(!host||!library.vap)return;
 host.innerHTML=`<p><a href="${esc(library.vap.url)}" target="_blank" rel="noopener">${tr('開啟獨立編輯器','Open editor')} ↗</a></p><small>${library.vap.characters.length} ${tr('位人物','characters')}</small>
 <select id="vap-project">${opt('',tr('選擇既有分鏡專案','Existing storyboard'))}${library.vap.projects.map(p=>opt(p.id,p.name)).join('')}</select>${btn('project-build',tr('匯入專案製作','Use project'))}`;
}
function renderCast(){
 const q=$('#cast-query').value.toLowerCase();
 const matches=library.vap.characters.filter(c=>[c.name,c.category,c.introduction].join(' ').toLowerCase().includes(q));
 $('#cast-total').textContent=library.cast.size+' / '+matches.length;
 $('#cast-list').innerHTML=matches.map(c=>`<label title="${esc(c.introduction)}"><input type="checkbox" data-cast="${esc(c.id)}" ${library.cast.has(c.id)?'checked':''}><img loading="lazy" alt="" src="/media/character/${encodeURIComponent(c.id)}"><span>${esc(c.name)}<small>${esc(c.category)}</small></span></label>`).join('');
}
async function buildStory(project){
 if(!project&&!library.selected.size)throw Error(tr('先選取故事或專案','Select stories or a project'));
 library.project=project;
 const first=project?null:await api('stories.get',{id:[...library.selected.keys()][0]});
 const links=first?.assets||[];
 library.cast.clear();
 const list=(id,title,cats)=>{
  const items=vm.assets.filter(a=>cats.includes(a.category));
  return `<details class="cast-group" ${id==='seq-images'||items.some(a=>links.includes(a.id))?'open':''}>
  <summary>${title} · <span data-total="${id}"></span> / ${items.length}</summary>
  ${items.length?`<input type="search" placeholder="${tr('依檔名篩選','Filter by filename')}" aria-label="${title}">`:''}
  <div class="cast-grid" id="${id}">${items.map(a=>{
   const src='/media/asset/'+a.id,thumb='/media/thumb/'+a.id;
   const preview=id==='seq-images'?`<a href="${src}" target="_blank" rel="noopener" title="${tr('開啟原圖','Open full image')}"><img loading="lazy" src="${thumb}" alt="${esc(a.name)}"></a>`:
    id==='seq-sources'?`<video controls muted playsinline preload="none" data-poster="${thumb}" src="${src}"></video>`:`<audio controls preload="none" src="${src}"></audio>`;
   return `<div class="cast-card">${preview}<label title="${esc(a.name)}"><input type="checkbox" value="${a.id}" ${links.includes(a.id)?'checked':''}><span>${esc(a.name)}</span></label></div>`;
  }).join('')||tr('尚無此類素材','No references in this category')}</div></details>`;
 };
 showDialog(tr('製作長故事','Build story'),`<div class="form-grid"><label>${tr('任務組名稱','Batch')}<input id="sequence-title" value="${esc(first?.name||library.vap.projects.find(p=>p.id===project)?.name||'Story')}"></label>
 <label>${tr('執行機器','Machine')}<select id="sequence-machine">${machineOptions('local')}</select></label>
 <label>${tr('畫面比例','Aspect')}<select id="sequence-ratio">${['9:16','16:9','1:1','4:3','3:4','21:9'].map(k=>opt(k,k)).join('')}</select></label>
 <label>MP<input type="number" id="sequence-mp" value="1.2" step=".1" min=".1"></label></div>
 ${workflowField()}
 <h3>${tr('人物與共用素材','Cast and shared references')}</h3>
 <p class="help">${tr('每段共用所選素材。已預選第一則故事的關聯素材，可更換。點圖片看原圖，勾選檔名可多選。','All segments share the selection. Open an image for a full view. Check filenames to select multiple items.')}</p>
 <div class="cast-assets">${list('seq-images',tr('人物 / 圖片','Characters / Images'),['ref_char','ref_pics'])}${list('seq-sources',tr('參考影片','Videos'),['ref_vids'])}${list('seq-voices',tr('音色參考','Voices'),['ref_voice'])}</div>
 ${library.vap?`<details open><summary>Vid Auto Prompt · <span id="cast-total"></span></summary>
 <input type="search" id="cast-query" placeholder="${tr('搜尋姓名、分類或介紹','Name, category or profile')}"><div id="cast-list"></div>
 <label class="check"><input id="cast-voices" type="checkbox">${tr('一併匯入配對聲音作音色參考','Include matched voice samples')}</label></details>`:`<p class="help">${tr('如需內建角色或 LLM，請先連接 Vid Auto Prompt。','Connect VAP first for its cast and LLM.')}</p>`}
 ${!project&&library.vap?`<label class="check"><input type="checkbox" id="seq-write">${tr('由 Vid Auto Prompt 的 LLM 重新編成長故事（會呼叫該服務已設定的模型）','Ask the configured VAP LLM to write a long storyboard')}</label>
 <div class="form-grid" id="write-options" hidden><label>${tr('最短總秒數','Minimum duration')}<input type="number" id="seq-duration" min="4" max="600" value="60"></label><label>${tr('每段秒數','Segment length')}<input id="seq-length" type="number" value="15" min="4" max="25"></label>
 <label class="check"><input type="checkbox" id="seq-lines">${tr('允許生成對白','Generate dialogue')}</label><select id="seq-language"><option>Chinese</option><option>English</option></select></div>`:''}
 <label>${tr('對於提示詞優化的指引','Prompt enhancement guidance')}<textarea id="seq-brief" rows="2"></textarea></label>
 <small class="seq-guide">${tr('這段指引會送給 Tela Hub 的視覺語言模型（VLM），逐段搭配素材優化提示詞。只建立草稿時不使用。','Tela Hub’s VLM applies these instructions to each segment with the selected references. Skipped in drafts-only mode.')}</small>
 <label>${tr('流程','Pipeline')}<select id="seq-mode">${opt('draft',tr('只建立有序草稿','Drafts only'))}${opt('enhance',tr('針對素材優化提示詞後審閱草稿','Enhance prompts with references, then review drafts'),true)}${opt('auto',tr('自動優化提示詞，全部通過後生成並合併影片','Enhance prompts, render all verified segments and join videos'))}</select></label>
 <p class="help">${project?tr('沿用 Vid Auto Prompt 專案的分鏡順序。','Use the existing Vid Auto Prompt storyboard order.'):tr('未啟用 Vid Auto Prompt 的編劇 LLM 時，每則故事各一段。仍可使用 Tela Hub 逐段優化。','Without Vid Auto Prompt’s writing LLM, each story is one segment. Tela Hub can still enhance each prompt.')} ${tr('合併是按順序串接影片，各段提示詞會分開保留。','Joining combines video clips in order. Each prompt stays separate.')}</p>
 ${btn('seq-start',tr('開始製作','Start'),'','primary')}`);
 const posters=new IntersectionObserver(entries=>{
  for(const e of entries)if(e.isIntersecting){
   e.target.poster=e.target.dataset.poster;posters.unobserve(e.target);
  }
 },{rootMargin:'100px'});
 const previews=$$('.cast-group video,.cast-group audio');
 previews.forEach(el=>{if(el.dataset.poster)posters.observe(el);});
 $('#dialog').addEventListener('close',()=>{posters.disconnect();previews.forEach(el=>el.pause());},{once:true});
 for(const group of $$('.cast-group')){
  const grid=$('.cast-grid',group),search=$('input[type=search]',group);
  const count=()=>$('[data-total]',group).textContent=tr('已選 ','Selected ')+$$('input:checked',grid).length;
  count();grid.onchange=count;
  if(search)search.oninput=()=>{for(const card of $$('.cast-card',grid))card.hidden=!card.textContent.toLowerCase().includes(search.value.toLowerCase());};
  group.ontoggle=()=>{if(!group.open)$$('video,audio',group).forEach(x=>x.pause());};
 }
 const mode=$('#seq-mode'),machine=$('#sequence-machine');
 mode.onchange=()=>$('#seq-brief').disabled=mode.value==='draft';
 function syncVlm(){
  const blocked=vlmBlocked('enhance_prompt',machine.value);
  for(const o of mode.options)o.disabled=blocked&&o.value!=='draft';
  if(blocked)mode.value='draft';
  mode.title=blocked?vlmHint():'';
  mode.onchange();
 }
 machine.addEventListener('change',syncVlm);syncVlm();
 if(library.vap)renderCast();
}
async function refreshRuns(){
 const runs=await api('stories.runs'),root=$('#runs');
 if(!root)return;
 const phase={planning:'準備中',blueprint:'編寫藍圖',binding:'核對素材',review:'待審閱',enhancing:'強化中',rendering:'生成中',joining:'合併中',ready:'可合併',cancelled:'已中斷',attention:'需處理'};
 root.innerHTML=runs.slice(0,16).map(r=>`<article><strong>${esc(r.name)}</strong><small>${esc(r.url?tr('已合併','Joined'):tr(phase[r.phase]||r.phase,r.phase))}</small>
 ${r.error?`<p class="error-text">${esc(r.error)}</p>`:''}
 ${r.project?`<small>${esc(r.project)}</small>`:''}
 ${r.batch?`<a class="button" href="#batch/${r.batch}">${tr('查看分段','Segments')}</a>`:''}
 ${r.phase==='ready'?btn('story-join',r.url?tr('查看合併成品','View joined film'):tr('合併影片','Join'),r.id):''}</article>`).join('')||'—';
}
setInterval(()=>{if(vm.page==='stories'&&!document.hidden&&!$('#dialog').open&&!vm.joining)refreshRuns().catch(error);},6000);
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
 'vap':async()=>{library.vap=await api('vap.connect',{start:true});vapState();},
 'story-build':()=>buildStory(''),
 'project-build':()=>{if(!$('#vap-project').value)throw Error(tr('請選擇專案','Select a project'));return buildStory($('#vap-project').value);},
 'runs':refreshRuns,
 'seq-start':async()=>{
  const mode=$('#seq-mode').value;
  const request={name:$('#sequence-title').value,machine:$('#sequence-machine').value,aspect_ratio:$('#sequence-ratio').value,megapixels:+$('#sequence-mp').value,
   ids:library.project?[]:[...library.selected.keys()],project:library.project,images:pickValues('#seq-images'),voices:pickValues('#seq-voices'),sources:pickValues('#seq-sources'),
   characters:[...library.cast],use_voice:!!$('#cast-voices')?.checked,write:!!$('#seq-write')?.checked,duration:Number($('#seq-duration')?.value||60),segment:Number($('#seq-length')?.value||15),
   dialogue:!!$('#seq-lines')?.checked,language:$('#seq-language')?.value||'Chinese',brief:mode==='draft'?'':$('#seq-brief').value,enhance:mode!=='draft',auto:mode==='auto',comfy:workflowValue()};
  if(request.auto&&!confirm(tr('全部提示詞優化成功後，自動生成各段影片並依序合併影片？','Automatically queue after all enhancements pass?')))return;
  await api('stories.start',request);$('#dialog').close();await refreshRuns();$('#runs').scrollIntoView({block:'nearest'});
 },
 'story-join':async b=>{
  vm.joining=true;
  try{const result=await api('stories.join',{id:b.dataset.id});
   showDialog(tr('合併成品','Joined video'),`<video controls class="result-image" src="${esc(result.url)}"></video><p>${esc(result.path)}</p><a class="button" download="story.mp4" href="${esc(result.url)}">${tr('下載','Download')}</a>`);
  }finally{vm.joining=false;}
 }
});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.id==='story-query')actions['story-search']().catch(error);});
document.addEventListener('input',e=>{if(e.target.id==='cast-query')renderCast();});
document.addEventListener('change',e=>{
 const el=e.target;
 if(el.dataset.story){
  const id=el.dataset.story;
  if(el.checked)library.selected.set(id,library.items.find(x=>x.id===id).name);else library.selected.delete(id);
  showPicked();
 }
 if(el.dataset.cast){picked(library.cast,el.dataset.cast,el.checked);$('#cast-total').textContent=tr('已選 ','Selected ')+library.cast.size;}
 if(el.id==='seq-write')$('#write-options').hidden=!el.checked;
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
