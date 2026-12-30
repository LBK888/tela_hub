'use strict';
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let labels = {};let taskCatalog={};let rawCatalog={};
const states = {draft:'草稿',queued:'排隊中',starting:'準備素材',waiting:'等待 GPU',running:'生成中',comparing:'製作比較影片',collecting:'收集結果',succeeded:'已完成',failed:'失敗',cancelled:'已中斷',cancelling:'中斷中',orphaned:'等待程序確認'};
const cats = {ref_char:'角色包',ref_objects:'物件包',ref_pics:'場景／人物圖',ref_vids:'動作影片',ref_voice:'說話音訊',ref_masks:'重繪遮罩',ref_mods:'RefMod 參考檔',ref_latents:'H3 Latent 片段'};
const vm = {token:'',state:{machines:[],batches:[],assets:{}},assets:[],page:'queue',category:'ref_pics',batch:null,job:null,
  canvasSet:new Set(),maskSet:new Set(),secondarySet:new Set(),resultPage:1,firstSet:new Set(),lastSet:new Set(),imageSet:new Set(),sourceSet:new Set(),assetSet:new Set(),kind:'motion',voiceSet:new Set(),lastLog:0,logs:'',busy:false};
I18N.registerMap(states);I18N.registerMap(cats);
function badge(status){return `<span class="badge ${esc(status)}">${esc(states[status]||status)}</span>`;}
function error(e){if($('#dialog').open){let p=$('#modal-error');if(!p){p=document.createElement('p');p.id='modal-error';p.className='error-text';p.role='alert';$('#dialog-body').prepend(p);}p.textContent=e.message||String(e);p.scrollIntoView({block:'nearest'});return;}const box=$('#error');box.hidden=false;box.textContent=e.message||String(e);const b=document.createElement('button');b.textContent=I18N.t('關閉');b.onclick=()=>box.hidden=true;box.append(b);}
async function api(op,args={}){const r=await fetch('/api/call',{method:'POST',headers:{'Content-Type':'application/json','X-Hub-Token':vm.token},body:JSON.stringify({op,args})});const d=await r.json();if(!r.ok||d.error)throw Error(d.error||r.statusText);return d.result;}
async function copyBoxText(field){
 const text='value' in field?field.value:field.textContent;
 if(navigator.clipboard?.writeText){
  try{await navigator.clipboard.writeText(text);return;}catch{/* Fall back for restricted clipboard access. */}
 }
 const temp=document.createElement('textarea'),previous=document.activeElement;
 temp.readOnly=true;temp.value=text;temp.className='copy-buffer';
 (field.closest('dialog')||document.body).append(temp);
 try{
  temp.focus({preventScroll:true});temp.select();
  if(!document.execCommand('copy'))throw Error(tr('無法存取剪貼簿，請手動複製。','Clipboard unavailable. Please copy manually.'));
 }finally{temp.remove();previous?.focus({preventScroll:true});}
}
function addCopyButton(field){
 if(!field.isConnected||field.closest('.copy-box'))return;
 const box=document.createElement('span'),button=document.createElement('button');
 box.className='copy-box';button.type='button';button.className='copy-icon';
 const label=tr('複製文字','Copy text');
 button.title=button.ariaLabel=label;
 button.innerHTML='<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><g><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v9a1 1 0 0 0 1 1h1"/></g><path d="m4 12 5 5L20 6"/></svg>';
 let reset;
 button.onclick=async e=>{
  e.stopPropagation();e.preventDefault();
  try{
   await copyBoxText(field);
   button.classList.add('copied');button.title=button.ariaLabel=tr('已複製','Copied');
   clearTimeout(reset);reset=setTimeout(()=>{button.classList.remove('copied');button.title=button.ariaLabel=label;},1600);
  }catch(err){error(err);}
 };
 field.before(box);box.append(field,button);
}
function watchCopyBoxes(){
 const selector='textarea:not(.copy-buffer),pre,.proposal-text,input[id*="prompt"]:not([type=file]),input[id*="logo"]';
 const decorate=root=>{
  if(root.nodeType!==1||!root.isConnected||root.closest('.copy-box'))return;
  if(root.matches(selector))addCopyButton(root);
  else root.querySelectorAll(selector).forEach(addCopyButton);
 };
 decorate(document.body);
 new MutationObserver(changes=>{
  for(const change of changes)change.addedNodes.forEach(decorate);
 }).observe(document.body,{childList:true,subtree:true});
}
async function restartHub(){
 const bootstrap=await fetch('/api/bootstrap').then(r=>r.json());vm.token=bootstrap.token;
 const before=await fetch('/api/health').then(r=>r.json());
 await api('hub.restart_idle');
 vm.busy=true;
 $('#connection-text').textContent=I18N.t('Hub 重新啟動中…');
 try{
  for(let attempt=0;attempt<30;attempt++){
   await new Promise(resolve=>setTimeout(resolve,500));
   try{const next=await fetch('/api/health').then(r=>r.json());if(next.ok&&next.pid!==before.pid){location.reload();return;}}catch{}
  }
  throw Error(I18N.t('Hub 重啟尚未完成，請稍後重新載入頁面。'));
 }finally{vm.busy=false;}
}
async function busy(button,action){
 const disabled=button?.disabled,previousBusy=button?.getAttribute('aria-busy');
 if(button){button.disabled=true;button.setAttribute('aria-busy','true');}
 try{return await action();}catch(e){error(e);}
 finally{if(button){button.disabled=disabled;if(previousBusy===null)button.removeAttribute('aria-busy');else button.setAttribute('aria-busy',previousBusy);}}
}
function title(text,sub,action=''){return `<div class="title-row"><div><h1>${text}</h1><p class="muted">${sub}</p></div>${action}</div>`;}
function isVideo(a){return /\.(mp4|mov|mkv|webm|avi|m4v|ts)$/i.test(a.blob||a.name);}
function thumb(a,cl=''){return a.category==='ref_latents'?'<div class="audio-icon">Latent</div>':a.category==='ref_mods'?'<div class="audio-icon">RefMod</div>':a.category==='ref_voice'?I18N.t('<div class="audio-icon">音訊</div>'):isVideo(a)?`<img class="rollover ${cl}" loading="lazy" decoding="async" src="/media/thumb/${esc(a.id)}" data-preview-video="/media/asset/${esc(a.id)}" alt="${esc(a.name)}">`:`<img class="${cl}" loading="lazy" src="/media/thumb/${esc(a.id)}" alt="${esc(a.name)}">`;}
function assetById(id){for(const files of taskFiles.values())if(files.has(id))return files.get(id);return vm.assets.find(a=>a.id===id);}
function duration(a){const s=a.info?.streams?.find(s=>s.codec_type===(a.category==='ref_voice'?'audio':'video'));const n=Number(s?.duration||a.info?.format?.duration);return Number.isFinite(n)?I18N.tpl`${n.toFixed(1)} 秒`:'';}
async function refresh(){vm.state=await api('state');$('#connection').classList.add('online');$('#connection-text').textContent=I18N.t('調度器執行中');$('#freshness').textContent=I18N.t('更新 ')+new Date().toLocaleTimeString(I18N.locale(),{hour12:false});const n=vm.state.batches.filter(b=>['queued','running','cancelling'].includes(b.status)).length;$('#nav-count').textContent=n||'';}
async function loadAssets(){vm.assets=await api('assets.list');}
function go(page){if(vm.page==='compose'&&page!=='compose')saveComposePreferences();if(page==='compose'&&vm.page!=='compose')clearComposeSelection();vm.page=page;$('#new-task').disabled=page==='compose';$$('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+page));$('#breadcrumb').textContent=I18N.t('工作室 / ')+({queue:I18N.t('任務佇列'),gallery:I18N.t('生成畫廊'),stories:I18N.t('故事庫'),compose:I18N.t('建立任務'),assets:I18N.t('素材與提示詞'),machines:I18N.t('機器設定')}[page]||I18N.t('任務明細'));}
async function route(){const hash=location.hash.slice(1)||'queue';if(hash.startsWith('batch/')){go('queue');vm.batch=await api('batches.get',{id:hash.slice(6)});renderBatch();}else{vm.batch=null;vm.job=null;go(hash);if(['compose','assets','stories'].includes(hash))await loadAssets();if(hash==='compose')vm.templates=await api('comfy.templates');
 const reuse=vm.pendingReuse;vm.pendingReuse=null;
 if(hash==='compose'){
  vm.promptBatch=reuse?null:vm.pendingPrompts;
  vm.pendingPrompts=null;
  if(vm.promptBatch)vm.kind=vm.promptBatch.kind;
  if(vm.pendingOutput){
   const asset=vm.pendingOutput;vm.pendingOutput=null;
   vm.kind=asset.category==='ref_voice'?'lip':'upscale';
   const role=asset.category==='ref_pics'?'image':'source';
   taskFiles.set(role,new Map([[asset.id,asset]]));
   pickSet(role).add(asset.id);
  }
 }
 if(hash==='compose'&&reuse)return reuseCompose(reuse,!!reuse.all);
 render();}}
function render(){if(vm.page==='gallery')openGallery().catch(error);else if(vm.page==='stories')openStories().catch(error);else if(vm.page==='compose')renderCompose();else if(vm.page==='assets')renderAssets();else if(vm.page==='machines')renderMachines();else renderQueue();}
function renderQueue(){
 const batches=filteredBatches(), active=batches.filter(b=>['queued','running','cancelling'].includes(b.status));
 const drafts=batches.filter(b=>b.status==='draft');const done=batches.filter(b=>['succeeded','failed','cancelled'].includes(b.status));
 const pageSize=12,totalPages=Math.max(1,Math.ceil(done.length/pageSize));vm.resultPage=Math.min(Math.max(1,vm.resultPage),totalPages);const history=done.sort((a,b)=>(b.completed_at??b.created)-(a.completed_at??a.created)||b.created-a.created).slice((vm.resultPage-1)*pageSize,vm.resultPage*pageSize);
 const pager=I18N.tpl`<div class="pagination" aria-label="最近結果分頁"><button data-action="result-page" data-page="${vm.resultPage-1}" ${vm.resultPage===1?'disabled':''}>上一頁</button>${Array.from({length:totalPages},(_,i)=>i+1).filter(n=>n===1||n===totalPages||Math.abs(n-vm.resultPage)<=2).map((n,i,items)=>`${i&&n-items[i-1]>1?'<span>…</span>':''}<button data-action="result-page" data-page="${n}" class="${n===vm.resultPage?'active':''}" ${n===vm.resultPage?'aria-current="page"':''}>${n}</button>`).join('')}<button data-action="result-page" data-page="${vm.resultPage+1}" ${vm.resultPage===totalPages?'disabled':''}>下一頁</button><small>第 ${vm.resultPage} / ${totalPages} 頁 · 共 ${done.length} 組</small></div>`;
 const lane=m=>{const active=vm.state.batches.filter(x=>['queued','running','cancelling'].includes(x.status));const b=active.find(b=>b.machine===m.id&&['running','cancelling'].includes(b.status));const waiting=active.filter(x=>x.machine===m.id&&x!==b).length;return I18N.tpl`<section class="panel"><div class="machine-line"><div><div class="machine-name">${esc(m.name)}</div><small>${m.transport==='local'?I18N.t('Windows 本機'):esc(m.address)}</small></div><span class="badge">${m.paused?I18N.t('已暫停派單'):b?I18N.t('執行中'):m.health?.ok?I18N.t('已連線'):I18N.t('待檢查')}</span></div><div class="machine-state">${b?`<a href="#batch/${b.id}"><strong>${esc(b.name)}</strong></a><small>${Object.entries(b.counts).map(([s,n])=>`${states[s]} ${n}`).join(' · ')}</small>${batchMeter(b)}`:I18N.tpl`<strong>${m.paused?I18N.t('目前不派送新影片'):I18N.t('目前沒有執行任務')}</strong><small>${waiting} 組等待派送</small>`}</div><div class="actions"><button data-action="machine-pause" data-id="${m.id}" data-paused="${m.paused}">${m.paused?I18N.t('恢復派單'):I18N.t('暫停後續派單')}</button><button data-action="machine-check" data-id="${m.id}">檢查連線</button></div></section>`;};
 const rows=list=>list.length?list.map(b=>I18N.tpl`<div class="batch-row" data-group="${b.id}" draggable="${['draft','queued'].includes(b.status)}"><div><a class="batch-name" href="#batch/${b.id}">${esc(b.name)}</a><small>${esc(labels[b.kind])} · ${esc(vm.state.machines.find(m=>m.id===b.machine)?.name||b.machine)}</small>${b.completed_at?I18N.tpl`<small>結束時間 ${esc(new Date(b.completed_at*1000).toLocaleString(I18N.locale()))}</small>`:''}</div><div>${badge(b.status)}${b.cleanup?.status==='pending'?`<small title="${esc(b.cleanup.error||I18N.t('清除 log 與中間檔，保留最終輸出'))}">${b.cleanup.error?I18N.t('等待清理重試'):I18N.t('清理中')}</small>`:''}</div><div class="numeric">${batchMeter(b)}</div><div class="actions">${b.status==='draft'?I18N.tpl`<button data-action="enqueue" data-id="${b.id}" ${vlmBlocked(b.kind,b.machine)?'disabled':''}>送入排程</button>`:''}${['draft','queued'].includes(b.status)?I18N.tpl`<button data-action="move" data-id="${b.id}" data-dir="-1" aria-label="上移 ${esc(b.name)}">↑</button><button data-action="move" data-id="${b.id}" data-dir="1" aria-label="下移 ${esc(b.name)}">↓</button>`:''}<button data-action="delete" data-id="${b.id}">${['running','cancelling'].includes(b.status)?I18N.t('中斷工作'):['succeeded','failed','cancelled'].includes(b.status)?I18N.t('清除紀錄'):I18N.t('移除')}</button></div></div>`).join(''):I18N.t('<div class="empty">目前沒有任務。選好圖片與來源，先建立草稿再送入排程。</div>');
 $('#main').innerHTML=title(I18N.t('任務佇列'),I18N.tpl`${active.length} 組執行或排隊 · ${drafts.length} 組草稿待確認`)+I18N.tpl`${queueTools()}<div class="lanes">${vm.state.machines.map(lane).join('')}</div><section class="panel"><div class="section-head"><h2>待執行與執行中</h2><small>同一台機器逐組執行</small></div>${rows(active)}</section><section class="panel"><div class="section-head"><h2>草稿</h2><small>送出前可逐部修改最終 prompt</small></div>${rows(drafts)}</section><section class="panel"><div class="section-head"><h2>最近結果</h2><div class="actions"><small>${done.length} 組</small><button data-action="clear-completed" ${done.some(b=>b.status==='succeeded')?'':'disabled'}>清除已完成</button></div></div><p class="help">清除已完成只整理成功的工作；失敗／已中斷工作可逐組清除。清除紀錄、log 和中間檔，最終輸出保留在 results 資料夾。</p>${totalPages>1?pager:''}<div id="recent-results">${rows(history)}</div>${totalPages>1?pager:''}</section>`;
}
function vlmReady(m){return m?.vlm_enabled!==false&&m?.health?.vlm_ready===true;}
function canExpand(){return hasVlm();}
function hasVlm(){return vm.state.machines.some(vlmReady);}
function vlmBlocked(kind,machine){return (kind==='enhance_prompt'||taskCatalog[kind]?.adapter==='vlm')&&!vlmReady(vm.state.machines.find(m=>m.id===machine));}
function vlmHint(){return tr('選配 VLM 尚未啟用或檢查通過。可直接組合、編輯及送出提示詞。','Optional VLM unavailable. You can still combine, edit and submit prompts.');}
function vlmSettings(m){
 const label=m.vlm_enabled===false?tr('未啟用','Off'):vlmReady(m)?tr('可用','Ready'):tr('需檢查','Check required');
 return `<details class="vlm-guide"><summary>${tr('提示詞強化（選配）','Prompt enhancement (optional)')} · ${label}</summary>
 <p>${vlmHintForSetup()}</p>
 <p>Muse-Glimmer-1.5 30B · ${tr('素材庫基本描述、所有提示詞強化與 Ideogram JSON 共用同一模型。','One model for asset descriptions, all prompt enhancements and Ideogram JSON.')}</p>
 <p>${tr('VLM Python 需要 Pillow、psutil。請在工作目錄的 .hub/muse 放置 llama-server、muse.jinja 和 model-dir.txt，後者填寫模型資料夾的絕對路徑。','Install Pillow and psutil in VLM Python. Put llama-server, muse.jinja and model-dir.txt under .hub/muse in the worker root. Enter the absolute model directory in model-dir.txt.')}</p>
 <p>${tr('Windows 使用 Q5_K_P 和 Q8_0 視覺投影檔，GB10 使用 Q6_K_P 和 F16 視覺投影檔。儲存設定、安裝模型或更新 Tela 後會自動檢查。','Windows uses Q5_K_P with the Q8_0 projector. GB10 uses Q6_K_P with the F16 projector. Settings saves, model installs and Tela updates trigger a check automatically.')}</p></details>`;
}
function vlmHintForSetup(){return tr('只使用手寫或組合提示詞時，保持關閉即可。','Leave off for manual and template prompts.');}
function machineOptions(selected,onlyVlm=false){return vm.state.machines.filter(m=>!onlyVlm||vlmReady(m)).map(m=>`<option value="${m.id}" ${selected===m.id?'selected':''}>${esc(m.name)}${m.paused?I18N.t('（已暫停）'):''}</option>`).join('');}

function taskForm(){return taskCatalog[vm.kind]?.form||{fields:[],roles:{}};}
function taskField(name){return taskForm().fields.includes(name);}
function pickSet(which){return {image:vm.imageSet,secondary:vm.secondarySet,source:vm.sourceSet,voice:vm.voiceSet,first:vm.firstSet,last:vm.lastSet,canvas:vm.canvasSet,mask:vm.maskSet}[which];}
const composePreferences=new Map();
function preferenceFields(){return $$('input[id],select[id],textarea[id]',$('#main')).filter(x=>x.type!=='file'&&!x.matches('[data-pick]')&&!['task-kind','task-name','native-prompt','native-shots','native-refmods','latent-chain','initial-latent'].includes(x.id)&&!x.id.startsWith('reuse-')&&!x.id.startsWith('sheet-'));}
function saveComposePreferences(){
 const panel=$('.compose-settings');
 if(!panel||panel.dataset.kind!==vm.kind||panel.dataset.reused)return;
 if(vm.page!=='compose'||!$('#task-kind'))return;
 const values=Object.fromEntries(preferenceFields().map(x=>[x.id,{value:x.value,checked:x.checked}]));
 if(vm.kind.startsWith('ideogram'))values.profileDefaults=true;
 if(vm.kind==='facefix')values.sourceSizing=true;
 if(vm.kind==='facefix_pro')values.smallFaceDefaults=true;
 composePreferences.set(vm.kind,values);
 try{localStorage.setItem('telaHub.compose.'+vm.kind,JSON.stringify(values));}catch{}
}
function restoreComposePreferences(){
 let values=composePreferences.get(vm.kind);
 if(!values)try{values=JSON.parse(localStorage.getItem('telaHub.compose.'+vm.kind)||'{}');}catch{values={};}
 if(vm.kind.startsWith('ideogram')&&values?.['native-options']&&!values.profileDefaults){
  // Older builds persisted catalog file names, masking machine-specific defaults.
  try{
   const field=values['native-options'],opts=JSON.parse(field.value);
   for(const key of ['checkpoint','text_encoder','vae'])if(opts[key]===taskCatalog[vm.kind].defaults[key])delete opts[key];
   field.value=JSON.stringify(opts,null,2);values.profileDefaults=true;
  }catch{}
 }
 if(vm.kind==='facefix_pro'&&values&&!values.smallFaceDefaults){
  if(values['pro-max_face_px']?.value==='0')delete values['pro-max_face_px'];
  delete values['pro-vosr2'];
 }
 if(vm.kind==='facefix'&&values&&!values.sourceSizing){
  delete values['task-mp'];delete values['task-aspect'];
 }
 for(const x of preferenceFields())if(values?.[x.id]){
  if(x.id==='latent-upscaler')restoreLatentChoice(values[x.id].value);
  else x.value=values[x.id].value;
  if(x.type==='checkbox')x.checked=values[x.id].checked;
 }
 if($('#seed-mode'))$('#task-seed').disabled=$('#seed-mode').value!=='fixed';
}
function clearComposeSelection(){vm.carried=[];vm.customPrompt=null;resetTaskFiles();for(const key of ['imageSet','secondarySet','sourceSet','voiceSet','firstSet','lastSet','canvasSet','maskSet'])vm[key].clear();}
document.addEventListener('input',()=>saveComposePreferences());
document.addEventListener('change',e=>{if(e.target.id!=='task-kind'&&vm.page==='compose')saveComposePreferences();});
const taskFiles=new Map();
const fileExtensions={image:'.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff',source:'.mp4,.mov,.mkv,.webm,.avi,.m4v,.ts',voice:'.wav,.mp3,.flac,.m4a,.aac,.ogg,.opus,.aiff'};
function dropCategories(role){
 return taskForm().roles[role]?.categories||({canvas:['ref_pics','ref_char','ref_vids'],mask:['ref_masks'],refmod:['ref_mods']})[role]||['ref_pics','ref_char'];
}
function dropExtensions(category){
 return ({ref_vids:fileExtensions.source,ref_voice:fileExtensions.voice,ref_mods:'.safetensors',ref_latents:'.safetensors',ref_masks:fileExtensions.image+','+fileExtensions.source}[category]||fileExtensions.image).split(',');
}
function taskDrop(role){
 const categories=dropCategories(role);
 const multiple=role!=='mask'&&taskForm().roles[role]?.max!==1;
 const accept=[...new Set(categories.flatMap(category=>dropExtensions(category)))].join(',');
 const hint=accept.includes('.safetensors')&&role==='source'?(vm.kind==='extend'?tr('拖曳影片或 Latent 到這裡','Drop a video or latent here'):tr('依播放順序拖曳 Latent','Drop latents in playback order')):role==='mask'?I18N.t('拖曳一份遮罩到這裡'):role==='refmod'?tr('拖曳 RefMod 到這裡','Drop RefMod here'):accept===fileExtensions.voice?I18N.t('拖曳音訊到這裡'):accept===fileExtensions.source?I18N.t('拖曳影片到這裡'):accept===fileExtensions.image?I18N.t('拖曳圖片到這裡'):I18N.t('拖曳圖片或影片到這裡');
 return I18N.tpl`<label class="asset-drop task-drop" data-task-drop="${role}">
 <input type="file" data-task-files="${role}" accept="${accept}" ${multiple?'multiple':''}>
 <strong>${hint}</strong><span>選擇檔案</span>
 <small>${tr('可搭配下方素材。未勾選入庫時僅供任務使用。','Use with the assets below. Files stay task-only unless saved to the library.')}</small>
 <small role="status"></small></label>
 <div class="task-previews" aria-live="polite"></div>
 <label class="check"><input type="checkbox" data-save-upload="${role}" ${vm.kind.endsWith('_prompt')?'checked':''}>${tr('將新上傳的素材也加入素材庫','Also save new uploads to the library')}</label>`;
}
function pickAssets(categories,role){
 const allowed=categories.split(',');
 const items=new Map(vm.assets.filter(a=>allowed.includes(a.category)).map(a=>[a.id,a]));
 for(const files of taskFiles.values())for(const a of files.values())if(allowed.includes(a.category))items.set(a.id,a);
 return [...items.values()];
}
function resetTaskFiles(){
 for(const [role,files] of taskFiles)for(const id of files.keys())pickSet(role)?.delete(id);
 taskFiles.clear();
}
async function uploadFile(file,category,scope){
 const r=await fetch('/api/upload?'+new URLSearchParams({category,name:file.name,scope}),{method:'POST',headers:{'X-Hub-Token':vm.token},body:file});
 const d=await r.json();
 if(!r.ok)throw Error(d.error);
 return d.result;
}
async function addTaskFiles(role,files){
 if(!files.length)return;
 if(vm.uploading)throw Error(I18N.t('正在匯入素材，請稍候。'));
 const single=role==='mask'||taskForm().roles[role]?.max===1;
 if(single&&files.length>1)throw Error(tr('此區一次只能選取一份素材。','Select only one file here.'));
 const zone=$('[data-task-drop="'+role+'"]'),status=$('[role=status]',zone);
 const allowed=$('input',zone).accept.split(',');
 const save=$('[data-save-upload="'+role+'"]').checked;
 const entries=files.map(file=>{
  const ext=file.name.slice(file.name.lastIndexOf('.')).toLowerCase();
  if(!allowed.includes(ext))throw Error(I18N.t('檔案格式不適用於這個欄位。')+' '+file.name);
  const category=dropCategories(role).find(c=>dropExtensions(c).includes(ext));
  return {file,category};
 });
 const categories=dropCategories(role).join(',');
 const set=pickSet(role),staged=taskFiles.get(role)||new Map();
 const plan=$('[data-action=plan]');
 vm.uploading=true;plan.disabled=true;
 const preview=zone.nextElementSibling,urls=[];
 try{
  for(const {file} of entries){
   if(role==='refmod'||file.name.toLowerCase().endsWith('.safetensors'))continue;
   const url=URL.createObjectURL(file);urls.push(url);
   const media=isVideo(file)?`<video muted controls preload="metadata" src="${url}"></video>`:
    fileExtensions.voice.split(',').includes(file.name.slice(file.name.lastIndexOf('.')).toLowerCase())?
    `<audio controls src="${url}"></audio>`:`<img src="${url}" alt="">`;
   preview.insertAdjacentHTML('beforeend',`<article class="pick">${media}<span class="name">${esc(file.name)}</span></article>`);
  }
  preview.scrollTop=preview.scrollHeight;
  let i=0;
  for(const {file,category} of entries){
   status.textContent=I18N.tpl`正在匯入 ${++i} / ${files.length}：${file.name}`;
   const uploaded=await uploadFile(file,category,save?'library':'task');
   const asset=vm.assets.find(a=>a.id===uploaded.id)||uploaded;
   if(save&&!vm.assets.some(a=>a.id===asset.id))vm.assets.push(asset);
   if(!zone.isConnected)return;
   if(role==='refmod'){
    const list=$('#native-refmods');
    let opt=[...list.options].find(x=>x.value===asset.id);
    if(!opt){opt=new Option(asset.name,asset.id);list.add(opt);}
    opt.selected=true;staged.set(asset.id,asset);taskFiles.set(role,staged);
    continue;
   }
   if(single)set.clear();
   staged.delete(asset.id);
   staged.set(asset.id,asset);taskFiles.set(role,staged);set.add(asset.id);
  }
 }finally{
  urls.forEach(url=>URL.revokeObjectURL(url));
  vm.uploading=false;plan.disabled=false;status.textContent='';
  if(zone.isConnected){
   const panel=zone.closest('[data-role],.field');
   if(role!=='refmod'){
    preview.replaceChildren();
    $('.selection',panel).innerHTML=picks(categories,role);
   }
   const search=$('.pick-search',panel);
   search.value='';sortPicker($('.pick-sort',panel));filterPicker(search);
   if(['source','canvas'].includes(role)){updateCanvasControls();updateVoiceControls();}
   updatePairCount();
  }
 }
}
document.addEventListener('dragover',e=>{
 if(vm.page!=='compose'||![...e.dataTransfer.types].includes('Files'))return;
 e.preventDefault();
 const zone=e.target.closest('[data-task-drop]');
 e.dataTransfer.dropEffect=zone?'copy':'none';
 zone?.classList.add('dragging');
});
document.addEventListener('dragleave',e=>{
 const zone=e.target.closest('[data-task-drop]');
 if(zone&&!zone.contains(e.relatedTarget))zone.classList.remove('dragging');
});
document.addEventListener('drop',e=>{
 if(vm.page!=='compose'||!e.dataTransfer.files.length)return;
 e.preventDefault();
 const zone=e.target.closest('[data-task-drop]');
 if(!zone)return;
 zone.classList.remove('dragging');
 const files=[...e.dataTransfer.files];
 busy(null,()=>addTaskFiles(zone.dataset.taskDrop,files));
});
document.addEventListener('change',e=>{
 const input=e.target;
 if(!input.matches('[data-task-files]'))return;
 const files=[...input.files];input.value='';
 busy(null,()=>addTaskFiles(input.dataset.taskFiles,files));
});

function filterPicker(input){
 if(!input)return;
 const panel=input.parentElement,terms=input.value.toLowerCase().trim().split(/\s+/);
 let matches=0;
 for(const item of $$('.selection .pick,#native-refmods option',panel)){
  const checkbox=$('[data-pick]',item),a=assetById(checkbox?.value||item.value);
  const text=[a?.name,a?.description,a?.scene,a?.notes?.tags,a?.notes?.collection,item.textContent].join(' ').toLowerCase();
  item.hidden=!terms.every(term=>text.includes(term));
  if(!item.hidden)matches++;
  else $$('video,audio',item).forEach(x=>x.pause());
 }
 $('.no-match',panel).hidden=matches>0||!$('.selection .pick,#native-refmods option',panel);
}
function assetComparator(mode){
 const names=new Intl.Collator(I18N.locale(),{numeric:true,sensitivity:'base'});
 const seconds=a=>Number(a.info?.format?.duration||a.info?.streams?.find(s=>s.duration)?.duration)||0;
 return (a,b)=>{
  let diff=0;
  if(mode==='new'||mode==='old')diff=(b.created-a.created)*(mode==='old'?-1:1);
  if(mode==='usage'||mode==='most')diff=((a.usage_count||0)-(b.usage_count||0))*(mode==='most'?-1:1);
  if(mode==='rating')diff=(b.notes?.rating||0)-(a.notes?.rating||0);
  if(mode==='favorite')diff=Number(!!b.notes?.favorite)-Number(!!a.notes?.favorite);
  if(mode==='short'||mode==='long'){
   const x=seconds(a),y=seconds(b);
   diff=Number(!x)-Number(!y)||(mode==='short'?x-y:y-x);
  }
  return diff||names.compare(a.name,b.name)*(mode==='desc'?-1:1)||a.id.localeCompare(b.id);
 };
}
function sortPicker(sort){
 const panel=sort.parentElement,list=$('.selection,#native-refmods',panel),mode=sort.value;
 const assets=new Map(vm.assets.map(x=>[x.id,x]));
 for(const files of taskFiles.values())for(const a of files.values())assets.set(a.id,a);
 const items=[...list.children].map(el=>{
  const a=assets.get($('[data-pick]',el)?.value||el.value);
  return {el,a};
 }).filter(x=>x.a);
 const compare=assetComparator(mode);
 items.sort((x,y)=>compare(x.a,y.a));
 for(const {el} of items)list.append(el);
 list.scrollTop=0;
}
document.addEventListener('change',e=>{
 const sort=e.target;if(!sort.matches('.pick-sort'))return;
 sortPicker(sort);
 try{localStorage.setItem('telaHub.sort.'+vm.kind+'.'+(sort.parentElement.dataset.role||'refmod'),sort.value);}catch{}
});
function initPickerSearch(){
 for(const panel of $$('[data-role],.field:has(#native-refmods)',$('#main'))){
  const list=$('.selection,#native-refmods',panel);
  if(!list)continue;
  const name=$('h2,label',panel).textContent;
  if(list.id==='native-refmods')list.insertAdjacentHTML('beforebegin',taskDrop('refmod'));
  list.insertAdjacentHTML('beforebegin',`<select class="pick-sort" aria-label="${esc(name)} · ${tr('排序','Sort')}">
   ${opt('name',tr('名稱','Name'))}${opt('new',tr('入庫時間 · 新到舊','Newest first'))}${opt('usage',tr('使用紀錄 · 少到多','Least used'))}
   ${opt('most',tr('使用紀錄 · 多到少','Most used'))}${opt('short',tr('時長 · 短到長','Shortest first'))}${opt('long',tr('時長 · 長到短','Longest first'))}${opt('favorite',tr('收藏優先','Favorites first'))}</select>`);
  const sort=$('.pick-sort',panel);
  try{sort.value=localStorage.getItem('telaHub.sort.'+vm.kind+'.'+(panel.dataset.role||'refmod'))||'name';}catch{}
  sortPicker(sort);
  list.insertAdjacentHTML('beforebegin',`<input type="search" class="pick-search" aria-label="${esc(name)} · ${tr('搜尋素材','Search assets')}" placeholder="${tr('搜尋檔名、標記或描述','Search names, tags or descriptions')}"><small class="no-match" hidden>${tr('找不到符合的素材','No matching assets')}</small>`);
 }
}
document.addEventListener('input',e=>{if(e.target.matches('.pick-search'))filterPicker(e.target);});
function picks(category,which){
 const set=pickSet(which);
 const items=pickAssets(category,which);
 return items.map(a=>`<article class="pick">
 <label class="pick-choice">${pickThumb(a,which)}<span class="check"><input type="checkbox" data-pick="${which}" value="${a.id}" ${set.has(a.id)?'checked':''}><span class="name">${esc(a.name)}</span></span></label>
 ${packSummary(a,which)}
 <small>${a.task_only?I18N.t('任務專用')+' · ':''}${['ref_pics','ref_char'].includes(a.category)?(missingPromptFields(a).length?'<span class="prompt-missing">'+I18N.t('提示詞待補齊')+'</span>':I18N.t('已有提示詞')):duration(a)}${a.notes?.favorite?' ★':''}${' · '+tr('使用 ','Used ')+(a.usage_count||0)}</small>
 ${a.category==='ref_voice'?I18N.tpl`<audio controls preload="none" src="/media/asset/${a.id}" aria-label="播放 ${esc(a.name)}"></audio>`:`<button class="small" data-action="asset-preview" data-id="${a.id}">${a.category==='ref_latents'?tr('下載 Latent','Download latent'):/\.(png|jpe?g|webp|bmp)$/i.test(a.blob)?I18N.t('預覽圖片'):I18N.t('播放影片')}</button>`}</article>`).join('')||I18N.t('<div class="empty">尚無此類素材。到「素材與提示詞」匯入。</div>');
}
function mediaPanel(which,label,categories){return I18N.tpl`<section class="panel" data-role="${which}"><div class="section-head"><h2>${label}</h2><button data-action="clear-pick" data-which="${which}">清除選取</button></div>${which==='canvas'?I18N.t('<p class="help">可多選，每個原始素材分別生成。</p>'):I18N.t('<p class="help">選擇一個素材，可先預覽再勾選。</p>')}${taskDrop(which)}<div class="selection">${picks(categories,which)}</div></section>`;}
function canvasAsset(){const selected=[...(taskForm().canvas_role?vm.sourceSet:vm.canvasSet)].map(assetById);return selected.find(a=>a?.category==='ref_vids')||selected[0];}
function keyframePanel(which,title){
 return I18N.tpl`<section class="panel" data-role="${which}"><div class="section-head"><h2>${title}</h2><button data-action="clear-pick" data-which="${which}">清除選取</button></div><p class="help">可多選；依「首幀圖片 × 尾幀圖片」分別生成。同一張圖可同時作為首幀與尾幀；只選一側時逐張生成。</p>${taskDrop(which)}<div class="selection" role="group" aria-label="${which==='first'?I18N.t('首幀圖片'):I18N.t('尾幀圖片')}">${picks('ref_pics,ref_char',which)}</div></section>`;
}
// Reconstruct the editable form from the selected frozen job, including legacy jobs.
// A grouped task can also reuse all its input sets with this item's parameters.
async function reuseCompose({batch,job,fromGallery=false},all=false){
 const c=job.config,configs=all?batch.jobs.map(j=>j.config):[c];
 clearComposeSelection();
 vm.kind=c.kind;
 const roles=taskForm().roles,missing=[],known=new Map(vm.assets.map(a=>[a.id,a]));
 function add(role,id){if(id)pickSet(role).add(id);}
 for(const item of configs){
  const o=item.options||{};
  (item.images||[]).forEach((a,i)=>add(i&&roles.secondary?'secondary':'image',a.id));
  if(roles.source){
   add('source',item.source?.id);
   for(const ref of item.refs||[])if(['ref_vids','ref_latents'].includes(item.asset_map?.[ref.id]?.category))add('source',ref.id);
  }
  if(roles.voice){
   for(const ref of item.refs||[])if(item.asset_map?.[ref.id]?.category==='ref_voice'&&!ref.id.endsWith('~voice'))add('voice',ref.id);
   if(o.audio?.startsWith('asset:'))add('voice',o.audio.slice(6));
  }
  if(taskField('canvas'))add('canvas',o.canvas_id);
  add('first',o.first_frame_id);add('last',o.last_frame_id);add('mask',o.mask_id);
 }
 // assets.list omits temporary inputs and can still include a row whose file is gone.
 const rolesToCheck=['image','secondary','voice','source','first','last','canvas','mask'];
 const ids=new Set(rolesToCheck.flatMap(role=>[...pickSet(role)]));
 if(fromGallery)for(const id of [...Object.keys(c.asset_map||{}),...(c.options?.refmods||[])])if(!id.endsWith('~voice'))ids.add(id);
 const names=new Map(configs.flatMap(x=>[...(x.images||[]),x.source,...Object.values(x.asset_map||{})]).filter(Boolean).map(a=>[a.id,a.name]));
 const checks=[...ids].filter(id=>fromGallery||!known.has(id));
 for(let i=0;i<checks.length;i+=8){
  const results=await Promise.all(checks.slice(i,i+8).map(async id=>{
   try{return [id,await api('assets.read',{id})];}catch{return [id,null];}
  }));
  if(vm.page!=='compose'||vm.kind!==c.kind)return;
  for(const [id,asset] of results){
   if(!asset){
    for(const role of rolesToCheck)pickSet(role)?.delete(id);
    missing.push(names.get(id)||known.get(id)?.name||id);
    known.delete(id);
   }else if(!known.has(id)){
    for(const role of rolesToCheck)if(pickSet(role).has(id)){
     if(!taskFiles.has(role))taskFiles.set(role,new Map());
     taskFiles.get(role).set(id,asset);
    }
   }
  }
 }
 if(vm.page!=='compose')return;
 if(missing.length)vm.assets=vm.assets.filter(a=>known.has(a.id));
 renderCompose({batch,job,all,missing,fromGallery});
 window.scrollTo(0,0);
}
function fillReuse({batch,job,all,missing,fromGallery}){
 const c=job.config,o={...c.options},panel=$('.compose-settings');
 panel.dataset.reused='true';
 const put=(id,value)=>{
  const field=$('#'+id);
  if(!field||value==null)return;
  if(field.type==='checkbox')field.checked=!!value;
  else{
   if(id==='latent-upscaler')return restoreLatentChoice(value);
   if(id==='task-aspect'&&![...field.options].some(x=>x.value===value))field.add(new Option(value,value));
   field.value=value;
  }
 };
 const header=document.createElement('div');
 header.className='actions';
 header.textContent=fromGallery?tr('沿用這筆畫廊結果的設定與素材','Using this gallery result’s settings and inputs'):tr('沿用第 ','Using settings from item ')+(batch.jobs.findIndex(j=>j.id===job.id)+1)+tr(' 項設定','');
 if(batch.jobs.length>1){
  if(all)header.textContent+=tr(' · 已帶回整批素材，共 ',' · Inputs from the full batch, ')+batch.jobs.length+tr(' 項',' items');
  const toggle=document.createElement('button');
  toggle.textContent=all?tr('只帶回選取項目','Use selected item only'):tr('帶回整批素材','Use all batch inputs');
  toggle.onclick=()=>reuseCompose({batch,job},!all).catch(error);
  header.append(toggle);
 }
 panel.prepend(header);
 if(all&&taskField('segments')){
  const label=document.createElement('label');
  label.className='check';
  const check=document.createElement('input');
  check.type='checkbox';check.id='reuse-pairs';check.checked=true;check.batch=batch;
  check.onchange=updatePairCount;
  label.append(check,tr('保留原有配對，共用目前的設定與提示詞。取消勾選會重新交叉配對。','Keep original pairs with the current settings and prompt. Uncheck to make all combinations.'));
  header.after(label);
 }
 if(missing.length){
  const msg=document.createElement('p');msg.className='error-text';
  msg.textContent=tr('部分素材已刪除或無法讀取，其餘設定已保留。請重新選取缺少的素材。 ','Some inputs are unavailable. Select replacements. ')+missing.join(', ');
  header.after(msg);
 }
 if(taskField('segments')){
  panel.insertAdjacentHTML('beforeend','<div class="field"><label for="reuse-prompt">'+tr('最終 Prompt（清空後依素材重新組合）','Final prompt (clear to rebuild from assets)')+'</label><textarea id="reuse-prompt" rows="7"></textarea></div>');
  const timed=c.kind==='motion'&&/^\[Motion \d+ @\d+-\d+\]/m.test(c.prompt||'');
  put('reuse-prompt',timed&&all?'':c.prompt?.replace(/Performance and starting-pose priority: .*?(?:visual style and environment only|style and environment of <Picture 1>)\. *\n?/,'').trim());
  if(timed){
   const box=$('#reuse-prompt');
   box.motionSource=c.source.id;box.motionPicture=c.images[0].id;box.motionChunk=c.chunk_seconds;
   box.insertAdjacentHTML('afterend','<p class="help">'+tr('分段提示詞只適用於原本的圖片、影片與段長。整批帶回時會清空，請重新強化。','Timed cues are specific to one picture, guide and chunk length. Batch reuse clears them. Enhance again after replanning.')+'</p>');
  }
 }
 if(taskCatalog[c.kind].vram_budget_supported&&!c.comfy){
  panel.insertAdjacentHTML('beforeend',vramField('reuse-vram',vramValue(c)));
  delete o.vram_budget;
 }
 if(c.kind==='upscale'){
  panel.insertAdjacentHTML('beforeend','<div class="field"><label for="reuse-seed">Seed</label><input id="reuse-seed" type="number" min="0" max="4294967295"></div>');
  put('reuse-seed',c.seed);
 }
 const fields={
  'task-name':c.options?.preview_only?batch.name.replace(/^(遮罩預覽|Mask preview) · /,''):batch.name,'task-machine':batch.machine,'task-aspect':c.aspect_ratio,'task-mp':c.megapixels,
  'task-cpu':c.cpu,'task-chunk':c.chunk_seconds,'task-overlap':c.overlap_seconds??2*c.context_seconds,
  'task-performer':c.performer||c.prompt?.match(/camera movement of (.+?)\.\n/)?.[1],
  'task-pose':c.pose_priority??c.prompt?.includes('Performance and starting-pose priority:'),
  'task-tail':c.motion_tail??true,
  'task-seed':c.seed,'seed-mode':'fixed','native-prompt':c.prompt,'native-seconds':c.comfy?.seconds??c.seconds??Math.floor(c.frames*10/24)/10,
  'image-count':all?Math.min(100,batch.jobs.length):1,'native-shots':JSON.stringify(o.shots,null,2),'native-refmod-name':o.name,
  'native-audio':o.audio?.startsWith('asset:')?'selected':o.audio,
  'mask-mode':o.mask_id?'manual':o.auto_mask,'mask-prompt':o.mask_prompt,'sam3-threshold':o.sam3_threshold,
  'control-strength':o.control_strength,'control-start':o.control_start,'control-end':o.control_end,
  'initial-latent':o.initial_latent_id,'latent-chain':o.latent_chain?'on':'off','keep-latent':o.keep_latent?'on':'off','anchor-side':o.anchor_side||'auto',
  'prefix-noise':o.prefix_noise_aug,'latent-upscaler':o.latent_upscaler,'spark-warmup':o.spark_warmup,
  'decode-format':o.decode_format,'decode-overlap':o.decode_overlap,
  'anchor-frames':o.anchor_frames,'anchor-audio':o.anchor_audio?'on':'off','anchor-mode':o.soft_anchor?'soft':'hard',
  spectral:c.spectral||o.spectral||'off',snapback:o.snapback,workflow:c.comfy?.name,'comfy-port':c.comfy?.port,'gb-mode':c.comfy?.gb10
 };
 for(const [id,value] of Object.entries(fields))put(id,value);
 if($('#task-seed'))$('#task-seed').disabled=false;
 for(const option of $('#native-refmods')?.options||[])option.selected=o.refmods?.includes(option.value)||false;
 const loras=c.lora||o.lora||[],panelLora=$('#lora-panel');
 if(panelLora&&loras.every(x=>x==='none'||/^.+:[\d.e+-]+:(fold|branch)$/i.test(x))){
  const specs=loras.filter(x=>x!=='none').map(x=>x.match(/^(.+):([^:]+):(fold|branch)$/));
  panelLora.open=specs.length>0;
  panelLora.available=specs.map(([,path])=>({name:path,path}));
  for(const [,file,strength,mode] of specs){
   addLoraRow();
   const row=$('#lora-rows').lastElementChild;
   $('select',row).value=file;$('input',row).value=strength;$('.lora-mode',row).value=mode;
  }
  delete o.lora;
 }
 for(const key of ['first_frame_id','last_frame_id','mask_id','canvas_id','auto_mask','mask_prompt','sam3_threshold','shots','audio','refmods','spectral','snapback','anchor_frames','anchor_audio','soft_anchor','control_strength','control_start','control_end','name'])delete o[key];
 for(const key of ['initial_latent_id','latent_chain','keep_latent','anchor_side','prefix_noise_aug','latent_upscaler','spark_warmup','decode_format','decode_overlap'])delete o[key];
 if(c.kind==='character_designer')delete o.designer;
 if(c.kind==='native_long_video'){
  if(o.latent_lengths)put('native-seconds',Math.floor(c.frames*10/24)/10);
  put('target-segments',c.window_planning?.target_segments);
  // Reuse the intent, not the old GPU's computed dimensions.
  if(c.window_planning||!o.latent_lengths&&o.window_frames===141&&o.window_overlap===39){
   delete o.window_frames;delete o.window_overlap;
  }
 }
 if(c.kind==='facefix_pro'){
  for(const key of proFields){put('pro-'+key,c.options[key]);delete o[key];}
  if(job.status==='succeeded'&&!all)panel.dataset.tracking=job.id;
  delete o.tracking_id;delete o.preview_only;
 }
 put('native-options',JSON.stringify(c.comfy?{}:o,null,2));
}
function mountPromptBatch(){
 const batch=vm.promptBatch,editor=$('#native-prompt');
 if(!batch||!editor)return;
 const box=document.createElement('div');
 box.className='prompt-batch';
 editor.closest('.field').before(box);
 box.innerHTML=`<div class="section-head"><strong>${tr('已匯入提示詞','Imported prompts')} · ${batch.rows.length}</strong>
 ${btn('clear-prompts',tr('改用單一提示詞','Use current prompt only'))}</div>
 <label>${tr('選擇要編輯的提示詞','Select a prompt to edit')}
 <select data-prompt-index>${batch.rows.map((x,i)=>opt(i,(i+1)+' · '+x.name,i===batch.index)).join('')}</select></label>
 ${vm.kind==='native_long_video'&&batch.rows.length>1?`<label class="check"><input type="checkbox" data-chain-prompts ${batch.chain?'checked':''}>${tr('依序續接成一部影片','Chain into one video')}</label>
 <label data-beat-wrap>${tr('此段秒數','Seconds for this segment')}<input data-beat-seconds type="number" min="0.2" max="600" step="0.1"></label>`:''}
 <small class="help" data-prompt-note></small>`;
 function show(){
  const item=batch.rows[batch.index];
  editor.value=item.positive;
  const seconds=$('[data-beat-seconds]',box);
  if(seconds){
   seconds.value=item.seconds;
   $('[data-beat-wrap]',box).hidden=!batch.chain;
   for(const id of ['#native-seconds','#target-segments'])$(id).closest('.field').hidden=batch.chain;
  }
  $('[data-prompt-note]',box).textContent=batch.chain
   ?tr('每則對應一段。Latent 依各段秒數續接，原生視窗採平均段長。','One segment per prompt. Latent follows segment durations. Native windows use the mean duration.')
   :tr('每則提示詞分開生成，共用下方素材與設定。修改只影響本次任務。','Each prompt runs separately with the shared assets and settings. Edits apply to this batch only.');
 }
 box.onchange=e=>{
  if(e.target.matches('[data-beat-seconds]'))return;
  itemFromEditor();
  if(e.target.matches('[data-prompt-index]'))batch.index=Number(e.target.value);
  if(e.target.matches('[data-chain-prompts]'))batch.chain=e.target.checked;
  show();updatePairCount();
 };
 function itemFromEditor(){batch.rows[batch.index].positive=editor.value;}
 editor.addEventListener('input',itemFromEditor);
 box.oninput=e=>{if(e.target.matches('[data-beat-seconds]'))batch.rows[batch.index].seconds=e.target.valueAsNumber;};
 show();
}
function applyPromptBatch(request){
 const batch=vm.promptBatch;
 if(!batch||!$('#native-prompt'))return;
 batch.rows[batch.index].positive=$('#native-prompt').value;
 const invalid=batch.rows.findIndex(x=>!x.positive.trim()||batch.chain&&!(x.seconds>=.2&&x.seconds<=600));
 if(invalid!==-1)throw Error(tr('請檢查提示詞及秒數','Check prompt and duration')+' #'+(invalid+1));
 delete request.prompt;
 request.prompts=batch.rows.map(x=>x.positive);
 if(batch.chain){
  request.prompt_seconds=batch.rows.map(x=>x.seconds);
  delete request.seconds;delete request.target_segments;
 }
}
// Keep the original role across intermediate tasks (e.g. last frame → image → last frame).
// Only the assigned sets are used by the planner and output counts.
function rememberInputs(){
 const selected=selectedInputs();
 const current=new Map();
 for(const [role,,ids] of selected)for(const id of ids)current.set(role+':'+id,{id,preferred:role,role});
 const kept=[],unused=[];
 for(const item of vm.carried||[]){
  if(!item.role)unused.push(item);
  else if(current.delete(item.role+':'+item.id))kept.push(item);
 }
 // Checking an unused file in a picker promotes it, without a second tray entry.
 const added=new Set([...current.values()].map(item=>item.id));
 vm.carried=kept.concat([...current.values()],unused.filter(item=>!added.has(item.id))).filter(item=>assetById(item.id));
}
function assignInputs(keepCurrent=false){
 const specs={...taskForm().roles};
 for(const key of ['image','secondary','source','voice','first','last','canvas','mask'])pickSet(key).clear();
 if(taskField('canvas'))specs.canvas={categories:dropCategories('canvas'),max:10000};
 if(taskField('canvas')||taskField('face_mask'))specs.mask={categories:['ref_masks'],max:1};
 if(taskField('keyframes'))specs.first=specs.last={categories:['ref_pics','ref_char'],max:10000};
 if(taskField('refmods'))specs['native-refmods']={categories:['ref_mods']};
 if(taskCatalog[vm.kind].latent_options?.fields.includes('latent_chain'))specs['initial-latent']={categories:['ref_latents'],max:1};
 if(keepCurrent&&specs.voice&&$('#native-audio')?.value==='selected'&&taskCatalog[vm.kind].batch!=='image_voice')
  specs.voice={...specs.voice,max:1};
 const assigned=new Map(Object.keys(specs).map(role=>[role,pickSet(role)||new Set()]));
 let total=0;
 for(const item of vm.carried){
  const asset=assetById(item.id);
  const current=item.role;
  item.role=null;
  if((vm.kind==='refmod_build'&&total>=256)||(vm.kind==='upscale'&&total>=10000))continue;
  const roles=keepCurrent&&current?[current]:[item.preferred,'canvas','image','secondary','source','voice','first','mask','native-refmods','initial-latent'];
  for(const role of roles){
   const spec=specs[role],set=assigned.get(role);
   if(!spec?.categories.includes(asset.category)||set.size>=(spec.max??Infinity)||set.has(item.id))continue;
   const pair=({first:'last',last:'first',image:'source',source:'image'})[role];
   if(pair&&(taskField('keyframes')||taskField('segments')||taskCatalog[vm.kind].batch==='face_video')&&
      (set.size+1)*Math.max(1,pickSet(pair).size)>10000)continue;
   if(role==='initial-latent'&&!(asset.info.frames>=39))continue;
   if(role==='secondary'&&vm.imageSet.has(item.id))continue;
   set.add(item.id);item.role=role;total++;break;
  }
 }
}
function restoreInputSelects(){
 for(const {role,id} of vm.carried||[]){
  if(!role||pickSet(role))continue;
  const option=[...$('#'+role).options].find(o=>o.value===id);
  if(option)option.selected=true;
 }
}
function switchTask(kind){
 const batch=vm.promptBatch;
 if(batch){
  batch.rows[batch.index].positive=$('#native-prompt').value;
  if(!taskCatalog[kind].form?.fields.includes('prompt')){
   if(!confirm(tr('此工作不支援匯入提示詞。要放棄本次匯入嗎？','This workflow has no prompt field. Discard imported prompts?'))){$('#task-kind').value=vm.kind;return;}
   vm.promptBatch=null;
  }else batch.chain=false;
 }
 saveComposePreferences();
 const field=$('#native-prompt')||$('#reuse-prompt'),task=taskCatalog[vm.kind];
 if(batch)vm.customPrompt=null;
 else if(field){
  const defaults=[task.prompt_template,task.prompt_template_locked,field.defaultValue];
  vm.customPrompt=field.value.trim()&&!defaults.includes(field.value)?field.value:null;
 }
 rememberInputs();
 vm.kind=kind;
 assignInputs();
 renderCompose();
}
function renderCompose(reuse=null){
 if(taskCatalog[vm.kind]?.adapter==='vlm'&&!hasVlm())vm.kind='motion';
 const machine=reuse?.batch.machine||'local';
 const form=taskForm(),kind=vm.kind,vlm=kind.endsWith('_prompt'),native=taskCatalog[kind]?.adapter!=='segments'&&!vlm;
 const ratios=[['9:16',I18N.t('9:16 · Portrait 直式')],['16:9',I18N.t('16:9 · Landscape 橫式')],['1:1',I18N.t('1:1 · 正方形')],['3:4',I18N.t('3:4 · 直式')],['4:3',I18N.t('4:3 · 橫式')],['2:3',I18N.t('2:3 · 直式')],['3:2',I18N.t('3:2 · 橫式')],['21:9',I18N.t('21:9 · 超寬')],['original',I18N.t('沿用原始素材比例')]];
 const resolution=taskField('resolution')?I18N.tpl`<div class="form-grid"><div class="field"><label for="task-mp">輸出像素上限（MP）</label><input id="task-mp" type="number" min="0.1" max="32" step="0.1" value="${taskCatalog[kind]?.megapixels_default||1.2}" list="mp-options"><datalist id="mp-options">${[0.3,0.5,0.8,1,1.2,1.5,2,3,4,8].map(n=>`<option value="${n}">`).join('')}</datalist></div><div class="field"><label for="task-aspect">長寬比</label><select id="task-aspect">${ratios.map(([v,t])=>`<option value="${v}">${t}</option>`).join('')}</select></div></div><p class="help">保持所選比例，以裁切處理、不拉伸；Canvas 與遮罩使用相同變換。實際尺寸會列在草稿。</p>`:'';
 const segments=taskField('segments')?I18N.tpl`<div class="form-grid"><div class="field"><label for="task-overlap">多段重疊秒數</label><input id="task-overlap" type="number" min="0" max="10" step="0.5" value="3"></div><div class="field"><label for="task-chunk">每段主體長度（秒）</label><input id="task-chunk" type="number" min="1" max="60" value="10"></div></div><p class="help">重疊提供前後上下文，拼接時裁掉，不會延長成片。</p>`:'';
 const seed=taskField('seed')?I18N.tpl`<div class="form-grid"><div class="field"><label for="seed-mode">每項輸出的 seed</label><select id="seed-mode"><option value="random">隨機（預設）</option><option value="fixed">固定</option></select></div><div class="field"><label for="task-seed">固定 seed</label><input id="task-seed" type="number" min="0" max="4294967295" value="42" disabled></div></div>`:'';
 const performer=taskField('performer')?I18N.t('<div class="field"><label for="task-performer">動作來源的人物</label><input id="task-performer" value="the main performer in &lt;Video 1&gt;"></div>'):'';
 const pose=taskField('pose')?I18N.t('<label class="check"><input id="task-pose" type="checkbox" checked>以參考影片的起始姿勢、動作與攝影角度為優先</label>')+
  '<label class="check"><input id="task-tail" type="checkbox" checked>'+tr('從上一段尾畫面延續動作','Continue motion from the previous segment')+'</label><p class="help">'+tr('第二段起，原圖固定人物與場景，前段尾圖引導姿勢。重疊秒數由接縫兩側平分。','From segment two, the original sets identity and scene, and the previous tail guides pose. Overlap is split equally at each join.')+'</p>':'';
 const keyframes=taskField('keyframes')?keyframePanel('first',kind==='keyframe_video'?I18N.t('首幀圖片（首尾至少選一張）'):I18N.t('首幀圖片（可選）'))+keyframePanel('last',I18N.t('尾幀圖片（可選）')):'';
 const selectors=keyframes+(taskField('canvas')?mediaPanel('canvas',I18N.t('原始圖片／影片（必選）'),'ref_pics,ref_char,ref_vids'):'')+Object.entries(form.roles).map(([key,r])=>`<section class="panel" data-role="${key}"><div class="section-head"><h2>${esc(r.label)}</h2>${r.max===1?I18N.tpl`<button data-action="clear-pick" data-which="${key}">清除選取</button>`:I18N.tpl`<button data-action="pick-all" data-which="${key}" data-category="${r.categories.join(',')}">${tr("全選／清除可見項目","Select / clear visible")}</button>`}</div>${r.max===1?I18N.t('<p class="help">最多選一個。</p>'):''}${taskDrop(key)}<div class="selection">${picks(r.categories.join(','),key)}</div></section>`).join('')+((taskField('canvas')||taskField('face_mask'))?mediaPanel('mask',I18N.t('手動遮罩（白色重畫、黑色保留）'),'ref_masks'):'');
 $('#main').innerHTML=title(I18N.t('建立任務'),I18N.t('選擇素材，檢查最終 prompt 後再執行。'))+I18N.tpl`<section class="panel compose-settings" data-kind="${kind}"><div class="form-grid"><div class="field"><label for="task-kind">生成工作</label><select id="task-kind">${Object.entries(labels).filter(([k])=>taskCatalog[k]&&taskCatalog[k].adapter!=='maintenance').map(([k,v])=>`<option value="${k}" ${taskCatalog[k].adapter==='vlm'&&!hasVlm()?'disabled':''} ${k===kind?'selected':''}>${v}</option>`).join('')}</select></div><div class="field"><label for="task-machine">執行機器</label><select id="task-machine">${machineOptions(machine,vlm)}</select></div></div><div class="field"><label for="task-name">任務組名稱</label><input id="task-name" placeholder="例如：新角色舞蹈測試"></div>
 ${vlm?I18N.t('<p class="help">同一批圖片共用一次本地 VLM 載入。</p><label class="check"><input id="task-cpu" type="checkbox">使用 CPU 生成提示詞</label>'):resolution+segments+seed+performer+pose+extraSettings(kind)+(native?nativeSettings(kind):'')+loraPanel(kind)}</section>
 ${selectors||taskField('refmods')||vm.carried?.length?`<section id="selected-inputs" class="panel section"><h2 id="selected-count"></h2><div class="selected-list"></div></section>`:''}
 <div class="selectors section">${selectors}</div><div class="compose-foot"><div><div id="selected-total" aria-live="polite"></div><span class="compose-count" id="pair-count">0</span><div class="count-line" id="pair-formula"></div></div>${kind==='facefix_pro'?btn('pro-preview',tr('僅生成遮罩／預覽追蹤結果','Mask only / preview tracking')):''}<button class="primary" data-action="plan">建立草稿，查看最終設定 →</button></div>`;
 if($('#native-audio')&&taskCatalog[kind]?.defaults.audio==='forced')$('#native-audio').value='forced';
 initPickerSearch();
 if(packVoiceTask())$('[data-role=voice] .section-head').insertAdjacentHTML('afterend',
  `<label class="check"><input type="checkbox" id="pack-voice" checked>${tr('未另選音訊時，使用素材包的聲音作為音色參考','Use pack voices when no other audio is selected')}</label>`);
 if(kind.startsWith('ideogram')){
  $('#task-aspect').value='1:1';
  $('#task-mp').max='16.77';
  $('#native-prompt').nextElementSibling.textContent=kind==='ideogram'?tr('用雙引號標示海報上要印出的原文。','Quote the exact lettering to print.'):tr('請依序說明各張圖片提供的元素，以及要保留的細節。','Describe the role of each image and what to preserve.');
 }
 if(['extend','controlnet'].includes(kind))$('#task-aspect').value='original';
 if(['facefix','facefix_pro'].includes(kind)){
  const mp=$('#task-mp');
  mp.value=mp.defaultValue='';
  mp.placeholder=tr('沿用原素材像素','Original pixel count');
  $('#task-aspect').value='original';
  mp.closest('.form-grid').nextElementSibling.textContent=tr(
   'MP 留空沿用每部影片的像素數，輸入數值可另設上限。長寬比可獨立調整，兩者皆沿用時保留原尺寸。',
   'Leave MP blank to use each source’s pixel count, or enter a limit. Aspect ratio is independent. Leave both at their defaults to keep the original dimensions.');
 }
 if(kind==='controlnet')$('#native-audio').value='none';
 if(!reuse){
  restoreComposePreferences();
  if($('#latent-chain')){
   setLongVideoDefault();
   if($('#latent-chain').value==='on'&&['forced','selected'].includes($('#native-audio').value))$('#native-audio').value='generate';
  }
  restoreInputSelects();
  if(vm.customPrompt&&!vm.promptBatch){
   if(taskField('segments'))$('.compose-settings').insertAdjacentHTML('beforeend',
    '<div class="field"><label for="reuse-prompt">'+tr('最終 Prompt（清空後依素材重新組合）','Final prompt (clear to rebuild from assets)')+'</label><textarea id="reuse-prompt" rows="7"></textarea></div>');
   const prompt=$('#native-prompt')||$('#reuse-prompt');
   if(prompt)prompt.value=vm.customPrompt;
  }
 }else fillReuse(reuse);
 if(reuse&&$('#pack-voice'))$('#pack-voice').checked=reuse.job.config.pack_voice!==false;
 mountPromptBatch();
 if(vlm&&!$('#task-machine').value)$('#task-machine').selectedIndex=0;
 syncExtraSettings();
 if($('#lora-panel'))$('#lora-panel').hidden=!!$('#workflow')?.value;
 if(kind==='character_designer')initSheet(reuse?.job.config);
 if(kind==='upscale'){restoreUpscale();syncScale();}
 updateCanvasControls();updateMaskControls();updateVoiceControls();updatePairCount();updatePictureTokens();
}
const proFields=['face_target','max_face_px','crop_mp','crop_scale','steps','denoise','blend_px','mask_prompt','sam3_threshold','face_vae','split_scenes','vosr2'];
function restoreLatentChoice(value){
 const menu=$('#latent-upscaler');
 menu.value=value;
 if(menu.selectedIndex<0){
  menu.value='custom';
  $('#latent-custom').value=value;
 }
}
function extraSettings(kind){
 const field=(id,label,inner)=>`<div class="field"><label for="${id}">${label}</label>${inner}</div>`;
 const select=(id,title,items)=>field(id,title,`<select id="${id}">${items.map(([key,label])=>opt(key,label)).join('')}</select>`);
 const number=(id,title,value,min,max,step)=>field(id,title,`<input type="number" id="${id}" value="${value}" min="${min}" max="${max}" step="${step}">`);
 let html='';
 if(kind==='character_designer')return sheetForm();
 if(kind==='facefix_pro'){
  html+=`<h2>FaceFix Pro</h2><p class="help">${tr('先追蹤人臉，依鏡頭放大局部再以 SAM3 分割。原片無可靠人臉的區段保留原畫面。','Track the face, crop per shot and segment with SAM3. Untracked frames keep the original picture.')}</p><div class="form-grid">`
   +select('pro-face_target',tr('主角選擇','Subject'),[['reference',tr('參考圖匹配','Match reference')],['center',tr('畫面中央','Closest to center')],['largest',tr('最大人臉','Largest face')]])
   +field('pro-mask_prompt',tr('SAM3 偵測提示詞','SAM3 prompt'),'<input type="text" id="pro-mask_prompt" value="face of the main character">')
   +number('pro-sam3_threshold',tr('偵測門檻','Detection threshold'),.5,.01,.99,.01)
   +number('pro-crop_scale',tr('方形裁切範圍（臉部倍數）','Square crop / face size'),2,1.4,4,.1)
   +number('pro-crop_mp',tr('局部修復解析度（MP）','Crop MP'),1,.25,2,.05)
   +number('pro-max_face_px',tr('臉部高度上限（px，0 不限）','Face height limit (px, 0 for all)'),200,0,8192,1)
   +number('pro-denoise',tr('重繪強度（Beta）','Denoise (Beta)'),.4,.01,1,.01)
   +number('pro-steps',tr('有效採樣步數','Sampling steps'),8,1,32,1)
   +number('pro-blend_px',tr('合成羽化（局部 px）','Blend feather (crop px)'),50,0,128,1)
   +select('pro-face_vae','Video VAE',[['fp16','FP16'],['machine',tr('沿用機器設定','Machine default')]])
   +`<label class="check"><input type="checkbox" id="pro-split_scenes" checked>${tr('自動分鏡','Detect cuts')}</label>
   <label class="check"><input type="checkbox" id="pro-vosr2" checked>${tr('VOSR2 1× 局部增強（選配）','VOSR2 1× crop detail (optional)')}</label></div>
   <p class="help">${tr('保護近景可設定臉部高度上限，超過上限的 75% 後漸弱，達上限保留原臉。需要 ComfyUI Python、InsightFace antelopev2 與 SAM3.1。未安裝 ComfyUI-VOSR2 時請取消勾選局部增強。遮罩預覽不執行 H3。完成後可從結果沿用追蹤，另建修復草稿。','To protect close-ups, set a height limit. Blending fades from 75% to 100% of the limit. Requires ComfyUI Python, InsightFace antelopev2 and SAM3.1. Disable crop enhancement if ComfyUI-VOSR2 is unavailable. Preview skips H3. Reuse the tracking from a finished preview to plan a repair.')}</p>`;
 }
 if(taskField('spectral'))html+=select('spectral','Spectral Tracing',[
  ['off',tr('關閉','Off')],['on',tr('開啟 · 保留參考細節','On · preserve reference detail')],['speed',tr('加速 · 同時縮減參考','Speed · reduce references too')]]);
 if(kind==='ideogram_edit')html+=select('snapback',tr('背景鎖定','Snapback'),[
  ['off',tr('關閉 · 多圖融合或風格轉換','Off · fusion or restyling')],['on',tr('開啟 · 沿用主圖原尺寸','On · use original dimensions')]]);
 if(kind==='controlnet')html+=number('control-strength',tr('控制強度','Strength'),1,0.01,10,0.01)
  +number('control-start',tr('開始比例','Start fraction'),0,0,1,0.01)+number('control-end',tr('結束比例','End fraction'),1,0,1,0.01);
 const fields=taskCatalog[kind]?.latent_options?.fields||[];
 if(fields.includes('latent_chain'))html+=select('latent-chain',tr('長影片生成方式','Long video method'),[
  ['on',tr('Latent 逐段續接 · 0.6.1','Latent chain · 0.6.1')],['off',tr('原生重疊視窗','Native windows')]])
  +'<small>'+tr('逐段保留片尾，最後一次解碼。適用生成音訊或靜音。','Carry each tail forward and decode once. Use generated audio or silence.')+'</small>';
 if(fields.includes('latent_chain'))html+=field('initial-latent',tr('從已儲存的片尾續接（選填）','Start from a saved tail (optional)'),
  '<select id="initial-latent">'+opt('',tr('從頭生成','Start fresh'))+pickAssets('ref_latents','source').filter(a=>a.info.frames>=39).map(a=>opt(a.id,a.name+' · '+a.info.size)).join('')+'</select>')
  +'<small>'+tr('選取後沿用原尺寸，輸出含上一段最後 39 幀。','Inherits source dimensions. Includes the last 39 frames.')+'</small>';
 if(fields.includes('keep_latent'))html+=select('keep-latent',tr('保留可續接檔案','Keep reusable latent'),[
  ['off',tr('只保存成品','Final media only')],['on',tr('另存 .safetensors','Also save .safetensors')]]);
 if(fields.includes('prefix_noise_aug'))html+=number('prefix-noise',tr('銜接噪聲 · 鎖定模式','Prefix noise · locked anchors'),0,0,.5,.01);
 if(fields.includes('latent_upscaler'))html+='<details><summary>'+tr('兩階段 Latent 放大','Two-stage latent upscale')+'</summary>'
  +select('latent-upscaler',tr('放大模型','Upscaling model'),[
   ['',tr('關閉','Off')],...taskCatalog[kind].latent_options.upscalers.map(m=>[m.spec,m.label+' · 2×']),
   ['custom',tr('自訂模型或參數','Custom model or modifiers')]])
  +field('latent-custom',tr('工作機檔名或路徑與參數','Worker filename or path with modifiers'),'<input id="latent-custom" placeholder="model.safetensors:6+2:x2">')
  +'<small id="latent-note"></small>'
  +'<small>'+tr('輸出像素上限（MP）套用於最終成品。選擇 2× 時，第一階段以約一半的寬、高生成，再放大至目標尺寸。','The MP cap applies to the final output. At 2×, stage one uses roughly half the target width and height.')+'</small>'
  +number('spark-warmup',tr('第二階段 Spark 預熱比例','Stage 2 Spark warmup'),'',0,1,.01)
  +'<small>'+tr('預熱需指定第二階段，例如 :6+2 或 :denoise=0.3。請關閉 Latent 另存。','Warmup needs a second pass such as :6+2 or :denoise=0.3. Disable latent export.')+'</small></details>';
 if(kind==='latent_decode')html+=select('decode-format',tr('輸出格式','Output'),[['mp4','MP4'],['safetensors',tr('合併 Latent（CPU）','Merged latent (CPU)')],['png',tr('PNG（單張）','PNG (still)')]])
  +field('decode-overlap',tr('重疊幀數（auto 或 5、22、39…）','Overlap frames (auto or 5, 22, 39…)'),'<input id="decode-overlap" value="auto">')
  +'<small>'+tr('進階設定可用 decode_overlaps 逐段指定，例如 [39,22]。','Override individual joins in advanced settings with decode_overlaps, e.g. [39,22].')+'</small>';
 if(kind==='extend')html+=select('anchor-side',tr('取用來源位置','Source anchor'),[['auto',tr('自動 · 影片取片頭，Latent 取片尾','Auto · video head, latent tail')],['head',tr('片頭','Head')],['tail',tr('片尾','Tail')]])
  +number('anchor-frames',tr('沿用幀數','Anchor frames'),39,1,14400,1)
  +select('anchor-audio',tr('開頭聲音','Opening audio'),[['off',tr('重新生成','Regenerate')],['on',tr('沿用原聲','Keep original')]])
  +select('anchor-mode',tr('續接方式','Conditioning'),[['hard',tr('鎖定開頭','Locked')],['soft',tr('柔性參考 · 任意幀數','Soft · arbitrary length')]]);
 return html+`<p class="notice" id="version-warning" hidden>${tr('此功能需要 Tela 0.5.25 或更新版本。請先更新這台機器，或改選其他執行機器。','Requires Tela 0.5.25 or newer. Update this worker or choose a different one.')}</p>`;
}
function defaultLatentChain(machineId){
 const m=vm.state.machines.find(m=>m.id===machineId);
 const v=[m?.engine_version,m?.tela,m?.health?.checks?.tela?.detail].map(s=>s?.match(/(\d+)\.(\d+)\.(\d+)/)).find(Boolean);
 return taskCatalog.native_long_video?.defaults.latent_chain&&(!v||+v[1]>0||+v[2]>6||+v[2]===6&&+v[3]>=1);
}
function setLongVideoDefault(){
 const mode=$('#latent-chain');
 if(mode&&!mode.dataset.manual&&!$('.compose-settings')?.dataset.reused)
  mode.value=defaultLatentChain($('#task-machine').value)&&!$('#workflow')?.value?'on':'off';
}
function syncExtraSettings(){
 const upscaler=$('#latent-upscaler');
 if(upscaler){
  const value=upscaler.value,custom=value==='custom';
  $('#latent-custom').closest('.field').hidden=!custom;
  $('#spark-warmup').disabled=!value;
  $('#latent-note').textContent=value&&!custom?(value.startsWith('taomate_')?
   tr('自動載入配套的 RefVSR LoRA。','Loads the RefVSR LoRA automatically.'):
   tr('第二階段降噪 0.3。','Stage 2 denoise 0.3.'))+
   tr(' 可在機器設定的「檢查與安裝模型」下載。',' Download via Check and install models in Machines.'):'';
 }
 const tail=$('#initial-latent');
 if(tail)tail.disabled=$('#latent-chain').value!=='on';
 const snap=$('#snapback');
 if(snap)for(const id of ['#task-mp','#task-aspect'])$(id).disabled=snap.value==='on';
 if($('#spectral'))$('#spectral').closest('.field').hidden=!!$('#workflow')?.value;
 const m=vm.state.machines.find(m=>m.id===$('#task-machine')?.value);
 const modern=vm.kind==='latent_decode'||$('#latent-chain')?.value==='on'||$('#keep-latent')?.value==='on'||(!tail?.disabled&&tail?.value)||
  ($('#anchor-side')&&$('#anchor-side').value!=='auto')||$('#prefix-noise')?.valueAsNumber>0||$('#latent-upscaler')?.value.trim()||
  (vm.kind==='extend'&&assetById([...vm.sourceSet][0])?.category==='ref_latents');
 const version=(m?.engine_version||m?.health?.checks?.tela?.detail||m?.tela||'').match(/(\d+)\.(\d+)\.(\d+)/);
 const requires=taskCatalog[vm.kind]?.minimum==='0.5.25'||$('#upscale-model')?.value==='seedvr2-7b'||($('#spectral')&&!$('#workflow')?.value&&$('#spectral').value!=='off');
 const warning=$('#version-warning');
 if(warning){
  const min=modern?[6,1]:[5,25];
  warning.hidden=!((modern||requires)&&version&&+version[1]===0&&(+version[2]<min[0]||+version[2]===min[0]&&+version[3]<min[1]));
  if(!warning.hidden)warning.textContent=tr('此功能需要 Tela ','This feature requires Tela ')+'0.'+min.join('.')+tr(' 或更新版本。',' or newer.');
 }
}
document.addEventListener('change',e=>{
 if(e.target.id==='latent-chain')e.target.dataset.manual='true';
 if(e.target.id==='task-machine'||e.target.id==='workflow')setLongVideoDefault();
 if(['snapback','workflow','task-machine','upscale-model','spectral','latent-chain','initial-latent','anchor-side','prefix-noise','keep-latent','latent-upscaler'].includes(e.target.id)||e.target.dataset.pick==='source')syncExtraSettings();});
function syncScale(){
 const relay=$('#upscale-model').value==='relayvsr',scale=$('#upscale-scale');
 scale.hidden=relay;
 $('#relay-scale').hidden=!relay;
 if(relay){
  if(![2,4].includes(Number(scale.value)))scale.value='2';
  $('#relay-scale').value=String(Number(scale.value));
 }
 $('label[for="upscale-scale"],label[for="relay-scale"]').htmlFor=relay?'relay-scale':'upscale-scale';
 $('#upscale-note').hidden=!relay||scale.value!=='4';
 $('#scale-help').textContent=relay?tr('RelayVSR 需搭配對應倍率的模型。自訂倍率請選 SeedVR2。','RelayVSR requires matching weights. Choose SeedVR2 for custom scales.'):tr('可輸入 1–8 倍，例如 1、1.5、1.6。長影片會自動分段。','Enter 1–8×, e.g. 1, 1.5 or 1.6. Long videos are split automatically.');
}
document.addEventListener('change',e=>{
 if(e.target.id==='relay-scale')$('#upscale-scale').value=e.target.value;
 if(['upscale-model','upscale-scale','relay-scale'].includes(e.target.id)){syncScale();saveComposePreferences();}
});
function restoreUpscale(){
 const field=$('#native-options');
 try{
  const options=JSON.parse(field.value);
  if(!options.upscaler)return;
  if(options.upscaler==='relayvsr-x4')options.upscaler='relayvsr:x4';
  const match=/^(relayvsr|seedvr2-7b|seedvr2)(?::x(\d+(?:\.\d+)?))?(?::(.*))?$/.exec(options.upscaler);
  if(!match)return;
  $('#upscale-model').value=match[1];
  $('#upscale-scale').value=match[2]||'2';
  if(match[3])options.upscaler_modifiers=match[3];
  delete options.upscaler;
  field.value=JSON.stringify(options,null,2);
 }catch{/* Let the JSON editor report invalid settings on submit. */}
}
function nativeSettings(kind){
 const d=taskCatalog[kind],form=d.form,fields=new Set(form.fields);
 const select=(id,title,items,multiple=false)=>I18N.tpl`<div class="field"><label for="${id}">${title}</label><select id="${id}" ${multiple?'multiple':''}><option value="">不指定</option>${items.map(a=>`<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select>${!multiple?I18N.tpl`<button class="small" data-action="preview-selection" data-select="${id}">預覽所選素材</button>`:''}</div>`;
 let html=kind==='character_designer'?'':`<p class="help">${esc(d.help||I18N.t('選擇下方適用素材，或編輯下方通用提示詞。'))}</p>`;
 if(kind==='upscale')html+=`<div class="field"><label for="upscale-model">${tr('放大模型','Upscaling model')}</label><select id="upscale-model"><option value="relayvsr">RelayVSR</option><option value="seedvr2">SeedVR2 3B</option><option value="seedvr2-7b">SeedVR2 7B Sharp</option></select></div>
 <div class="field"><label for="upscale-scale">${tr('放大倍率','Scale')}</label><input id="upscale-scale" type="number" value="2" min="1" max="8" step="any" list="seed-scales" required><datalist id="seed-scales">${[1,1.5,1.6,2,3,4].map(n=>'<option value="'+n+'">').join('')}</datalist><select id="relay-scale"><option value="2">2×</option><option value="4">4×</option></select><small id="scale-help"></small><small id="upscale-note" hidden>${tr('需要另裝 RelayVSR ×4 模型與對應 VAE。','Requires separate RelayVSR ×4 weights and matching VAE.')}</small></div>`;
 if(fields.has('duration'))html+=I18N.tpl`<div class="field"><label for="native-seconds">輸出長度（秒）</label><input id="native-seconds" type="number" min="0.2" max="600" step="0.1" value="${form.seconds}"></div>`;
 if(fields.has('target_segments'))html+=`<div class="field"><label for="target-segments">${tr('約分為幾段（選填）','Approximate segments (optional)')}</label>
 <input id="target-segments" type="number" min="1" step="1" placeholder="${tr('自動分段','Automatic')}" aria-describedby="segment-help">
 <small id="segment-help">${tr('依片長、解析度與顯存調整。手寫分段時可留空，草稿會列出每段時間。','Adjusted to duration, resolution and VRAM. Leave blank for scripted beats. Review timing in the draft.')}</small></div>`;
 if(fields.has('image_count'))html+=I18N.tpl`<div class="field"><label for="image-count">生成張數</label><input id="image-count" type="number" min="1" max="100" value="${['ideogram','character_designer'].includes(kind)?1:2}"><p class="help">所有參考圖共同編輯，每張候選圖使用不同 seed；不做素材配對批次。</p></div>`;
 if(fields.has('audio'))html+=I18N.tpl`<div class="field"><label for="native-audio">音訊方式</label><select id="native-audio"><option value="generate">生成音訊${form.roles.voice?I18N.t('（所選聲音作為參考）'):''}</option>${d.audio_required?'':I18N.t('<option value="none">無音訊</option>')}${form.roles.voice?I18N.t('<option value="selected">鎖定所選音訊（不改內容）</option>'):''}${kind!=='controlnet'&&(form.roles.source?.categories.includes('ref_vids')||fields.has('canvas'))?I18N.t('<option value="forced">保留原始影片音訊</option>'):''}</select></div>`;
 if(fields.has('refmod_name'))html+=I18N.t('<div class="field"><label for="native-refmod-name">RefMod 名稱</label><input id="native-refmod-name" maxlength="160" placeholder="例如：紅外套角色"><p class="help">完成後自動加入 RefMod 素材庫，可直接用於 RefMod Render；留空則自動命名。</p></div>');
 if(fields.has('face_mask')||fields.has('canvas'))html+=I18N.tpl`<div class="field"><label for="mask-mode">${I18N.t(kind==='inpaint'?'重繪遮罩來源':'臉部遮罩來源')}</label><select id="mask-mode"><option value="sam3">SAM3.1 自動偵測與追蹤（預設）</option><option value="manual">手動提供遮罩</option></select></div><div id="sam3-fields" class="form-grid"><div class="field"><label for="mask-prompt">${I18N.t(kind==='inpaint'?'要重繪的目標（英文關鍵字）':'要修復的臉部')}</label><input id="mask-prompt" value="${kind==='facefix'?'face':''}" placeholder="${I18N.t(kind==='inpaint'?'例如 red shirt、cat、backpack':'例如 face of the woman')}"></div><div class="field"><label for="sam3-threshold">偵測信心門檻</label><input id="sam3-threshold" type="number" min="0.01" max="0.99" step="0.05" value="0.5"></div></div>`;
 if(fields.has('refmods'))html+=select('native-refmods',I18N.t('RefMod（必選，可複選）'),pickAssets('ref_mods','refmod'),true);
 if(fields.has('prompt'))html+=imageEditTools(kind)+I18N.tpl`<div class="field"><label for="native-prompt">最終 Prompt（可自由編寫）</label><textarea id="native-prompt" rows="8">${esc(d.prompt_template||'')}</textarea><p class="help">{{character}}、{{scene}} 會在每項草稿中換成該圖片的角色與場景描述；可直接改寫，無須六段格式。要生成對白時，請填入說話者和實際台詞。</p><div class="actions"><button data-action="prompt-template">套用通用模板</button><label class="file-button">讀取 Prompt txt<input id="native-prompt-file" type="file" accept=".txt"></label></div></div>`;
 if(fields.has('shots'))html+=I18N.tpl`<div class="field"><label for="native-shots">分鏡 JSON（每鏡包含 prompt、frames／seconds，可指定 seed）</label><textarea id="native-shots" rows="12">${esc(JSON.stringify(d.shots_template||[],null,2))}</textarea><p class="help">範例含兩鏡，可自由改寫提示詞。素材可寫 asset:素材ID；每鏡設定會保存供送出前修改。</p></div>`;
 if(fields.has('advanced'))html+=`<details><summary>${kind==='refmod_build'?I18N.t('參考烘焙設定'):kind==='upscale'?tr('進階資源設定','Advanced resources'):I18N.t('模型與進階生成參數')}</summary><p class="help">${kind==='refmod_build'?'concept、dtype、retention、max_seconds、bake_frames、bake_size。':kind==='upscale'?tr('vram_budget 控制顯存預算。進階 upscaler 會覆蓋選單。','vram_budget limits VRAM. An advanced upscaler overrides the menus.'):I18N.t('可指定 checkpoint、採樣器與本模式適用參數；不適用的設定會被拒絕。')}</p><textarea id="native-options" rows="7">${esc(JSON.stringify(kind==='upscale'?{}:Object.fromEntries(Object.entries(d.defaults||{}).filter(([k])=>k!=='snapback'&&k!=='latent_chain'&&(!kind.startsWith('ideogram')||!['checkpoint','text_encoder','vae'].includes(k))&&(kind!=='facefix_pro'||!proFields.includes(k)&&!['audio','preview_only'].includes(k)))),null,2))}</textarea></details>`;
 return html+(['multi_reference','pi_video','talking_video','reference_video','keyframe_video'].includes(kind)?workflowField():'');
}
function composeRequest(){
 const form=taskForm(),request={kind:vm.kind,machine:$('#task-machine').value,name:$('#task-name').value||labels[vm.kind]};
 if($('#pack-voice'))request.pack_voice=$('#pack-voice').checked;
 for(const [role,key,set] of [['image','images',vm.imageSet],['secondary','secondary_images',vm.secondarySet],['source','sources',vm.sourceSet],['voice','voices',vm.voiceSet]]){
  const spec=form.roles[role];if(!spec)continue;if(role==='voice'&&$('[data-role=voice]')?.hidden)continue;
  const ids=[...set].filter(id=>spec.categories.includes(assetById(id)?.category));
  if(ids.length<spec.min||ids.length>spec.max)throw Error(spec.label+I18N.tpl`：請選 ${spec.min}–${spec.max} 個。`);
  request[key]=ids;
 }
 if(taskField('resolution')){
  const mp=$('#task-mp');
  if(mp.validity.badInput)throw Error(tr('請輸入有效的像素上限。','Enter a valid megapixel limit.'));
  if(!['facefix','facefix_pro'].includes(vm.kind)||mp.value!=='')request.megapixels=Number(mp.value);
  request.aspect_ratio=$('#task-aspect').value;
 }
 if(taskField('segments'))Object.assign(request,{visual_draft:true,overlap_seconds:Number($('#task-overlap').value),chunk_seconds:Number($('#task-chunk').value)});
 if(taskField('seed'))request.seed=$('#seed-mode').value==='random'?null:Number($('#task-seed').value);
 if($('#reuse-pairs')?.checked)request.reuse_pairs=$('#reuse-pairs').batch.id;
 if($('#reuse-prompt')?.value.trim())request.prompt=$('#reuse-prompt').value;
 const previous=$('#reuse-prompt');
 if(previous?.motionSource&&/^\[Motion \d+ @\d+-\d+\]/m.test(request.prompt||'')&&
    (request.chunk_seconds!==previous.motionChunk||[...vm.sourceSet].join()!==previous.motionSource||[...vm.imageSet].join()!==previous.motionPicture))
  throw Error(tr('素材或段長已變更。請先清空最終 Prompt，建立草稿後再強化。','Inputs or timing changed. Clear the final prompt and enhance the new draft.'));
 if($('#reuse-vram'))request.vram_gb=$('#reuse-vram').value===''?null:Number($('#reuse-vram').value);
 if($('#reuse-seed'))request.seed=Number($('#reuse-seed').value);
 if(taskField('performer'))request.performer=$('#task-performer').value;
 if(taskField('pose'))Object.assign(request,{pose_priority:$('#task-pose').checked,motion_tail:$('#task-tail').checked});
 if(taskField('cpu'))request.cpu=$('#task-cpu').checked;
 if($('#native-options'))request.options=JSON.parse($('#native-options').value);
 syncExtraSettings();
 if($('#version-warning')&&!$('#version-warning').hidden)throw Error($('#version-warning').textContent);
 if($('#spectral')&&request.options)delete request.options.spectral;
 if(vm.kind==='upscale'){
  const {upscaler_modifiers:modifiers,...options}=request.options;
  const model=$('#upscale-model').value,scale=Number($('#upscale-scale').value);
  if(!options.upscaler&&!(scale>=1&&scale<=8))throw Error(tr('請輸入 1 至 8 的放大倍率。','Enter a scale from 1 to 8.'));
  const spec=model==='relayvsr'&&scale===4?'relayvsr-x4':model+':x'+scale;
  options.upscaler??=spec+(modifiers?':'+modifiers:'');
  request.options=options;
 }
 if(vm.kind==='character_designer'){
  request.options.designer=sheetSettings();request.prompt=$('#sheet-note').value;
 }
 if(vm.kind==='facefix_pro'){
  for(const key of proFields){
   const x=$('#pro-'+key);
   request.options[key]=x.type==='checkbox'?x.checked:x.type==='number'?x.valueAsNumber:x.value.trim();
  }
  if(request.options.face_target==='reference'&&!request.images?.length)throw Error(tr('請選擇主角參考圖，或改用中央／最大人臉。','Choose a reference or use center/largest face.'));
  const id=$('.compose-settings').dataset.tracking;
  if(id)request.options.tracking_id=id;
  request.options.preview_only=false;
 }
 if($('#native-refmod-name')?.value.trim())request.options.name=$('#native-refmod-name').value.trim();
 if($('#native-seconds'))request.seconds=Number($('#native-seconds').value);
 const segments=$('#target-segments');
 if(segments&&!vm.promptBatch?.chain){
  if(!segments.checkValidity())throw Error(tr('段數請留空或輸入正整數。','Leave the count blank or use a positive integer.'));
  if(segments.value!=='')request.target_segments=segments.valueAsNumber;
 }
 if($('#native-prompt'))request.prompt=$('#native-prompt').value;
 if(taskField('image_count'))request.image_count=Number($('#image-count').value);
 if($('#spectral')&&!$('#workflow')?.value&&$('#spectral').value!=='off')(request.options??={}).spectral=$('#spectral').value;
 if($('#snapback')){
  request.options.snapback=$('#snapback').value;
  if(request.options.snapback==='on'){delete request.megapixels;delete request.aspect_ratio;}
 }
 if(vm.kind==='controlnet')Object.assign(request.options,{control_strength:Number($('#control-strength').value),control_start:Number($('#control-start').value),control_end:Number($('#control-end').value)});
 if($('#latent-chain')&&!$('#workflow')?.value){
  request.options.latent_chain=$('#latent-chain').value==='on';
  if(!request.options.latent_chain){
   delete request.options.initial_latent_id;
   delete request.options.latent_lengths;
  }else if($('#initial-latent').value)request.options.initial_latent_id=$('#initial-latent').value;
 }
 if($('#keep-latent')?.value==='on')request.options.keep_latent=true;
 if($('#anchor-side')&&$('#anchor-side').value!=='auto')request.options.anchor_side=$('#anchor-side').value;
 for(const [id,key] of [['prefix-noise','prefix_noise_aug'],['spark-warmup','spark_warmup']]){
  const input=$('#'+id);
  if(input?.disabled)continue;
  if(input&&!input.checkValidity())throw Error(input.validationMessage);
  if(input&&input.value!==''&&(key==='spark_warmup'||input.valueAsNumber))request.options[key]=input.valueAsNumber;
 }
 const upscale=$('#latent-upscaler')?.value;
 if(upscale){
  const spec=upscale==='custom'?$('#latent-custom').value.trim():upscale;
  if(!spec)throw Error(tr('請輸入自訂放大模型。','Enter a custom upscaler.'));
  request.options.latent_upscaler=spec;
 }
 if(vm.kind==='latent_decode'){
  const value=$('#decode-overlap').value.trim();
  request.options.decode_overlap=value==='auto'?'auto':Number(value);
  request.options.decode_format=$('#decode-format').value;
 }
 if(vm.kind==='extend')Object.assign(request.options,{anchor_frames:Number($('#anchor-frames').value),anchor_audio:$('#anchor-audio').value==='on',soft_anchor:$('#anchor-mode').value==='soft'});
 if(request.secondary_images){if(request.secondary_images.some(id=>request.images.includes(id)))throw Error(I18N.t('主要與次要參考請使用不同圖片。'));}
 if($('#native-shots'))request.options.shots=JSON.parse($('#native-shots').value||'null');
 if(taskField('canvas')){if(!vm.canvasSet.size)throw Error(I18N.t('請選擇原始圖片或影片。'));delete request.options.canvas_id;request.options.canvas_ids=[...vm.canvasSet];}
 if(form.canvas_role==='source'){if(!request.sources?.length)throw Error(I18N.t('請選擇要修復的影片。'));delete request.options.canvas_id;}
 if(taskField('canvas')||taskField('face_mask')){const id=$('#mask-mode')?.value==='sam3'?null:[...vm.maskSet][0];if(id)request.options.mask_id=id;else delete request.options.mask_id;}
 if(taskField('keyframes'))for(const which of ['first','last']){delete request.options[which+'_frame_id'];request.options[which+'_frame_ids']=[...pickSet(which)];}
 if(vm.kind==='keyframe_video'&&!vm.firstSet.size&&!vm.lastSet.size)throw Error(I18N.t('首幀與尾幀至少選擇一張圖片。'));

 if($('#mask-mode')){request.options.auto_mask=$('#mask-mode').value;if(request.options.auto_mask==='sam3'){delete request.options.mask_id;request.options.mask_prompt=$('#mask-prompt').value.trim();if(!request.options.mask_prompt)throw Error(I18N.t('請輸入要偵測的目標關鍵字。'));request.options.sam3_threshold=Number($('#sam3-threshold').value);}else if(!request.options.mask_id)throw Error(I18N.t('請選擇手動遮罩。'));}
 if($('#native-refmods'))request.options.refmods=[...$('#native-refmods').selectedOptions].map(x=>x.value).filter(Boolean);
 if($('#native-audio')&&!$('#native-audio').closest('.field').hidden){
  const audio=$('#native-audio').value;
  if(audio==='selected'){if(!request.voices?.length)throw Error(I18N.t('請選擇要鎖定的聲音。'));if(taskCatalog[vm.kind]?.batch==='image_voice')request.options.audio='selected';else{if(request.voices.length!==1)throw Error(I18N.t('此模式鎖定音軌時請只選一個聲音。'));request.options.audio='asset:'+request.voices[0];}}
  else request.options.audio=audio;
 }else if($('#native-audio'))delete request.options.audio;
 if($('#workflow')?.value)request.comfy=workflowValue();
 const loras=loraRows();
 if(loras.length){
  request.options??={};
  if(request.options.lora?.length)throw Error(tr('請先移除進階設定中的 lora','Remove lora in advanced options first'));
  const policy=vm.state.machines.find(m=>m.id===request.machine)?.model_policy;
  if(policy&&!['image','image_edit','character_designer','ideogram','ideogram_edit'].includes(vm.kind)&&loras.some(x=>/lightx2v|turbo_fusion|turbo_8step/i.test(x)))
   throw Error(tr('機器已使用融合加速模型，請移除重複加速 LoRA。','Remove redundant acceleration LoRAs for this fused model.'));
  request.options.lora=loras;
 }
 applyPromptBatch(request);
 return request;
}

function sharedModelSettings(r){
 return `<div class="field"><label for="model-comfy">${tr('ComfyUI 位置（選填）','ComfyUI folder (optional)')}</label>
 <input id="model-comfy" value="${esc(r.comfy_root||'')}" placeholder="G:&#92;ComfyUI_windows_portable&#92;ComfyUI">
 <small>${tr('請輸入執行機器上含 models 的目錄。先查 Tela，再唯讀共用 ComfyUI 模型與 LoRA。留空只查 Tela。','Enter the worker folder containing models. Tela first, then read-only ComfyUI weights and LoRAs. Leave empty for Tela only.')}</small>
 ${r.comfy_root&&!r.comfy_available?`<small class="error-text">${tr('找不到獨立的 ComfyUI models 目錄，請確認位置。','No separate ComfyUI models directory found. Check the path.')}</small>`:''}
 <div><button data-action="model-rescan">${tr('儲存位置並重新檢查','Save path and rescan')}</button></div></div>`;
}
function modelPathChanged(){
 return $('#model-comfy').value.trim()!==(vm.maintenancePreview.models.comfy_root||'');
}
function showMaintenance(p){
 vm.maintenancePreview=p;
 let body='';
 if(p.models){const r=p.models;body=sharedModelSettings(r)+I18N.tpl`<p>模型目錄：${esc(r.root)}</p><p>預計需要 <span id="model-bytes">${(r.required_bytes/1e9).toFixed(2)}</span> GB；可用 ${(r.free_bytes/1e9).toFixed(2)} GB。已有權重會驗證後重用。</p><p class="help">${tr('Ideogram 需先取得下載權，並在執行機器登入 Hugging Face。未取得權限時，請取消勾選 Ideogram 權重。','Get access and sign in to Hugging Face on the worker. Deselect Ideogram weights if access is unavailable.')} <a target="_blank" rel="noreferrer" href="https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy">Ideogram 4.6 dev ↗</a></p><div class="actions">${[...(r.items.some(x=>x.id==='starter_ref2va')?[['starter_ref2va,starter_text,video_vae_decode,audio_vae,starter_pika',tr('京都範例','Kyoto example')]]:[]),['ideogram,ideogram_text,ideogram_vae','Ideogram 4.6'],['controlnet','ControlNet'],['seedvr2_7b,seedvr_vae','SeedVR2 7B Sharp'],['latent_h3_bf16','H3 Latent BF16'],['latent_h3_fp16','H3 Latent FP16'],['refvsr_upsampler,refvsr_adapter','TaoMate-RefVSR']].map(([ids,name])=>`<button type="button" data-action="model-group" data-models="${ids}">${tr('只選','Select only')} ${name}</button>`).join('')}</div><div class="model-list">${r.items.map(x=>`<label class="model-row"><input type="checkbox" data-model-id="${x.id}" ${x.status==='installed'?'':'checked'}><span>${x.gated?'Ideogram · ':''}${x.label?esc(x.label)+' · ':''}${esc(x.name)}<small class="${x.status==='installed'?'model-installed':''}" title="${esc(x.source||x.target)}">${({installed:I18N.t('已安裝'),copy:I18N.t('從本機 ComfyUI 複製'),download:I18N.t('下載官方固定版本'),missing:I18N.t('找不到來源'),conflict:I18N.t('既有檔案不符，保留原檔')})[x.status]}${x.location?' · '+esc(x.location):''} · ${(Number(x.bytes||0)/1e9).toFixed(2)} GB</small></span></label>`).join('')}</div>`;}
 else if(vm.maintenance.kind==='update_hub')body=I18N.tpl`<p>將更新至 GitHub main 的固定版本：</p><code>${esc(p.target_version)}</code><p>更新完成後重新啟動 Hub；生成代理繼續獨立執行。</p>`;
 else body=I18N.tpl`<p>目前版本：${esc(p.current_version)}</p><p>已確認版本：<strong>${esc(p.target_version)}</strong> · ${esc(p.method)}</p><div class="form-grid"><div class="field"><label for="maint-version">要安裝的版本</label><input id="maint-version" value="${esc(p.target_version)}"></div><div class="field"><label for="maint-cuda">CUDA 套件</label><select id="maint-cuda"><option value="cu128" ${p.options.cuda==='cu128'?'selected':''}>CUDA 12.8</option><option value="cu134" ${p.options.cuda==='cu134'?'selected':''}>CUDA 13.4</option></select></div></div><button data-action="maintain-check">重新檢查版本</button>`;
 showDialog(labels[vm.maintenance.kind],body+I18N.tpl`<p class="help">加入所選機器的佇列，等待目前工作結束後執行。進度與 log 自動保存。</p><button class="primary" data-action="maintain-enqueue" ${p.ok?'':'disabled'}>${vm.maintenance.kind==='install_models'?I18N.t('確認模型並加入佇列'):I18N.t('確認版本並加入佇列')}</button>`);
 if(p.models){
  const update=()=>$('[data-model-id]')?.dispatchEvent(new Event('change',{bubbles:true}));
  $('#model-comfy').oninput=update;
  update();
 }
 if(['arm64','aarch64'].includes(p.architecture?.toLowerCase()))$('#maint-cuda')?.closest('.field').remove();
}

function missingPromptFields(a){return ['description',...(a.category==='ref_pics'?['scene']:[])].filter(k=>!a[k]?.trim());}
function selectedInputs(){
 const roles={image:tr('圖片','Image'),secondary:tr('次要圖','Secondary'),source:tr('來源','Source'),voice:tr('音訊','Audio'),
  canvas:tr('原始素材','Canvas'),mask:tr('遮罩','Mask'),first:tr('首幀','First frame'),last:tr('尾幀','Last frame')};
 const groups=[];
 for(const panel of $$('.selectors [data-role]')){
  const role=panel.dataset.role;
  groups.push([role,roles[role],[...pickSet(role)],panel.hidden]);
 }
 for(const [role,label] of [['native-refmods','RefMod'],['initial-latent','Latent']]){
  const input=$('#'+role);
  if(input)groups.push([role,label,[...input.selectedOptions].map(o=>o.value).filter(Boolean),input.disabled]);
 }
 return groups.filter(([,label,ids])=>ids.length);
}
function showSelectedInputs(){
 const tray=$('#selected-inputs');
 if(!tray)return;
 const groups=selectedInputs();
 for(const [index,item] of (vm.carried||[]).entries()){
  if(!item.role)groups.push(['ignored-'+index,'',[item.id],true]);
 }
 const total=groups.reduce((n,[,,ids])=>n+ids.length,0);
 const unused=groups.reduce((n,[,,ids,inactive])=>n+(inactive?ids.length:0),0);
 const summary=tr('已選素材','Selected assets')+' · '+total+(unused?' · '+tr('本次不使用 ','Unused ')+unused:'');
 $('#selected-count').textContent=summary;
 $('#selected-total').textContent=summary+(total>unused?'  ｜  '+groups.filter(([,,,inactive])=>!inactive).map(([,label,ids])=>label+' '+ids.length).join(' · '):'');
 const list=$('.selected-list',tray);
 const assets=new Map(vm.assets.map(a=>[a.id,a]));
 for(const files of taskFiles.values())for(const a of files.values())assets.set(a.id,a);
 list.innerHTML=groups.map(([role,label,ids,inactive])=>ids.map((id,i)=>{
  const a=assets.get(id);
  if(!a)return '';
  const name=esc(a.name);
  const caption=inactive?tr('本次不使用','Unused'):label+' '+(i+1);
  return `<article class="selected-item${inactive?' inactive':''}">
  <button class="selected-preview" data-action="asset-preview" data-id="${esc(id)}" title="${name}">
  ${pickThumb(a,role)}<small>${caption}${a.task_only?' · '+I18N.t('任務專用'):''}</small><span>${name}</span></button>
  <button class="selected-remove" data-action="unpick" data-which="${role}" data-id="${esc(id)}" aria-label="${tr('取消選取','Deselect')} ${name}">×</button></article>`;
 }).join('')).join('')||`<small>${tr('勾選或拖入的素材會顯示在這裡。','Checked and dropped items appear here.')}</small>`;
}
function removeInput(button){
 const {which,id}=button.dataset;
 if(which.startsWith('ignored-')){
  vm.carried.splice(Number(which.slice(8)),1);
  showSelectedInputs();return;
 }
 const set=pickSet(which);
 if(set){
  set.delete(id);
  for(const el of $$('[data-pick="'+which+'"]'))if(el.value===id)el.checked=false;
 }else{
  const select=$('#'+which);
  if(!select.multiple)select.value='';
  else for(const option of select.options)if(option.value===id)option.selected=false;
 }
 updateCanvasControls();updateVoiceControls();syncExtraSettings();updatePairCount();
}
function updatePairCount(){
 // Fill a vacated slot from the retained inputs. Explicit picker choices win.
 const overLimit=Object.entries(taskForm().roles).some(([key,spec])=>pickSet(key).size>spec.max);
 if(vm.carried?.some(item=>!item.role)||overLimit||($('#native-audio')?.value==='selected'&&vm.voiceSet.size>1)){
  rememberInputs();
  assignInputs(true);
  for(const input of $$('[data-pick]'))input.checked=pickSet(input.dataset.pick).has(input.value);
  restoreInputSelects();
  updateCanvasControls();updateVoiceControls();
 }
 showSelectedInputs();
 if(vm.kind==='character_designer')refreshSheet();
 const voiceCount=$('[data-role=voice]')?.hidden?0:vm.voiceSet.size;
 const a=vm.imageSet.size,b=vm.sourceSet.size,vlm=vm.kind.endsWith('_prompt'),batched=taskCatalog[vm.kind]?.batch==='image_voice';
 const native=taskCatalog[vm.kind]?.adapter!=='segments'&&!vlm;
 let count=native?1:vlm?a:a*b,formula=native?I18N.t('所選參考共同生成一部影片。'):vlm?I18N.t('同一批共用一次 VLM 載入'):I18N.tpl`${a} 張圖片 × ${b} 個來源；隨機 seed 在草稿建立時固定，續跑保持一致。`;
 if(vm.kind==='multi_reference'&&!a&&!b&&!voiceCount){
  count=0;formula=tr('請至少選一份圖片、影片或聲音。','Select at least one reference.');
 }
 if(vm.kind==='latent_decode')formula=[...vm.sourceSet].map(id=>assetById(id)?.name).filter(Boolean).join(' → ')||tr('請依順序選取 Latent','Select latents in order');
 if(batched){const images=a||(taskForm().roles.image.min?0:1),voices=voiceCount||($('#native-audio')?.value==='selected'?0:1);count=images*voices;formula=I18N.tpl`${a} 張圖片 × ${voiceCount||I18N.t('未指定')} 個聲音；每組分別生成，未自訂 prompt 時使用各圖片的描述。`;}
 if(taskField('keyframes')){const f=vm.firstSet.size,l=vm.lastSet.size;count=!f&&!l?(vm.kind==='keyframe_video'?0:1):(f||1)*(l||1);formula=I18N.tpl`首幀 ${f} 張 × 尾幀 ${l} 張；${!f||!l?I18N.t('只指定一側時逐張生成。'):I18N.t('每組分別生成一部影片。')}`;}
 if(taskField('canvas')){count=vm.canvasSet.size;formula=I18N.t('每個原始素材各自重繪，共用參考圖與遮罩設定。');}
 if(['facefix','facefix_pro'].includes(vm.kind)){count=(a||1)*b;formula=a?I18N.tpl`${a} 張人臉圖 × ${b} 部影片`:I18N.t('未選人臉圖時，逐部修復原本的人臉。');}
 if(vm.kind==='upscale'){count=a+b;formula=I18N.tpl`${a} 張圖片 + ${b} 部影片`;}
 if($('#pack-voice')?.checked&&!vm.voiceSet.size&&$('#native-audio')?.value==='generate'){
  const n=[...vm.imageSet].filter(id=>assetById(id)?.info?.pack?.members.some(m=>m.role==='voice')).length;
  if(n)formula=tr('自動配對包內聲音 · ','Paired pack voices · ')+n;
 }
 if(vm.kind==='image'){count=a||1;formula=I18N.t('每張參考圖各自生成一張；不選圖片時使用文字生圖。');}
 if(vm.kind==='ideogram'){count=Number($('#image-count')?.value||1);formula=tr('文字生圖，每張使用不同 seed。','Text to image, unique seeds.');}
 if(['dub','extend','controlnet'].includes(vm.kind)){count=b;formula=taskCatalog[vm.kind].help;}
 if(['image_edit','ideogram_edit','character_designer'].includes(vm.kind)){count=Number($('#image-count')?.value||2);formula=I18N.tpl`${a+vm.secondarySet.size} 張參考圖共同編輯；${count} 張候選圖使用不同 seed。`;}
 const pairs=$('#reuse-pairs');
 if(pairs?.checked){
  count=pairs.batch.jobs.filter(({config:c})=>vm.imageSet.has(c.images[0].id)&&vm.sourceSet.has(c.source.id)).length;
  formula=tr('沿用原配對。加入新素材時請取消勾選保留配對。','Keeping original pairs. Uncheck to use new inputs.');
 }
 if(vm.promptBatch){
  const n=vm.promptBatch.rows.length;
  if(vm.promptBatch.chain)formula=n+tr(' 段提示詞 → 一部連續影片',' prompts → one continuous video');
  else{
   formula=n+tr(' 則提示詞 × ',' prompts × ')+count+tr(' 個輸出，共用所選素材',' outputs, shared references');
   count*=n;
  }
 }
 if($('#pair-count'))$('#pair-count').textContent=vlm?I18N.tpl`${count.toLocaleString(I18N.locale())} 張圖片`:I18N.tpl`${count.toLocaleString(I18N.locale())} 個輸出任務`;
 if($('#pair-formula'))$('#pair-formula').textContent=formula;
 updatePictureTokens();
}
function updatePictureTokens(){
 const box=$('#picture-tokens');if(!box)return;
 const ids=[...vm.imageSet,...vm.secondarySet];
 box.innerHTML=ids.map((id,i)=>`<button data-action="insert-picture" data-index="${i+1}" title="${esc(assetById(id)?.name)}">${esc(pictureToken(i+1))} · ${esc(assetById(id)?.name)}</button>`).join('');
}

async function uploadAssets(files){if(vm.uploading)throw Error(I18N.t('正在匯入素材，請稍候。'));const category=vm.category;if(['ref_char','ref_objects'].includes(category))return uploadPack(files,category);vm.uploading=true;try{let i=0,reused=0;const known=new Set(vm.assets.map(x=>x.id));for(const file of files){const status=$('#drop-status');if(status)status.textContent=I18N.tpl`正在匯入 ${++i} / ${files.length}：${file.name}`;const asset=await uploadFile(file,category,'library');if(known.has(asset.id))reused++;known.add(asset.id);}await loadAssets();await refresh();if(vm.page==='assets'){renderAssets();$('#drop-status').textContent=tr('新素材 ','New ')+(i-reused)+tr(' · 重複沿用 ',' · Reused ')+reused;}}finally{vm.uploading=false;}}
function renderAssets(){const c=vm.category,assets=vm.assets.filter(a=>a.category===c).sort(assetComparator(librarySort(c))),isImage=['ref_char','ref_pics'].includes(c),isPack=['ref_char','ref_objects'].includes(c);$('#main').innerHTML=title(I18N.t('素材與提示詞'),I18N.t('角色、服裝與場景描述可手動調整；已建立的任務保留原本的 prompt。'))+I18N.tpl`<div id="asset-drop" class="asset-drop" role="region" aria-label="拖曳匯入素材"><strong>拖曳檔案到此頁匯入 ${esc(cats[c])}</strong><small id="drop-status">${isPack?tr('每次匯入建立一個包。至少選一張圖，可加聲音與文件。大頭照請命名 headshot，七視圖請命名 turnaround。','Each upload creates one pack. Include an image, optional audio and documents. Use headshot and turnaround for the two image roles.'):I18N.t('可一次加入多個檔案，或使用下方「匯入檔案」按鈕。')}</small></div><div class="toolbar"><label class="file-button">＋ 匯入檔案<input id="asset-upload" type="file" multiple accept="${isPack?'image/*,audio/*,.txt,.md,.csv,.json,.pdf,.docx':c==='ref_voice'?'audio/*':c==='ref_vids'?'video/*':['ref_mods','ref_latents'].includes(c)?'.safetensors':'image/*,video/*'}"></label><button data-action="scan">匯入既有 ref_* 資料夾</button>${isImage?I18N.tpl`<button data-action="vlm-selected" ${hasVlm()?'':'disabled'}>為已選圖片重新生成提示詞</button><button data-action="vlm-missing" ${hasVlm()?'':'disabled'}>補上所有缺的提示詞</button>${hasVlm()?'':'<small>'+vlmHint()+'</small>'}`:''}<span class="muted" id="asset-selection">已選 ${vm.assetSet.size} 項</span></div><div class="tabs">${Object.entries(cats).map(([k,v])=>`<button class="${k===c?'active':''}" data-action="asset-tab" data-category="${k}">${v} · ${vm.assets.filter(a=>a.category===k).length}</button>`).join('')}</div><div class="toolbar">${assetTools()}<input class="search" id="asset-search" placeholder="${tr('搜尋名稱、標籤或描述','Name, tags or description')}" aria-label="搜尋素材檔名"><small>${assets.length} 個素材 · 原始檔與舊腳本的 sidecar 保留</small></div><div class="asset-grid" id="asset-grid" data-size="${filter.tileSize}">${assets.map(a=>I18N.tpl`<article class="asset-tile" data-key="${a.id}" data-name="${esc([a.name,a.notes?.tags,a.notes?.collection,a.description].join(' ').toLowerCase())}">${mediaActions(a,'asset')}${I18N.tpl`<label class="check"><input type="checkbox" data-asset-pick="${a.id}" ${vm.assetSet.has(a.id)?'checked':''}>選取</label>`}${assetThumb(a)}<div class="name">${esc(a.name)}</div>${a.info?.pack?packButtons(a):isImage?I18N.tpl`<small class="${missingPromptFields(a).length?'prompt-missing':''}">${missingPromptFields(a).length?I18N.t('提示詞待補齊'):I18N.t('已有提示詞 · revision ')+a.revision}</small><div><button data-action="asset-edit" data-id="${a.id}">查看／編輯描述</button></div>`:c==='ref_voice'?`<audio controls preload="none" src="/media/asset/${a.id}"></audio>`:I18N.tpl`<small>${duration(a)}</small><div><button data-action="asset-preview" data-id="${a.id}">觀看來源</button>${c==='ref_mods'?I18N.tpl`<button data-action="asset-rename" data-id="${a.id}">修改名稱</button>`:''}</div>`}<div><button data-action="asset-delete" data-id="${a.id}" data-revision="${a.revision}" title="從素材庫刪除，保留既有任務與原始檔">刪除</button></div></article>`).join('')||I18N.t('<div class="empty">此資料夾尚無素材。請匯入檔案。</div>')}</div>`;}
async function saveAndCheck(op,args){
 const button=$('[data-action="'+(op==='machines.save'?'machine-save':'save-machine-vram')+'"]'),label=button.textContent;
 button.textContent=tr('儲存並檢查 Tela／VLM 中…','Saving and checking Tela/VLM…');
 let saved;
 try{saved=await api(op,args);}finally{button.textContent=label;}
 if(button.isConnected)$('#dialog').close();
 await refresh();
 if(vm.page==='machines')renderMachines();
 const m=vm.state.machines.find(m=>m.id===saved.id);
 if(!m?.health?.ok||m.vlm_enabled!==false&&!vlmReady(m))error(Error(tr('設定已儲存，部分檢查未通過。請展開檢查結果。','Saved. Some checks failed. See check results.')));
}
function renderMachines(){const field=m=>I18N.tpl`<article class="panel machine-card"><div class="section-head"><div><h2>${esc(m.name)}</h2><small>${m.transport==='local'?I18N.t('Windows 本機'):esc(m.address)} · ${esc(m.root)}</small><p class="help">${tr('新草稿 VRAM 上限','Default draft VRAM')} · ${m.default_vram_gb?esc(m.default_vram_gb)+' GB':tr('自動','Auto')}</p></div><span class="badge">${m.health?.ok?(m.vlm_enabled!==false&&!vlmReady(m)?tr('Tela 正常 · VLM 未就緒','Tela ready · VLM unavailable'):I18N.t('檢查通過')):m.health?I18N.t('有項目待修正'):I18N.t('尚未檢查')}</span></div><p class="muted">${esc(m.health?.checks?.connection?.detail||m.health?.gpu||I18N.t('執行連線檢查後，會顯示 GPU 與 runtime 狀態。'))}</p>${vlmSettings(m)}<div class="actions"><button data-action="machine-check" data-id="${m.id}">檢查 Tela／VLM</button><button data-action="machine-edit" data-id="${m.id}">編輯設定</button><button data-action="maintain" data-kind="install_tela" data-id="${m.id}">安裝 Tela</button><button data-action="maintain" data-kind="update_tela" data-id="${m.id}">更新 Tela</button><button data-action="maintain" data-kind="install_models" data-id="${m.id}">檢查與安裝模型</button><button data-action="machine-pause" data-id="${m.id}" data-paused="${m.paused}">${m.paused?I18N.t('恢復派單'):I18N.t('暫停後續派單')}</button></div>${m.health?I18N.tpl`<details><summary>檢查結果 · ${new Date(m.checked*1000).toLocaleString(I18N.locale())}</summary><pre>${esc(JSON.stringify(m.health.checks,null,2))}</pre></details>`:''}</article>`;$('#main').innerHTML=title(I18N.t('機器設定'),I18N.t('本機直接執行 Tela；GB10 與其他 Linux 機器透過 SSH 執行。'),I18N.t('<button data-action="machine-edit">＋ 新增機器</button>'))+I18N.t('<section class="panel"><div class="section-head"><h2>程式維護</h2><button data-action="maintain" data-kind="update_hub" data-id="local">更新 Tela Hub</button></div><p class="help">確認版本或模型清單後，直接加入機器佇列。舊工作保留原執行版本。</p></section>')+vm.state.machines.map(field).join('')+I18N.t('<p class="help">遠端需先設定 SSH 金鑰與 known_hosts。每台實體機器只能登記一次。提示詞與素材會自動傳送，模型沿用目標機器既有的安裝。</p>');}
function showDialog(name,html,preview=false){$('#dialog').dataset.preview=String(preview);$('#dialog-title').textContent=name;$('#dialog-body').innerHTML=html;$('#dialog').showModal();}
function assetEditor(a){vm.editAsset=a;showDialog(a.name,I18N.tpl`<p class="help">${a.info?.pack?tr('修改僅影響之後的草稿，原始文件會保留。','Changes apply to future drafts. Original documents are preserved.'):I18N.t('描述角色固定特徵。場景描述只用於 Motion control；Character Swap 使用來源影片的背景。此修改只影響之後建立的新草稿。')}</p><div class="field"><label for="asset-description">${a.category==='ref_objects'?tr('物件描述','Object description'):I18N.t('角色完整描述')}</label><textarea id="asset-description" rows="10">${esc(a.description)}</textarea></div><div class="field"><label for="asset-scene">場景、畫風與光線</label><textarea id="asset-scene" rows="5">${esc(a.scene)}</textarea></div><button class="primary" data-action="asset-save">儲存提示詞</button>`);}
function machineEditor(m){vm.editMachine=m;const x=m||{id:'',name:'',transport:'ssh',address:'',port:22,root:'/home/username/tela-works',python:'python3',vlm_python:'/home/username/python_Comfyui/bin/python',comfy_root:'/home/username/ComfyUI',tela:'/home/username/.local/bin/tela',preset:'/home/username/.local/presets/gb10-sulphur.txt',env:{}};showDialog(m?I18N.t('編輯機器'):I18N.t('新增機器'),I18N.tpl`<div class="form-grid"><div class="field"><label for="m-name">名稱</label><input id="m-name" value="${esc(x.name)}"></div><div class="field"><label for="m-transport">連線方式</label><select id="m-transport"><option value="ssh" ${x.transport==='ssh'?'selected':''}>SSH · Linux / GB10</option><option value="local" ${x.transport==='local'?'selected':''}>Windows 本機</option></select></div><div class="field"><label for="m-address">SSH user@IP</label><input id="m-address" value="${esc(x.address||'')}"></div><div class="field"><label for="m-port">SSH port</label><input id="m-port" value="${x.port||22}" type="number"></div></div>${[['root',I18N.t('工作資料夾')],['engine_home',I18N.t('Tela 安裝目錄（版本會放在 releases）')],['python',I18N.t('Python 執行檔')],['tela',I18N.t('Tela 原生執行檔')],['preset','Tela preset'],['vlm_python',I18N.t('VLM Python 執行檔')],['comfy_root',tr('ComfyUI 位置（選填，含 models 的目錄）','ComfyUI folder containing models (optional)')]].map(([k,l])=>`<div class="field"><label for="m-${k}">${l}</label><input id="m-${k}" value="${esc(x[k]||'')}"></div>`).join('')}<label class="check"><input type="checkbox" id="m-vlm-enabled" ${m&&m.vlm_enabled!==false?'checked':''}>${tr('啟用 VLM 提示詞強化與圖片描述（選配）','Enable optional VLM enhancement and captions')}</label><small>${vlmHintForSetup()}</small><div class="actions">${vramField('m-vram',x.default_vram_gb??'')}${m?btn('save-machine-vram',tr('只儲存預設 VRAM','Save VRAM only')):''}</div><p class="help">${tr('只套用於新草稿，留空由 Tela 自動管理。','Applies to new drafts only. Leave blank for automatic allocation.')}</p><label class="check"><input id="m-gpu-guard" type="checkbox" ${x.wait_for_gpu!==false?'checked':''}>等待現有 GPU 工作完成後才開始</label>${h3Field(x)}${profileFieldsHtml()}<details><summary>環境變數</summary><div class="field"><label for="m-env">JSON</label><textarea id="m-env" rows="5">${esc(JSON.stringify(x.env||{},null,2))}</textarea></div></details><p class="help">有執行或排隊中的任務時，需先完成或取消後才能變更設定。</p><div class="actions"><button class="primary" data-action="machine-save">儲存設定</button>${btn('close-dialog',tr('取消','Cancel'))}</div>`);setupH3(x);}
function elapsedLabel(j){return j.elapsed_seconds==null?'':I18N.tpl`<small class="elapsed" title="${j.elapsed_estimated?I18N.t('舊任務估計值，可能包含等待時間'):I18N.t('實際執行時間，包含前後處理，不含排程等待')}">耗時 ${Number(j.elapsed_seconds).toLocaleString(I18N.locale(),{maximumFractionDigits:1})} 秒${j.elapsed_estimated?I18N.t('（估計）'):''}</small>`;}
function jobSpecLabel(c){
 if(c.latent_target_size)return 'Seed '+c.seed+' · '+esc(c.size)+' → '+esc(resolutionLabel(c));
 if(c.kind==='facefix_pro')return (c.options.preview_only?tr('僅追蹤遮罩','Mask preview'):c.options.crop_mp+' MP · '+c.options.steps+' steps')+' · '+esc(c.final_size);
 if(c.kind==='enhance_prompt')return esc(storyName(c.items[0].kind,c.route))+' · '+c.items.length;if(c.adapter==='maintenance')return I18N.t('維護工作');if(c.kind.endsWith('_prompt'))return c.images.length+I18N.t(' 張圖片');if(c.kind==='latent_decode')return c.refs.length+' Latent → '+esc(c.output_ext.toUpperCase());if(c.kind==='upscale')return esc(c.options.upscaler)+I18N.t(' · 沿用來源時間線');if(c.kind==='refmod_build')return I18N.t('烘焙參考，產生 RefMod');if(c.kind==='storyboard'){const shots=c.options.shots;return (Array.isArray(shots)?shots.length:shots.shots.length)+I18N.t(' 鏡 · 提示詞與 seed 逐鏡保存');}return 'Seed '+c.seed+' · '+esc(resolutionLabel(c));}
function resolutionLabel(c){const [w,h]=String(c.final_size||c.size||'').split('x').map(Number);return w&&h?`${w}×${h} · ${(w*h/1e6).toFixed(2)} MP`:'—';}
function jobImages(c){return c.images.length?c.images:[c.options?.first_frame_id,c.options?.last_frame_id].filter(Boolean).map(id=>c.asset_map?.[id]).filter(Boolean);}
function jobVoiceNames(c){return (c.refs||[]).filter(r=>c.asset_map?.[r.id]?.category==='ref_voice').map(r=>r.name).join('、');}
function storyName(kind,id){
 const r=taskCatalog[kind]?.story_routes?.find(r=>r.id===id);
 return r?(I18N.language==='en'?r.label_en:r.label):id;
}
function canEnhance(j){
 return j.status==='draft'&&!j.dispatched&&!j.skipped&&taskCatalog[j.config.kind]?.story_routes?.length;
}
function enhancing(j){
 return j.enhancement&&!['succeeded','failed','cancelled'].includes(j.enhancement.status);
}
function awaitingAutoApply(j){const p=j.pose_alignment;return canEnhance(j)&&enhancing(j)&&j.enhancement.auto_apply||p&&(p.applied===0&&!['failed','cancelled'].includes(p.status)||['aligning','enhancing'].includes(p.phase));}
function ready(j){
 const e=j.enhancement;
 return canEnhance(j)&&!enhancing(j)&&e?.result?.prompts?.length&&!e.stale&&!e.applied;
}
function enhancementTarget(c){
 return vm.state.batches.find(b=>b.id===c.target_batch);
}
function enhancePanel(b){
 if(b.kind==='enhance_prompt'){
  const target=enhancementTarget(b.jobs[0].config);
  const hint=target?.status==='draft'?I18N.t('完成後可回原草稿查看套用狀態和最終提示詞。'):I18N.t('可查看或複製強化提案，已送出的工作會保留原設定。');
  return I18N.tpl`<section class="panel enhance-panel"><h2>提示詞強化</h2><p class="help">${hint}</p>${target?`<a class="button" href="#batch/${target.id}">${target.status==='draft'?I18N.t('回到原草稿'):I18N.t('查看原工作')}</a>`:''}</section>`;
 }
 const jobs=b.jobs.filter(canEnhance);
 if(!jobs.length)return '';
 const pending=jobs.filter(enhancing),ok=jobs.filter(ready),available=jobs.length-pending.length;
 const queuedAfter=pending.some(j=>j.enhancement.auto_enqueue);
 return I18N.tpl`<section class="panel enhance-panel"><div class="section-head"><h2>提示詞強化</h2>${queuedAfter?tr('整批套用成功後將自動排入任務','Will queue after all prompts are applied'):''}<div class="actions">
 ${ok.length?I18N.tpl`<button data-action="enhance-apply">套用全部可用提案 (${ok.length})</button>`:''}
 <button data-action="enhance" ${available&&canExpand(b.kind)?'':'disabled'}>強化整批 (${available})</button></div></div>
 <p class="help">${canExpand(b.kind)?b.kind.startsWith('ideogram')?tr('可選擇 Magic Prompt 產生結構化 JSON，或使用一般提示詞強化。','Choose Magic Prompt for structured JSON or a standard enhancement method.'):I18N.t('VLM 會逐組分析素材和故事連戲。預設自動套用成功的提示詞，完成後仍可編輯。'):vlmHint()}</p>
 ${!queuedAfter&&pending.some(awaitingAutoApply)?I18N.tpl`<p class="notice">正在強化提示詞，完成後即可送入排程。</p>`:''}
 ${pending.length?I18N.tpl`<a class="button" href="#batch/${pending[0].enhancement.batch}">查看強化進度 (${pending.length})</a>`:''}</section>`;
}
function enhanceButtons(j){
 if(!canEnhance(j))return '';
 const e=j.enhancement;
 if(enhancing(j))return I18N.tpl`<a class="button" href="#batch/${e.batch}">強化中</a>`;
 const failed=(e?.status==='failed'||e?.result?.error)&&!e.result?.prompts;
 return (e?.result?.prompts?I18N.tpl`<button data-action="enhance-review" data-id="${j.id}">${e.stale?I18N.t('查看舊提案'):e.applied?I18N.t('已套用提案'):I18N.t('比較提案')}</button>`:'')+
 (failed?`<small class="error-text">${esc(e.result?.error||I18N.t('強化失敗'))}</small>`:'')+
 `<button data-action="enhance" ${canExpand(j.config.kind)?'':'disabled'} data-id="${j.id}">${failed?I18N.t('重新強化此項'):I18N.t('提示詞強化')}</button>`;
}
async function openEnhance(id,subset){
 const b=vm.batch,jobs=b.jobs.filter(j=>canEnhance(j)&&!enhancing(j)&&(!id||j.id===id)&&(!subset||subset.has(j.id)));if(!jobs.length)throw Error(tr('沒有可強化項目','No eligible items'));
 const whole=!id&&jobs.length===b.jobs.filter(j=>j.status==='draft'&&!j.skipped&&!j.dispatched).length;
 const previous=(id||subset)?jobs[0]?.enhancement:null;
 const retry=(previous?.status==='failed'||previous?.result?.error)&&!previous.result?.prompts;
 const original=retry?(await api('jobs.get',{id:previous.worker})).config:null;
 if(vm.batch?.id!==b.id)return;
 vm.enhanceRequest={id:b.id,ids:jobs.map(j=>j.id)};
 showDialog(I18N.t('提示詞強化'),I18N.tpl`<div class="form-grid">
 <div class="field"><label for="story-route">${tr('提示詞強化方式','Enhancement method')}</label><select id="story-route">${taskCatalog[b.kind].story_routes.map(r=>`<option value="${r.id}">${esc(storyName(b.kind,r.id))}</option>`).join('')}</select></div>
 <div class="field"><label for="story-machine">Muse-Glimmer-1.5 · VLM 執行機器</label><select id="story-machine">${machineOptions(b.machine,true)}</select></div></div>
 <p class="help">${b.kind==='motion'?tr('單獨分析原圖，每段取前、中、後三幀，交界共用。相同素材會重用分析結果。','Analyze the picture separately. Sample start, middle and end per segment. Reuse shared boundaries and cached observations.'):b.kind.startsWith('ideogram')?tr('Muse-Glimmer-1.5 產生 Ideogram 結構化 JSON。編輯時依序讀取主圖與次要參考圖。','Muse-Glimmer-1.5 generates structured Ideogram JSON. Edits use the primary image followed by the references in order.'):I18N.t('故事節奏會配合原片長。影片採樣關鍵畫面，音訊分析停頓，不會自動轉錄。')}</p>
 ${jobs.some(j=>j.window_plan?.shared)?'<p class="notice">'+tr('將依實際片長分配動作與台詞，每段產生獨立提示詞。強化後可在草稿確認時間與內容。','Actions and lines will be allocated to timed windows. Review each prompt on the draft.')+'</p>':''}
 <div class="field"><label for="story-brief">${b.kind.startsWith('ideogram')?tr('畫面或編輯補充說明（可留空）','Additional instructions (optional)'):I18N.t('故事方向與逐字對白（可留空）')}</label><textarea id="story-brief" rows="5" maxlength="12000"></textarea></div>
 <label class="check"><input type="checkbox" id="story-auto-apply" checked>自動套用強化成功的提示詞</label>
 ${whole?I18N.tpl`<label class="check"><input type="checkbox" id="story-auto-enqueue">套用後自動排入任務</label><p class="help">整批成功套用後才排隊。若有失敗、跳過或修改，會保留草稿供檢查。</p>`:''}
 <button class="primary" data-action="enhance-submit">開始強化 (${jobs.length})</button>`);
 if(whole)$('#story-auto-apply').addEventListener('change',e=>{
  const queue=$('#story-auto-enqueue');queue.disabled=!e.target.checked;if(queue.disabled)queue.checked=false;
 });
 if(original){
  $('#story-brief').value=original.brief||'';
  $('#story-route').value=original.route;
  if(!vlmBlocked('enhance_prompt',original.machine.id))$('#story-machine').value=original.machine.id;
 }
}
async function reviewSuggestion(j){
 const e=j.enhancement,r=e.result,shots=j.config.options?.shots;vm.reviewWorker=e.worker;
 let before=shots?(shots.shots||shots).map(s=>s.prompt):[j.config.prompt];
 if(e.applied&&!e.stale){
  const original=(await api('jobs.get',{id:e.worker})).config.items.find(x=>x.id===j.id);
  if(vm.reviewWorker!==e.worker||vm.batch?.id!==j.batch)return;
  const oldShots=original.controls.shots;
  before=oldShots?(oldShots.shots||oldShots).map(s=>s.prompt):[original.prompt];
 }
 const compare=r.prompts.map((p,i)=>I18N.tpl`<p>${i+1} · ${esc(r.modes[i])}</p>${promptDiff(before[i],p)}
 <details><summary>${e.applied&&!e.stale?I18N.t('強化前提示詞'):I18N.t('目前提示詞')}</summary><p class="proposal-text">${esc(before[i])}</p></details>
 <div class="field"><label>強化提案</label><textarea readonly rows="10">${esc(p)}</textarea></div>`).join('');
 showDialog(storyName(j.config.kind,r.route),I18N.tpl`<details><summary>素材觀察與故事安排</summary><p class="proposal-text">${esc([...r.observations,r.story].join('\n\n'))}</p></details>
 ${compare}${ready(j)?I18N.tpl`<button class="primary" data-action="enhance-apply" data-id="${j.id}">套用此提案</button>`:e.applied&&!e.stale?I18N.t('已套用提案'):I18N.t('草稿已變更，請重新強化。')}`);
}
async function refreshDraft(id){
 const b=await api('batches.get',{id});
 if(vm.batch?.id===id){vm.batch=b;renderBatch();}
}

function enhanceProgress(j){
 const p=j.remote?.progress||{},stages={loading:'載入模型',gb10_loading:'載入模型',ready:'載入模型',magic_prompt:'Magic Prompt · JSON',sampling:'擷取參考素材',analysis:'分析素材',story:'檢查故事連戲',writing:'撰寫提示詞',repair:'修正格式',complete:'處理完畢'};
 const item=j.config.items?.[p.done],windows=item?.plan_frames||item?.windows;
 const current=windows&&p.shot?' · '+tr('分段 ','Window ')+Number(p.shot)+' / '+windows.length:'';
 return I18N.tpl`<p class="notice">提示詞強化 · ${esc(I18N.t(stages[p.stage])||states[j.status])} ${p.total?Number(p.done)+' / '+Number(p.total):''}${current}</p>`;
}
function enhancementResults(j){
 const results=j.remote?.suggestions||[];
 if(!results.length)return '';
 const c=j.config;
 return results.map(r=>{
  const item=c.items.find(x=>x.id===r.id);
  if(!item)return '';
  const names=item.assets.map(id=>c.asset_map[id]?.name).filter(Boolean).join(' × ');
  const prompts=(r.prompts||[]).map((text,i)=>I18N.tpl`<div class="field">
   <label>${esc(r.modes?.[i])} · ${i+1}</label>
   <textarea rows="8" readonly>${esc(text)}</textarea></div>`).join('');
  return `<details class="enhance-result" ${results.length===1?'open':''}><summary>${esc(names||labels[item.kind])}</summary>${r.error?`<p class="error-text">${esc(r.error)}</p>`:prompts}</details>`;
 }).join('');
}
function jobVersion(j){return [j.config?.kind==='enhance_prompt'?[j.remote?.progress?.stage,j.remote?.progress?.done,j.remote?.progress?.shot].join('/'):'',j.status,j.revision,j.dispatched,j.skipped,j.enhancement?.worker,j.enhancement?.status,j.pose_alignment?.worker,j.pose_alignment?.status,j.pose_alignment?.applied,j.pose_alignment?.phase,!!j.remote?.files?.['output.'+(j.config?.output_ext||'mp4')],j.recycled].join(':');}
function jobBadge(j){return j.skipped&&j.status==='cancelled'?I18N.tpl`<span class="badge cancelled">已跳過</span>`:badge(j.status);}
function vramValue(c){
 if(Object.hasOwn(c,'vram_gb'))return c.vram_gb??'';
 const raw=String(c.vram_budget||c.options?.vram_budget||'auto'),m=raw.match(/^([0-9.]+)(gb|mb)$/i);
 return m?Number(m[1])/(m[2].toLowerCase()==='mb'?1024:1):'';
}
function vramField(id,value,disabled=false,mixed=false){return I18N.tpl`<div class="field"><label for="${id}">VRAM 上限（GB）</label><input id="${id}" type="number" min="0.1" step="0.1" value="${esc(value)}" placeholder="${mixed?I18N.t('設定不一致'):I18N.t('不設限（自動）')}" ${disabled?'disabled':''}></div>`;}
function readVram(id){const raw=$('#'+id).value.trim();if(!raw)return null;const n=Number(raw);if(!Number.isFinite(n)||n<=0)throw Error(I18N.t('VRAM 上限請填正數，或留空使用自動管理。'));return n;}
function batchResources(b){
 const jobs=b.jobs.filter(j=>!j.dispatched&&!j.skipped&&['draft','queued'].includes(j.status));
 if(!jobs.length||!taskCatalog[b.kind]?.vram_budget_supported)return '';
 const values=[...new Set(jobs.map(j=>vramValue(j.config)))];
 return I18N.tpl`<section class="panel batch-resources"><h2>生成資源設定</h2><p class="help">留空由 Tela 自動管理；只套用到尚未派送的工作，送入排程時也會套用此值。</p><div class="inline-form">${vramField('batch-vram',vm.resourceDraft?.id===b.id?vm.resourceDraft.value:values.length===1?values[0]:'',false,values.length>1)}<button data-action="batch-resources" data-id="${b.id}">套用至待執行項目</button></div>${b.kind==='facefix'?I18N.t('<p class="help">此預算適用於 Tela 生成，不包含 SAM3 前處理。</p>'):''}</section>`;
}
function jobActions(j){
 const ext=j.config.output_ext||'mp4',file='output.'+ext;
 const canRecycle=j.status==='succeeded'&&['mp4','png','wav'].includes(ext)&&j.remote?.files?.[file]&&!j.recycled?.includes(file);
 const recycleButton=`<button class="danger" data-action="recycle" data-id="${j.id}" ${canRecycle?'':'disabled'}>${tr('刪除成品','Delete result')}</button>`;
 const editable=!j.dispatched&&['draft','queued'].includes(j.status),form=taskCatalog[j.config.kind]?.form;
 const prompt=j.config.prompt!==undefined&&(taskCatalog[j.config.kind]?.adapter==='segments'||form?.fields.some(x=>['prompt','shots','designer'].includes(x)));
 const stoppable=['draft','queued','running'].includes(vm.batch.status)&&!['succeeded','failed','cancelled','cancelling'].includes(j.status);
 return jobBadge(j)+enhanceButtons(j)+extraJobButtons(j)+recycleButton+(prompt?`<button data-action="job-edit" data-id="${j.id}">${editable?I18N.t('編輯 prompt'):I18N.t('最終 prompt')}</button>`:'')+
 (!prompt&&editable&&taskCatalog[j.config.kind]?.vram_budget_supported?I18N.tpl`<button data-action="job-resource" data-id="${j.id}">設定 VRAM</button>`:'')+
 (stoppable?`<button data-action="job-stop" data-id="${j.id}">${j.dispatched?I18N.t('中斷此項'):I18N.t('跳過此項')}</button>`:'')+
 (j.config.kind==='enhance_prompt'&&j.status==='failed'
   ?(enhancementTarget(j.config)?.status==='draft'?I18N.tpl`<a class="button" href="#batch/${j.config.target_batch}">回草稿重試失敗項目</a>`:'')
   :['failed','cancelled'].includes(j.status)&&vm.batch.status!=='cancelling'?`<button data-action="job-retry" ${j.skipped&&!j.dispatched?'data-restore-skipped':''} ${vlmBlocked(j.config.kind,vm.batch.machine)?'disabled':''} data-id="${j.id}">${j.skipped&&!j.dispatched?I18N.t('恢復此項'):I18N.t('續跑重試')}</button>`:'');
}
function renderBatch(){
 prepareSelection(vm.batch);
 const b=vm.batch,tasks=b.jobs,current=tasks.find(j=>j.id===vm.job?.id)||tasks.find(j=>!['succeeded','cancelled'].includes(j.status))||tasks[0];
 $('#main').innerHTML=title(esc(b.name),I18N.tpl`${esc(labels[b.kind])} · ${esc(vm.state.machines.find(m=>m.id===b.machine)?.name||b.machine)} · ${tasks.length} 部／項`,I18N.tpl`<div class="actions">${b.status==='draft'?I18N.tpl`<button class="primary" data-action="enqueue" data-id="${b.id}" ${tasks.some(awaitingAutoApply)||vlmBlocked(b.kind,b.machine)?'disabled':''}>確認後送入排程</button>`:''}${current&&taskCatalog[b.kind]?.form&&b.kind!=='enhance_prompt'&&current.config.adapter!=='maintenance'&&!vlmBlocked(b.kind,b.machine)?btn('reuse-job',tr('重開原任務','Reopen task')):''}<a class="button" href="#queue">回到佇列</a></div>`)+enhancePanel(b)+resourcePanel(b)+selectionBar(b)+I18N.tpl`<div class="two-pane"><section class="panel"><div class="section-head"><h2>逐項任務</h2><small class="job-legend"><span class="view-tone">${tr("查看","View")}</span> · <span class="run-tone">${tr("執行","Run")}</span> · <span class="edit-tone">${tr("設定與編輯","Edit")}</span></small>${badge(b.status)}</div><p class="help">尚未派送的任務可修改最終 prompt、seed 與 VRAM。跳過或中斷一項不會停止其他項目。</p>${tasks.map((j,i)=>`<div class="job-row ${j.id===current?.id?'selected':''}" data-job-id="${j.id}" data-job-version="${jobVersion(j)}" tabindex="0" role="option" aria-selected="${j.id===current?.id}"><div class="pair-thumbs">${draftCheck(j)}${jobImages(j.config).slice(0,2).map(a=>I18N.tpl`<img loading="lazy" src="/media/thumb/${a.id}" alt="角色">`).join('')}${j.config.source&&j.config.kind!=='lip'?I18N.tpl`<img loading="lazy" src="/media/thumb/${j.config.source.id}" alt="動作來源">`:''}</div><div><div class="job-name">${i+1}. ${j.config.story_ref?esc(j.config.story_ref.name)+' · ':''} ${esc(jobImages(j.config).map(a=>a.name).join(j.config.images.length?'、':' → ')||labels[j.config.kind])}${j.config.source?'<br>× '+esc(j.config.source.name):jobVoiceNames(j.config)?'<br>× '+esc(jobVoiceNames(j.config)):''}</div><small>${jobSpecLabel(j.config)}</small>${!j.config.comfy&&taskCatalog[j.config.kind]?.vram_budget_supported?`<small>VRAM ${vramValue(j.config)===''?I18N.t('不設限（自動）'):esc(vramValue(j.config))+' GB'}</small>`:''}${elapsedLabel(j)}${j.error?`<div class="error-text">${esc(j.error)}</div>`:''}</div><div class="actions job-controls">${jobActions(j)}</div></div>`).join('')}</section><section class="panel preview" id="job-preview"></section></div>`;
 if(current)selectJob(current);filterDraft();
}
function resultPreview(j){
 const c=j.config,ext=c.output_ext||'mp4',name='output.'+ext,url=`/media/result/${j.id}/${name}`;
 const comparison=!!j.remote?.files?.['comparison.mp4']&&!j.recycled?.includes('comparison.mp4');
 if(j.recycled?.includes(name))return `<p class="notice">${tr('主成品已移至 Windows 資源回收桶。','The main output was moved to the Windows Recycle Bin.')}</p>${comparison?`<button data-action="show-result" data-name="comparison.mp4">${tr('顯示比較','Show comparison')}</button><video id="result-video" controls playsinline preload="auto" src="/media/result/${j.id}/comparison.mp4#t=0.1"></video><a class="button" id="result-download" download="${j.id}_compare.mp4" href="/media/result/${j.id}/comparison.mp4">${tr('下載比較影片','Download comparison')}</a>`:''}`;
 let media=ext==='png'?I18N.tpl`<img class="result-image" src="${url}" alt="生成圖片">`:ext==='safetensors'&&c.kind==='latent_decode'?tr('合併的 H3 Latent 可用於續接或解碼。','The merged H3 latent is ready to extend or decode.'):ext==='safetensors'?`<p class="notice">${j.remote?.refmod_asset_id?I18N.t('RefMod 已加入素材庫，可直接選用 RefMod Render。'):I18N.t('RefMod 已完成，可命名並加入素材庫。')}</p>`:ext==='wav'?`<audio controls preload="none" src="${url}"></audio>`:`<video id="result-video" controls playsinline preload="auto" src="${url}#t=0.1"></video>`;
 const pro=j.remote?.files?.['mask.mp4']&&!j.recycled?.includes('mask.mp4')?`<div class="actions">${comparison?'':`<button data-action="show-result" data-name="output.mp4">${tr('顯示結果','Show result')}</button>`}<button data-action="show-result" data-name="mask.mp4">${tr('顯示遮罩','Show mask')}</button><a class="button" download="${j.id}_mask.mp4" href="/media/result/${j.id}/mask.mp4">${tr('下載遮罩','Download mask')}</a>${c.options.preview_only?btn('reuse-tracking',tr('沿用追蹤建立修復任務','Reuse tracking for repair')):''}</div>`:'';
 const latent=j.remote?.files?.['output.safetensors']&&ext!=='safetensors'?`<div class="actions"><a class="button" download="${j.id}.safetensors" href="/media/result/${j.id}/output.safetensors">${tr('下載 Latent','Download latent')}</a><button data-action="result-import" data-ext="safetensors" data-id="${j.id}">${tr('將 Latent 加入素材庫','Save latent to library')}</button></div>`:'';
 return I18N.tpl`${latent}${pro}${comparison?I18N.t('<div class="actions"><button data-action="show-result" data-name="output.mp4">顯示結果</button><button data-action="show-result" data-name="comparison.mp4">顯示比較</button></div>'):''}${media}<div class="actions"><button data-action="result-import" data-id="${j.id}">改名並加入素材庫</button></div><p class="help">${comparison?I18N.t('比較影片左側來源、右側結果，每格寬高縮為50%。'):I18N.t('原生模式失敗重試會重新執行；已提交且驗證一致的成品可重用。')}</p><a class="button" id="result-download" download="${j.id}.${ext}" href="${url}">下載 ${j.id}${name==='comparison.mp4'?'_compare.mp4':'.'+ext}</a>`;
}
function selectJob(j){$('#job-preview').scrollTop=0;const changed=vm.job?.id!==j.id;vm.job=j;if(changed){vm.lastLog=0;vm.logs='';}const c=j.config,r=j.remote||{},p=r.progress||{};if(j.status==='draft'&&('prompt' in c||c.kind==='storyboard')){previewDraft(j);watchJobList();return;}$('#job-preview').innerHTML=I18N.tpl`<div class="section-head"><h2>執行紀錄與結果</h2>${jobBadge(j)}</div><small class="mono">${j.id.slice(0,12)}</small>${elapsedLabel(j)}${p.total&&c.kind!=='enhance_prompt'?I18N.tpl`<progress id="job-progress" value="${p.done}" max="${p.total}"></progress><p id="progress-label" class="help">已完成 ${p.done} / ${p.total} 段。單段生成細節見下方 Tela log。</p>`:''}${c.kind==='enhance_prompt'?enhanceProgress(j)+enhancementResults(j):j.status==='succeeded'&&c.adapter==='maintenance'?I18N.t('<div class="notice">程式維護已完成。新建立的任務使用目前設定的版本；既有工作保持原執行版本。</div>'):(j.remote?.files?.['output.'+(c.output_ext||'mp4')]||j.status==='succeeded')&&!c.kind.endsWith('_prompt')?resultPreview(j):c.kind.endsWith('_prompt')&&j.status==='succeeded'?I18N.t('<div class="notice">提示詞已生成。請到素材頁查看、編輯；新建影片任務會使用這次描述。</div>'):'<div class="notice">'+(j.skipped&&j.status==='cancelled'?I18N.t('此項已跳過；其他項目照常排程。'):j.status==='draft'?I18N.t('草稿尚未執行。檢查 prompt 後送入排程。'):j.status==='queued'?I18N.t('等待同一台機器前面的任務完成。'):I18N.t('執行狀態與日誌會自動更新。'))+'</div>'}${(r.prompt_conflicts||[]).map((x,i)=>I18N.tpl`<div class="notice">有較新的人工修改，已保留目前描述。<button data-action="prompt-proposal" data-index="${i}">查看 VLM 提案</button></div>`).join('')}<div class="section-head top-spaced"><h3>自動保存的 log</h3><a class="button small" href="/api/health" data-action="download-log">下載</a></div><pre class="log" id="run-log"></pre><details open><summary>執行程式即時 log</summary><pre class="log" id="native-log"></pre></details>`;watchJobList();$('#run-log').textContent=vm.logs;$('#native-log').textContent=p.native_tail||I18N.t('尚無分段 log。');pollLog().catch(error);}
async function pollLog(){if(!vm.job||!$('#run-log'))return;const id=vm.job.id;const d=await api('jobs.logs',{id,offset:vm.lastLog});if(vm.job?.id!==id)return;vm.lastLog=d.offset;vm.logs=(vm.logs+d.text).slice(-120000);const el=$('#run-log');if(el){const bottom=el.scrollHeight-el.scrollTop-el.clientHeight<40;el.textContent=vm.logs;if(bottom)el.scrollTop=el.scrollHeight;}}
function jobEditor(j){
 vm.editJob=j;const editable=!j.dispatched&&['draft','queued'].includes(j.status),story=j.config.kind==='storyboard';
 const fields=story?I18N.tpl`<div class="field"><label for="edit-shots">逐鏡 Prompt、seed 與設定（JSON）</label><textarea class="prompt" id="edit-shots" ${editable?'':'readonly'}>${esc(JSON.stringify(j.config.options.shots,null,2))}</textarea></div>`:I18N.tpl`<div class="field"><label for="edit-seed">Seed</label><input id="edit-seed" type="number" min="0" max="4294967295" value="${j.config.seed}" ${editable?'':'readonly'}></div><div class="field"><label for="edit-prompt">最終 prompt</label><textarea class="prompt" id="edit-prompt" ${editable?'':'readonly'}>${esc(j.config.prompt)}</textarea></div>`;
 showDialog(story?I18N.t('分鏡最終設定'):I18N.t('最終 prompt'),`<p class="help">${editable?I18N.t('修改只影響這項尚未送出的工作。'):I18N.t('此任務已派送，以下為實際送出的設定。')}</p>${posePanel(j,'editor')}${windowPreview(j)}${fields}${!j.config.comfy&&taskCatalog[j.config.kind]?.vram_budget_supported?vramField('edit-vram',vramValue(j.config),!editable):''}${editable?I18N.t('<button class="primary" data-action="job-save">儲存此項設定</button>'):''}`);
}
function resourceEditor(j){vm.editJob=j;showDialog(I18N.t('設定 VRAM'),vramField('edit-vram',vramValue(j.config))+I18N.t('<button class="primary" data-action="job-save">儲存此項設定</button>'));}
const actions={
 'enhance':b=>openEnhance(b.dataset.id),
 'enhance-submit':async()=>{
   const args={...vm.enhanceRequest,route:$('#story-route').value,machine:$('#story-machine').value,brief:$('#story-brief').value,auto_apply:$('#story-auto-apply').checked,auto_enqueue:!!$('#story-auto-enqueue')?.checked};
   await api('batches.enhance',args);$('#dialog').close();await refreshDraft(args.id);await refresh();
 },
 'enhance-review':b=>reviewSuggestion(vm.batch.jobs.find(j=>j.id===b.dataset.id)),
 'enhance-apply':async b=>{
   const id=vm.batch.id,ids=b.dataset.id?[b.dataset.id]:vm.batch.jobs.filter(ready).map(j=>j.id);
   const workers=Object.fromEntries(vm.batch.jobs.filter(j=>ids.includes(j.id)).map(j=>[j.id,b.dataset.id?vm.reviewWorker:j.enhancement.worker]));
   await api('batches.apply_enhancements',{id,ids,workers});$('#dialog').close();await refreshDraft(id);
 },
 'batch-resources':async b=>{vm.batch=await api('batches.resources',{id:b.dataset.id,vram_gb:readVram('batch-vram')});vm.resourceDraft=null;renderBatch();},
 'job-resource':b=>resourceEditor(vm.batch.jobs.find(j=>j.id===b.dataset.id)),
 'job-stop':async b=>{const j=vm.batch.jobs.find(j=>j.id===b.dataset.id);try{await api(j.dispatched?'jobs.cancel':'jobs.skip',{id:j.id,revision:j.revision});}finally{vm.batch=await api('batches.get',{id:vm.batch.id});await refresh();renderBatch();}},
 'result-import':async b=>{const j=await api('jobs.get',{id:b.dataset.id});vm.importJob=j;const ext=b.dataset.ext||j.config.output_ext||'mp4';vm.importArtifact='output.'+ext;const categories=ext==='png'?['ref_pics','ref_char','ref_objects','ref_masks']:ext==='mp4'?['ref_vids']:ext==='wav'?['ref_voice']:(j.config.kind==='latent_decode'||j.config.options?.keep_latent)?['ref_latents']:['ref_mods'];const id=j.remote?.result_assets?.['output.'+ext]||j.remote?.refmod_asset_id;const a=assetById(id);showDialog(I18N.t('改名並加入素材庫'),I18N.tpl`<div class="field"><label for="result-asset-name">素材名稱</label><input id="result-asset-name" maxlength="160" value="${esc(a?.name||j.config.options?.name||I18N.t('生成_')+j.id.slice(0,8))}"></div><div class="field"><label for="result-category">素材分類</label><select id="result-category">${categories.map(c=>`<option value="${c}">${cats[c]}</option>`).join('')}</select></div><p class="help">素材庫保留獨立副本，清除工作紀錄後仍可使用；results 中的原始成品保持原檔名。</p><button class="primary" data-action="result-import-save">儲存到素材庫</button>`);},
 'result-import-save':async()=>{const job=vm.importJob;await api('jobs.import_result',{id:job.id,artifact:vm.importArtifact,name:$('#result-asset-name').value,category:$('#result-category').value});await loadAssets();const batch=await api('batches.get',{id:job.batch});if(vm.batch?.id===job.batch){vm.batch=batch;renderBatch();}$('#dialog').close();},
 'result-page':b=>{vm.resultPage=Number(b.dataset.page);renderQueue();$('#recent-results').scrollIntoView({block:'start'});},
 'asset-delete':async b=>{const id=b.dataset.id,q=$('#asset-search').value;await api('assets.delete',{id,revision:Number(b.dataset.revision)});for(const set of [vm.assetSet,vm.imageSet,vm.secondarySet,vm.sourceSet,vm.voiceSet,vm.firstSet,vm.lastSet,vm.canvasSet,vm.maskSet])set.delete(id);await loadAssets();await refresh();renderAssets();$('#asset-search').value=q;filterAssets();},
 'open-compose':()=>{if(vm.page!=='compose')location.hash='compose';},
 'prompt-template':()=>{const d=taskCatalog[vm.kind],locked=$('#native-audio')?.value==='selected';$('#native-prompt').value=(locked?d.prompt_template_locked:null)||d.prompt_template||'';},
 'refmod-register':async b=>{const job=await api('jobs.get',{id:b.dataset.id});vm.refmodJob=job;const a=job.remote?.refmod_asset_id?await api('assets.get',{id:job.remote.refmod_asset_id}):null;showDialog(I18N.t('命名並加入 RefMod 素材庫'),I18N.tpl`<div class="field"><label for="refmod-name">RefMod 名稱</label><input id="refmod-name" maxlength="160" value="${esc((a?.name||job.config.options.name||'RefMod_'+job.id.slice(0,8)).replace(/\.safetensors$/i,''))}"></div><p class="help">素材庫保留獨立副本；清除任務紀錄後仍可使用。</p><button class="primary" data-action="refmod-save">儲存到素材庫</button>`);},
 'refmod-save':async()=>{const job=vm.refmodJob,name=$('#refmod-name').value.trim();if(!name)throw Error(I18N.t('請輸入 RefMod 名稱。'));await api('jobs.import_refmod',{id:job.id,name});await loadAssets();const batch=await api('batches.get',{id:job.batch});if(vm.batch?.id===job.batch){vm.batch=batch;renderBatch();}$('#dialog').close();},
 'asset-rename':b=>{vm.renameAsset=assetById(b.dataset.id);showDialog(I18N.t('修改素材名稱'),I18N.tpl`<div class="field"><label for="asset-name">名稱</label><input id="asset-name" value="${esc(vm.renameAsset.name)}"></div><button data-action="asset-rename-save">儲存名稱</button>`);},
 'asset-rename-save':async()=>{await api('assets.rename',{id:vm.renameAsset.id,revision:vm.renameAsset.revision,name:$('#asset-name').value});$('#dialog').close();await loadAssets();renderAssets();},
 'refresh':async()=>{await refresh();if(vm.batch){vm.batch=await api('batches.get',{id:vm.batch.id});renderBatch();}else{if(['assets','compose','stories'].includes(vm.page))await loadAssets();render();}},
 'restart-hub':restartHub,
 'close-dialog':()=>$('#dialog').close(),
 'scan':async()=>{const r=await api('assets.scan');await loadAssets();await refresh();renderAssets();},
 'asset-tab':async b=>{vm.category=b.dataset.category;vm.assetSet.clear();renderAssets();},
 'asset-edit':b=>assetEditor(assetById(b.dataset.id)),
 'asset-save':async()=>{const a=vm.editAsset;await api('assets.edit',{id:a.id,revision:a.revision,description:$('#asset-description').value,scene:$('#asset-scene').value});$('#dialog').close();await loadAssets();if(vm.page==='assets')renderAssets();},
 'asset-preview':async b=>{const a=assetById(b.dataset.id)||await api('assets.get',{id:b.dataset.id});showDialog(a.name,a.category==='ref_voice'?`<audio controls preload="none" src="/media/asset/${a.id}" style="width:100%"></audio>`:a.category==='ref_latents'?`<a class="button" download href="/media/asset/${a.id}">${tr('下載 Latent','Download latent')}</a>`:a.category==='ref_mods'?I18N.tpl`<a class="button" download href="/media/asset/${a.id}">下載 RefMod</a>`:/\.(png|jpe?g|webp|bmp)$/i.test(a.blob)?I18N.tpl`<img class="result-image" src="/media/asset/${a.id}" alt="素材">`:`<video controls preload="metadata" src="/media/asset/${a.id}"></video>`,true);},
 'clear-prompts':()=>{
  vm.promptBatch=null;$('.prompt-batch').remove();
  for(const id of ['#native-seconds','#target-segments'])if($(id))$(id).closest('.field').hidden=false;
  updatePairCount();
 },
 'unpick':removeInput,
 'clear-pick':b=>{pickSet(b.dataset.which).clear();$$(`[data-pick="${b.dataset.which}"]`).forEach(x=>x.checked=false);if(b.dataset.which==='canvas'||b.dataset.which==='source'&&taskForm().canvas_role){updateCanvasControls();updateVoiceControls();}updatePairCount();},
 'pick-all':b=>{const set=pickSet(b.dataset.which),items=$$('.pick:not([hidden]) [data-pick]',b.closest('[data-role]')).map(x=>({id:x.value}));const all=items.every(a=>set.has(a.id));items.forEach(a=>all?set.delete(a.id):set.add(a.id));$$(`[data-pick="${b.dataset.which}"]`).forEach(x=>x.checked=set.has(x.value));if(b.dataset.which==='source'&&taskForm().canvas_role){updateCanvasControls();updateVoiceControls();}updatePairCount();},
 'pro-preview':async()=>{
  if(vm.uploading)throw Error(I18N.t('正在匯入素材，請稍候。'));
  const request=composeRequest();
  request.options.preview_only=true;
  request.name=tr('遮罩預覽 · ','Mask preview · ')+request.name;
  const b=await api('batches.plan',request);
  resetTaskFiles();location.hash='batch/'+b.id;
 },
 'plan':async()=>{if(vm.uploading)throw Error(I18N.t('正在匯入素材，請稍候。'));const b=await api('batches.plan',composeRequest());resetTaskFiles();location.hash='batch/'+b.id;},
 'vlm-selected':async()=>{if(!vm.assetSet.size)throw Error(I18N.t('請先選擇圖片。'));showDialog(I18N.t('生成本地 VLM 提示詞'),I18N.tpl`<p>將為 ${vm.assetSet.size} 張圖片產生提示詞。</p><div class="field"><label for="vlm-machine">執行機器</label><select id="vlm-machine">${machineOptions('local',true)}</select></div><button class="primary" data-action="vlm-plan">建立 VLM 任務草稿</button>`);},
 'vlm-missing':async()=>{
   await loadAssets();
   const count=vm.assets.filter(a=>['ref_char','ref_pics'].includes(a.category)&&missingPromptFields(a).length).length;
   if(!count){showDialog(I18N.t('補上所有缺的提示詞'),I18N.t('<p>所有角色包與場景圖的必要提示詞都已齊全。</p>'));return;}
   showDialog(I18N.t('補上所有缺的提示詞'),I18N.tpl`<p>將補齊 ${count} 個角色包／場景圖缺少的描述，保留已存在的人工文字。</p><div class="field"><label for="vlm-machine">執行機器</label><select id="vlm-machine">${machineOptions('local',true)}</select></div><button class="primary" data-action="vlm-missing-plan">建立補缺草稿</button>`);
 },
 'vlm-missing-plan':async()=>{
   const result=await api('assets.plan_missing_prompts',{machine:$('#vlm-machine').value});
   $('#dialog').close();await refresh();
   if(result.batches.length===1)location.hash='batch/'+result.batches[0].id;
   else {location.hash='queue';renderQueue();showDialog(I18N.t('補缺草稿已建立'),I18N.tpl`<p>共 ${result.images} 張圖片，分為 ${result.batches.length} 組。檢查後可逐組送入排程。</p>${result.batches.map(b=>`<p><a class="button" href="#batch/${b.id}" data-action="open-missing-batch" data-id="${b.id}">${esc(b.name)}</a></p>`).join('')}`);}
 },
 'open-missing-batch':b=>{$('#dialog').close();location.hash='batch/'+b.dataset.id;},
 'vlm-plan':async()=>{const b=await api('batches.plan',{kind:vm.category==='ref_char'?'character_prompt':'motion_prompt',machine:$('#vlm-machine').value,images:[...vm.assetSet]});$('#dialog').close();location.hash='batch/'+b.id;},
 'enqueue':async b=>{
  const id=b.dataset.id;
  if((vm.batch?.id===id?vm.batch:vm.state.batches.find(x=>x.id===id))?.kind==='native_long_video'){
   const draft=await api('batches.get',{id});
   if(draft.jobs.some(j=>!j.skipped&&j.window_plan?.shared)&&!confirm(sharedPromptWarning()+'\n\n'+tr('仍要共用提示詞送出嗎？','Submit with a shared prompt?'))){
    if(vm.batch?.id!==id)location.hash='batch/'+id;
    return;
   }
  }
  if(vm.batch?.id===id&&vm.resourceDraft?.id===id&&$('#batch-vram')){await api('batches.resources',{id,vram_gb:readVram('batch-vram')});vm.resourceDraft=null;}
  await api('batches.enqueue',{id});await refresh();
  if(vm.batch){vm.batch=await api('batches.get',{id:vm.batch.id});renderBatch();}else renderQueue();
 },
 'move':async b=>{const all=vm.state.batches,target=all.find(x=>x.id===b.dataset.id),peers=all.filter(x=>x.status===target.status),at=peers.findIndex(x=>x.id===target.id),to=at+Number(b.dataset.dir);if(to>=0&&to<peers.length){const ids=all.map(x=>x.id),i=ids.indexOf(target.id),next=ids.indexOf(peers[to].id);[ids[i],ids[next]]=[ids[next],ids[i]];await api('batches.reorder',{ids});await refresh();renderQueue();}},
 'clear-completed':async()=>{await api('batches.clear_completed');await refresh();renderQueue();},
 'delete':async b=>{await api('batches.delete',{id:b.dataset.id});await refresh();renderQueue();},
 'machine-check':async b=>{const h=await api('machines.check',{id:b.dataset.id});await refresh();if(vm.page==='machines')renderMachines();else renderQueue();if(!h.ok||!h.vlm_ready&&vm.state.machines.find(m=>m.id===b.dataset.id)?.vlm_enabled!==false)error(Error(I18N.t('部分檢查未通過；請在機器設定展開檢查結果。')));},

 'preview-selection':b=>{const id=$('#'+b.dataset.select).value;if(!id)throw Error(I18N.t('請先選擇素材。'));return actions['asset-preview']({dataset:{id}});},
 'model-rescan':async()=>{
   const request=vm.maintenance,root=$('#model-comfy').value.trim(),preview=vm.maintenancePreview;
   if(modelPathChanged()){
    await api('machines.set_comfy_root',{id:request.machine,comfy_root:root,expected:preview.models.comfy_root});
    await refresh();
   }
   const p=await api('maintenance.prepare',{...request});
   if(request===vm.maintenance&&$('#dialog').open&&$('#model-comfy'))showMaintenance(p);
 },
 'model-group':b=>{
   const selected=new Set(b.dataset.models.split(','));
   const inputs=$$('[data-model-id]');
   for(const input of inputs)input.checked=selected.has(input.dataset.modelId)&&!input.closest(".model-row").querySelector(".model-installed");
   inputs[0]?.dispatchEvent(new Event('change',{bubbles:true}));
 },
 'maintain':async b=>{const request=vm.maintenance={kind:b.dataset.kind,machine:b.dataset.id};showDialog(labels[b.dataset.kind],I18N.t('<p>正在檢查版本與已安裝檔案…</p>'));const p=await api('maintenance.prepare',{...request});if(request===vm.maintenance&&$('#dialog').open)showMaintenance(p);},
 'maintain-check':async()=>{const options={version:$('#maint-version').value,cuda:$('#maint-cuda')?.value||'cu128'};const p=await api('maintenance.prepare',{...vm.maintenance,options});showMaintenance(p);},
 'maintain-enqueue':async()=>{let p=vm.maintenancePreview;if(p.models){if(modelPathChanged())throw Error(tr('請先儲存位置並重新檢查','Save and rescan first'));const models=$$('[data-model-id]:checked').map(x=>x.dataset.modelId);if(!models.length)throw Error(I18N.t('請選擇要檢查與安裝的模型。'));if(models.length!==p.models.items.length)p=await api('models.check',{machine:vm.maintenance.machine,models});}const b=await api('maintenance.enqueue',{id:p.id});$('#dialog').close();await refresh();location.hash='batch/'+b.id;},
 'machine-edit':b=>machineEditor(vm.state.machines.find(m=>m.id===b.dataset.id)),
 'save-machine-vram':async()=>{await saveAndCheck('machines.set_default_vram',{id:vm.editMachine.id,vram_gb:readVram('m-vram')});},
 'machine-save':async()=>{const c={...vm.editMachine,default_vram_gb:readVram('m-vram')};readProfiles(c);for(const k of ['name','transport','address','root','engine_home','python','vlm_python','comfy_root','tela','preset'])c[k]=$('#m-'+k).value;c.vlm_enabled=$('#m-vlm-enabled').checked;c.wait_for_gpu=$('#m-gpu-guard').checked;c.port=Number($('#m-port').value);c.env=JSON.parse($('#m-env').value);await saveAndCheck('machines.save',{config:c});},
 'machine-pause':async b=>{await api('machines.pause',{id:b.dataset.id,paused:b.dataset.paused!=='true'});await refresh();render();},

 'job-edit':b=>jobEditor(vm.batch.jobs.find(j=>j.id===b.dataset.id)),
 'job-save':async()=>{const args={id:vm.editJob.id,revision:vm.editJob.revision};if($('#edit-shots'))args.shots=JSON.parse($('#edit-shots').value);else if($('#edit-prompt'))Object.assign(args,{prompt:$('#edit-prompt').value,seed:Number($('#edit-seed').value)});if($('#edit-vram'))args.vram_gb=readVram('edit-vram');await api('jobs.edit',args);$('#dialog').close();vm.batch=await api('batches.get',{id:vm.batch.id});renderBatch();},
 'job-retry':async b=>{await api('jobs.retry',{id:b.dataset.id});vm.batch=await api('batches.get',{id:vm.batch.id});renderBatch();},
 'show-result':async b=>{const name=b.dataset.name;$('#result-video').src=`/media/result/${vm.job.id}/${name}`;$('#result-download').href=`/media/result/${vm.job.id}/${name}`;$('#result-download').download=vm.job.id+(name==='comparison.mp4'?'_compare.mp4':name==='mask.mp4'?'_mask.mp4':'.mp4');$('#result-download').textContent=I18N.t('下載 ')+$('#result-download').download;
   try{await $('#result-video').play();}catch(e){if(e.name!=='AbortError')throw e;}
 },
 'download-log':async()=>{let offset=0,text='';for(;;){const d=await api('jobs.logs',{id:vm.job.id,offset});text+=d.text;if(d.offset===offset)break;offset=d.offset;}const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));a.download=vm.job.id+'.log';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);},
 'prompt-proposal':b=>{const x=vm.job.remote.prompt_conflicts[Number(b.dataset.index)];const a=assetById(x.id);vm.proposal=x;showDialog(I18N.t('VLM 提案（保留人工修改）'),I18N.tpl`<p class="help">套用時會以目前 revision 再次檢查，確認後才替換素材描述。</p><div class="field"><label for="proposal-description">角色描述</label><textarea id="proposal-description" rows="10">${esc(x.description)}</textarea></div><div class="field"><label for="proposal-scene">場景描述</label><textarea id="proposal-scene" rows="5">${esc(x.scene)}</textarea></div><button class="primary" data-action="proposal-apply">套用此提案</button>`);},
 'proposal-apply':async()=>{const a=await api('assets.get',{id:vm.proposal.id});await api('assets.edit',{id:a.id,revision:a.revision,description:$('#proposal-description').value,scene:$('#proposal-scene').value});$('#dialog').close();},
 'reuse-tracking':()=>{vm.pendingReuse={batch:vm.batch,job:vm.job};location.hash='compose';},
 'reuse-job':()=>{
  const batch=vm.batch,job=batch.jobs.find(j=>j.id===vm.job?.id)||batch.jobs[0];
  vm.pendingReuse={batch,job,all:batch.jobs.length>1};
  location.hash='compose';
 },
 'shutdown':async()=>{
  if(!confirm(tr('確定關閉 Hub？會立即停止派單、中斷執行中及排隊的工作，保留草稿、紀錄和已完成的檔案。離線機器可能無法立即停止。','Shut down Hub? Stop dispatch and cancel running and queued jobs. Drafts, history and completed files are kept. Offline workers may not stop immediately.')))return;
  const result=await api('hub.shutdown',{confirm:true});
  vm.stopping=true;
  $('#connection').classList.remove('online');
  $('#main').innerHTML='<h1></h1><p></p>';
  $('#connection-text').textContent=$('#main h1').textContent=tr('正在關閉 Hub','Shutting down Hub');
  $('#main p').textContent=tr('派單已停止，正在確認工作狀態。','Dispatch stopped. Checking workers.');
  let pending=result.active;
  for(let i=0;i<110;i++){
   await new Promise(resolve=>setTimeout(resolve,500));
   try{const health=await fetch('/api/health',{cache:'no-store'}).then(r=>r.json());pending=health.pending;}
   catch{
    $('#main h1').textContent=$('#connection-text').textContent=tr('Hub 已離線','Hub offline');
    $('#main p').textContent=pending?tr('部分工作尚未確認停止，請在下次啟動時檢查紀錄。','Some stops are unconfirmed. Check history on next launch.'):tr('已保留紀錄，可以關閉此分頁。','History saved. You can close this tab.');
    return;
   }
  }
 },
 'startup':async()=>{const s=await api('autostart');const r=await api('autostart',{action:s.enabled?'disable':'enable'});vm.startupEnabled=r.enabled;updateStartup();},
};
let jobListObserver;
function alignJobPreview(){
 const panel=$('#job-preview'),row=$('.job-row.selected:not([hidden])');
 if(!panel)return;
 const list=panel.previousElementSibling;
 const output=$('#result-video,.result-image',panel);
 let offset=0;
 if(row&&list?.contains(row)&&matchMedia('(min-width:1101px)').matches){
  const target=row.getBoundingClientRect(),top=list.getBoundingClientRect().top;
  const height=output?output.getBoundingClientRect().bottom-panel.getBoundingClientRect().top+panel.scrollTop:0;
  offset=Math.max(0,(output?target.bottom-height:target.top)-top);
 }
 panel.style.marginTop=offset+'px';
}
window.addEventListener('resize',alignJobPreview);
function watchJobList(){
 jobListObserver?.disconnect();
 const list=$('#job-preview')?.previousElementSibling;
 if(!list)return;
 jobListObserver=new ResizeObserver(alignJobPreview);
 jobListObserver.observe(list);
 jobListObserver.observe($('#job-preview'));
 const output=$('#job-preview #result-video,#job-preview .result-image');
 if(output)jobListObserver.observe(output);
 alignJobPreview();
}
function chooseJobRow(row){
 const j=vm.batch?.jobs.find(j=>j.id===row.dataset.jobId);if(!j)return;
 $$('.job-row').forEach(r=>{const selected=r===row;r.classList.toggle('selected',selected);r.setAttribute('aria-selected',String(selected));});
 selectJob(j);
}
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-action]');
 if(b){e.preventDefault();if(b.disabled)return;const action=actions[b.dataset.action];if(action)busy(b,()=>action(b));return;}
 const row=e.target.closest('[data-job-id]');
 if(row&&!e.target.closest('button,a,input,select,textarea,video,audio'))chooseJobRow(row);
});
document.addEventListener('keydown',e=>{if(e.target.matches('[data-job-id]')&&['Enter',' '].includes(e.key)){e.preventDefault();chooseJobRow(e.target);}});
document.addEventListener('change',async e=>{const x=e.target;if(x.id==='native-prompt-file'&&x.files[0])$('#native-prompt').value=await x.files[0].text();if(x.matches('[data-pick]')){const which=x.dataset.pick,set=pickSet(which),single=which==='mask'||taskForm().roles[which]?.max===1;if(x.checked&&single){set.clear();$$(`[data-pick="${which}"]`).forEach(y=>y.checked=y===x);}x.checked?set.add(x.value):set.delete(x.value);if(which==='canvas'||which==='source'&&taskForm().canvas_role){updateCanvasControls();updateVoiceControls();}updatePairCount();}if(x.matches('[data-asset-pick]')){x.checked?vm.assetSet.add(x.dataset.assetPick):vm.assetSet.delete(x.dataset.assetPick);$('#asset-selection').textContent=I18N.tpl`已選 ${vm.assetSet.size} 項`;}if(x.id==='task-kind')switchTask(x.value);if(x.id==='seed-mode')$('#task-seed').disabled=x.value!=='fixed';if(x.id==='asset-upload'){const files=[...x.files];x.value='';await busy(null,()=>uploadAssets(files));}});
document.addEventListener('input',e=>{if(e.target.id==='asset-search')filterAssets();});
window.addEventListener('hashchange',()=>route().catch(error));
async function init(){await I18N.init();const d=await fetch('/api/bootstrap').then(r=>r.json());vm.token=d.token;const catalog=await api('catalog');rawCatalog=catalog.tasks;localizeCatalog();await refresh();await route();api('autostart').then(s=>{vm.startupEnabled=s.enabled;updateStartup();}).catch(()=>{});setInterval(async()=>{if(document.hidden||vm.busy||vm.stopping)return;vm.busy=true;try{const checks=()=>vm.state.machines.map(m=>m.checked).join();const before=checks();await refresh();if(vm.page==='machines'&&before!==checks())renderMachines();if(vm.page==='queue'&&!vm.batch&&!document.activeElement?.closest('.queue-tools')&&!vm.dragGroup)renderQueue();if(vm.batch){const b=await api('batches.get',{id:vm.batch.id});if(vm.batch?.id!==b.id)return;const redraw=b.jobs.some((j,i)=>jobVersion(j)!==jobVersion(vm.batch.jobs[i]||{}))||b.status!==vm.batch.status;vm.batch=b;if(redraw)vm.refreshBatch=true;if(vm.refreshBatch&&!$('#dialog').open){vm.refreshBatch=false;renderBatch();return;}for(const j of b.jobs){const row=document.querySelector('[data-job-id="'+j.id+'"]');if(row&&row.dataset.jobVersion!==jobVersion(j)){row.dataset.jobVersion=jobVersion(j);row.querySelector('.job-controls').innerHTML=jobActions(j);}}if(vm.job){const j=b.jobs.find(j=>j.id===vm.job.id);if(j){const changed=j.status!==vm.job.status;vm.job=j;if(changed&&!$('#dialog').open)renderBatch();else{const prog=j.remote?.progress;if(prog?.total&&$('#job-progress')){$('#job-progress').value=prog.done;$('#job-progress').max=prog.total;$('#progress-label').textContent=I18N.tpl`已完成 ${prog.done} / ${prog.total} 段。單段生成細節見下方 Tela log。`;}if($('#native-log'))$('#native-log').textContent=j.remote?.progress?.native_tail||I18N.t('尚無分段 log。');await pollLog();}}}}}catch(e){$('#connection').classList.remove('online');$('#connection-text').textContent=I18N.t('連線中斷，重新確認中');}finally{vm.busy=false;}},3000);}
async function startUI(){
 if(typeof renderGallery!=='function'||typeof openStories!=='function'||typeof openAssetViewer!=='function'){
  throw Error(I18N.t('介面模組載入不完整。請按「重啟 Hub」重新載入後端程式；關閉瀏覽器不會重啟 Hub。'));
 }
 watchCopyBoxes();
 await init();
}
// Deferred modules must all finish before init uses their renderers/actions.
document.addEventListener('DOMContentLoaded',()=>startUI().catch(error),{once:true});

document.addEventListener('play',e=>{$$('video,audio').forEach(x=>{if(x!==e.target)x.pause();});},true);
document.addEventListener('input',e=>{if(['maint-version','maint-cuda'].includes(e.target.id)){const b=$('[data-action=maintain-enqueue]');if(b){b.disabled=true;b.textContent=I18N.t('請先重新檢查版本');}}});

document.addEventListener('change',e=>{if(e.target.matches('[data-model-id]')){
 const parent=$('[data-model-id=refvsr_upsampler]'),adapter=$('[data-model-id=refvsr_adapter]');
 if(parent?.checked&&adapter&&!adapter.closest('.model-row').querySelector('.model-installed')){
  if(e.target===adapter&&!adapter.checked)parent.checked=false;
  else adapter.checked=true;
 }
 const p=vm.maintenancePreview,ids=new Set($$('[data-model-id]:checked').map(x=>x.dataset.modelId)),items=p.models.items.filter(x=>ids.has(x.id));const bytes=[...new Map(items.filter(x=>['copy','download'].includes(x.status)).map(x=>[x.target,x])).values()].reduce((n,x)=>n+(x.bytes||0),0);
 $('#model-bytes').textContent=(bytes/1e9).toFixed(2);
 $('[data-action=maintain-enqueue]').disabled=modelPathChanged()||!items.length||items.some(x=>['missing','conflict'].includes(x.status))||bytes+536870912>p.models.free_bytes;}});

function updateCanvasControls(){if(!taskField('canvas')&&!taskForm().canvas_role)return;const a=canvasAsset(),video=a?.category==='ref_vids',audio=$('#native-audio'),voices=$('[data-role=voice]');if(audio){audio.closest('.field').hidden=!video;}if(voices)voices.hidden=!video;}
function updateVoiceControls(){const voice=$('[data-role=voice]'),audio=$('#native-audio');if(!voice||!audio)return;const canvas=taskField('canvas')||taskForm().canvas_role,available=!['forced','none'].includes(audio.value)&&(!canvas||canvasAsset()?.category==='ref_vids');voice.hidden=!available;}
document.addEventListener('change',e=>{if(e.target.id==='native-audio'){updateVoiceControls();updatePairCount();}});
document.addEventListener('change',e=>{if(e.target.id==='pack-voice')updatePairCount();});
$('#dialog').addEventListener('close',()=>{$$('#dialog video,#dialog audio').forEach(x=>x.pause());});
window.addEventListener('hashchange',()=>{$$('video,audio').forEach(x=>x.pause());});

$('#dialog').addEventListener('click',e=>{if(e.target!==e.currentTarget||e.currentTarget.dataset.preview!=='true')return;const r=e.currentTarget.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.currentTarget.close();});
document.addEventListener('change',e=>{if(e.target.id!=='native-audio')return;const d=taskCatalog[vm.kind],p=$('#native-prompt');if(p&&!vm.promptBatch&&[d.prompt_template,d.prompt_template_locked].includes(p.value))p.value=(e.target.value==='selected'?d.prompt_template_locked:null)||d.prompt_template||'';});

function updateMaskControls(){const mode=$('#mask-mode');if(!mode)return;const automatic=mode.value==='sam3';$('#sam3-fields').hidden=!automatic;$('[data-role=mask]').hidden=automatic;}
document.addEventListener('change',e=>{if(e.target.id==='mask-mode')updateMaskControls();
 if(['mask-mode','initial-latent','native-refmods','latent-chain','task-machine'].includes(e.target.id))showSelectedInputs();});
document.addEventListener('dragover',e=>{if(vm.page==='assets'&&[...e.dataTransfer.types].includes('Files')){e.preventDefault();e.dataTransfer.dropEffect='copy';$('#asset-drop')?.classList.add('dragging');}});
document.addEventListener('dragleave',e=>{if(!e.relatedTarget)$('#asset-drop')?.classList.remove('dragging');});
document.addEventListener('drop',e=>{if(vm.page!=='assets'||!e.dataTransfer.files.length)return;e.preventDefault();$('#asset-drop')?.classList.remove('dragging');busy(null,()=>uploadAssets([...e.dataTransfer.files]));});

function localizeCatalog(){
 taskCatalog=Object.fromEntries(Object.entries(rawCatalog).map(([kind,raw])=>{
  const d={...raw,label:I18N.t(raw.label),help:I18N.t(raw.help)};
  if(raw.form)d.form={...raw.form,roles:Object.fromEntries(Object.entries(raw.form.roles).map(([key,r])=>[key,{...r,label:I18N.t(r.label)}]))};
  return [kind,d];
 }));
 labels=Object.fromEntries(Object.entries(taskCatalog).map(([kind,d])=>[kind,d.label]));labels.enhance_prompt=I18N.t('提示詞強化');
}
function updateStartup(){if(vm.startupEnabled!==undefined)$('#startup-status').textContent=I18N.t(vm.startupEnabled?'已開啟：登入後續跑':'尚未開啟登入續跑');}
function switchLanguage(language){
 if(language===I18N.language||$('#dialog').open)return;
 const controls=$$('input[id],select[id],textarea[id]', $('#main')).filter(x=>x.type!=='file').map(x=>({id:x.id,value:x.value,checked:x.checked,selected:x.multiple?[...x.selectedOptions].map(o=>o.value):null}));
 const sets=Object.fromEntries(['imageSet','secondarySet','sourceSet','voiceSet','firstSet','lastSet','canvasSet','maskSet','assetSet'].map(key=>[key,[...vm[key]]]));
 const scrolls=$$('[data-role] .selection,pre.log').map(x=>({id:x.id,role:x.closest('[data-role]')?.dataset.role,top:x.scrollTop,left:x.scrollLeft}));
 const details=$$('main details').map(x=>x.open),focus=document.activeElement,selection=focus?.selectionStart;
 const x=window.scrollX,y=window.scrollY;
 I18N.set(language);localizeCatalog();go(vm.page);if(vm.batch)renderBatch();else render();
 for(const field of controls){const el=document.getElementById(field.id);if(!el)continue;el.value=field.value;if(el.type==='checkbox')el.checked=field.checked;if(field.selected)for(const option of el.options)option.selected=field.selected.includes(option.value);}
 for(const [key,values]of Object.entries(sets))vm[key]=new Set(values);
 $$('[data-pick]').forEach(el=>el.checked=pickSet(el.dataset.pick).has(el.value));
 $$('[data-asset-pick]').forEach(el=>el.checked=vm.assetSet.has(el.dataset.assetPick));
 if(vm.page==='compose'){if($('#seed-mode'))$('#task-seed').disabled=$('#seed-mode').value!=='fixed';updateMaskControls();updateVoiceControls();updatePairCount();}
 if(vm.page==='assets')$('#asset-search')?.dispatchEvent(new Event('input',{bubbles:true}));
 $$('main details').forEach((el,i)=>el.open=details[i]||false);
 updateStartup();$('#connection-text').textContent=I18N.t($('#connection').classList.contains('online')?'調度器執行中':'連線中斷，重新確認中');
 $('#freshness').textContent=I18N.t('更新')+' '+new Date().toLocaleTimeString(I18N.locale(),{hour12:false});
 for(const item of scrolls){const el=item.id?document.getElementById(item.id):$(`[data-role="${item.role}"] .selection`);if(el){el.scrollTop=item.top;el.scrollLeft=item.left;}}
 const target=focus?.id&&document.getElementById(focus.id);if(target){target.focus({preventScroll:true});if(selection!=null&&['textarea','text','search'].includes(target.type))target.setSelectionRange(selection,selection);}
 window.scrollTo(x,y);
}
document.addEventListener('click',e=>{const button=e.target.closest('[data-language]');if(button)switchLanguage(button.dataset.language);});

document.addEventListener('input',e=>{if(e.target.id==='batch-vram'&&vm.batch)vm.resourceDraft={id:vm.batch.id,value:e.target.value};});
