'use strict';

function packVoiceTask(){
 return ['reference_video','talking_video','multi_reference','native_long_video'].includes(vm.kind);
}
function pickHead(a,which){
 return which==='image'&&['facefix','facefix_pro','talking_video'].includes(vm.kind)
  ? a.info?.pack?.members.findIndex(m=>m.role==='headshot')??-1 : -1;
}
function pickThumb(a,which){
 const index=pickHead(a,which);
 return index<0?thumb(a):`<img loading="lazy" src="/media/member/${a.id}/${index}" alt="${esc(a.name)}">`;
}
function packSummary(a,which){
 const pack=a.info?.pack;
 if(!pack)return '';
 const main=pickHead(a,which)>=0?tr('大頭照','Headshot'):pack.members.some(m=>m.role==='turnaround')?tr('七視圖','Turnaround'):tr('主圖','Main image');
 const voice=packVoiceTask()&&pack.members.some(m=>m.role==='voice');
 return `<small>${cats[a.category]} · ${main}${voice?tr(' · 附聲音',' · Voice available'):''}</small>`;
}
function packButtons(a){
 return `<small>${a.info.pack.members.length} ${tr('份材料','files')}</small><div class="actions">
 <button data-action="asset-preview" data-id="${a.id}">${tr('查看整包','View pack')}</button>
 <button data-action="pack-copy" data-id="${a.id}">${tr('複製整包','Duplicate pack')}</button>
 <button data-action="asset-rename" data-id="${a.id}">${tr('修改名稱','Rename')}</button>
 <button data-action="asset-edit" data-id="${a.id}">${tr('編輯描述','Edit description')}</button></div>`;
}
function packMembers(a){
 return `<div class="pack-members">${a.info.pack.members.map((m,i)=>{
  const url='/media/member/'+a.id+'/'+i,name=esc(m.name);
  if(m.role==='voice')return `<div>${name}<audio controls preload="none" src="${url}"></audio></div>`;
  if(m.role==='document')return `<a href="${url}" download="${name}">${name} ↓</a>`;
  return `<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="">${name}</a>`;
 }).join('')}</div>`;
}
function uploadPack(files,category){
 if(!files.length)return;
 const label=files.find(f=>f.type.startsWith('image/'))||files[0];
 const name=label.name.replace(/\.[^.]+$/,'');
 showDialog(cats[category],`<label>${tr('素材包名稱','Pack name')}<input id="pack-name" maxlength="180" value="${esc(name)}"></label>
 <ul>${files.map(f=>`<li>${esc(f.name)}</li>`).join('')}</ul>
 <button class="primary" id="pack-save">${tr('建立素材包','Create pack')}</button>`);
 const save=$('#pack-save');
 save.onclick=()=>busy(save,async()=>{
  const name=$('#pack-name').value.trim();
  if(!name)throw Error(tr('請填入素材包名稱','Enter a pack name'));
  const body=new Blob([JSON.stringify(files.map(({name,size})=>({name,size})))+'\n',...files]);
  vm.uploading=true;
  try{
   const r=await fetch('/api/pack?'+new URLSearchParams({category,name}),{method:'POST',headers:{'X-Hub-Token':vm.token},body});
   const d=await r.json();
   if(!r.ok)throw Error(d.error);
   if(save.isConnected)$('#dialog').close();
   await loadAssets();await refresh();
   if(vm.page==='assets'){renderAssets();$('#drop-status').textContent=d.result.name;}
  }finally{vm.uploading=false;}
 });
}

function pictureToken(index){
 if(vm.kind!=='ideogram_edit')return '<Picture '+index+'>';
 const ordinal=['first','second','third','fourth','fifth','sixth','seventh','eighth','ninth','tenth','eleventh','twelfth','thirteenth','fourteenth','fifteenth','sixteenth'];
 return 'the '+ordinal[index-1]+' image';
}
function imageEditTools(kind){
 if(!['image_edit','ideogram_edit'].includes(kind))return '';
 const d=taskCatalog[kind];
 return `<div class="field template-picker"><label for="image-edit-template">${tr('多圖編輯模板','Multi-image edit template')}</label><select id="image-edit-template">${d.prompt_templates.map(t=>opt(t.id,I18N.language==='en'?t.label_en:t.label)).join('')}</select><button data-action="image-edit-template">${tr('套用模板','Apply template')}</button></div><div class="template-help"><p class="help">${kind==='ideogram_edit'?tr('依序插入英文圖片名稱，描述每張圖的用途。','Insert references in order and describe each role.'):tr('主要圖 = <Picture 1>；次要圖依勾選順序編號。點標籤可插入游標位置，請明確指定各圖片的用途及要保留的部分。','Primary = <Picture 1>; secondary images follow selection order. Insert tags at the cursor and specify what each reference supplies and what to preserve.').replaceAll('<','&lt;')}</p><div id="picture-tokens" class="actions"></div><a target="_blank" rel="noreferrer" href="${esc(d.prompt_guide)}">${kind==='ideogram_edit'?'Ideogram 4.6 dev ↗':tr('H3 官方提示詞指南','Official H3 prompting guide')}</a></div>`;
}
Object.assign(actions,{
 'pack-copy':async b=>{
  const a=assetById(b.dataset.id);
  const name=window.prompt(tr('副本名稱','Copy name'),a.name+tr(' 副本',' copy'));
  if(!name?.trim())return;
  await api('assets.copy',{id:a.id,revision:a.revision,name:name.trim()});
  await loadAssets();await refresh();renderAssets();
 },
 'insert-picture':b=>{const p=$('#native-prompt');p.focus();p.setRangeText(pictureToken(Number(b.dataset.index)),p.selectionStart,p.selectionEnd,'end');},
 'image-edit-template':()=>{const t=taskCatalog[vm.kind].prompt_templates.find(t=>t.id===$('#image-edit-template').value);$('#native-prompt').value=t.prompt;},
 'asset-preview':b=>openAssetViewer(b.dataset.id,b),
 'inspect-media':b=>openResultViewer(b.dataset.id),
 'viewer-prev':()=>moveViewer(-1),
 'viewer-next':()=>moveViewer(1),
 'viewer-delete':()=>deleteViewerItem(),
});

// Audible hover playback can require a first click under browser autoplay policy.
let hoveredPreview=null;
async function playHover(video){
 if($('#dialog').open||!video.isConnected)return;
 hoveredPreview=video;
 $$('video.rollover').filter(v=>v!==video).forEach(v=>v.pause());
 video.muted=false;
 try{await video.play();if(hoveredPreview!==video||$('#dialog').open)video.pause();video.removeAttribute('title');}
 catch{video.title=tr('點擊縮圖啟用有聲播放','Click the thumbnail to enable playback with sound');}
}
// Keep large libraries cheap to open and switch. Only a hovered thumbnail needs a player.
document.addEventListener('pointerover',e=>{
 if(e.pointerType!=='mouse')return;
 const target=e.target;
 if(target.matches('video.rollover')){
  if(hoveredPreview!==target)playHover(target);
  return;
 }
 if(!target.matches('img[data-preview-video]')||$('#dialog').open)return;
 const video=document.createElement('video');
 video.className=target.className;
 video.setAttribute('aria-label',target.alt);
 video.playsInline=video.loop=true;
 video.poster=target.src;
 video.src=target.dataset.previewVideo;
 video.addEventListener('pointerleave',()=>{
  video.pause();
  if(hoveredPreview===video)hoveredPreview=null;
  video.replaceWith(target);
  video.removeAttribute('src');
  video.load();
 },{once:true});
 target.replaceWith(video);
 playHover(video);
});
document.addEventListener('pointerout',e=>{if(e.target.matches('video.rollover')){e.target.pause();if(hoveredPreview===e.target)hoveredPreview=null;}});
document.addEventListener('visibilitychange',()=>{if(document.hidden)$$('video.rollover').forEach(v=>v.pause());});
document.addEventListener('click',e=>{
 const box=e.target.closest('[data-view-id]');
 if(box&&!e.target.closest('input,button,a,audio'))busy(null,()=>openResultViewer(box.dataset.viewId));
});
document.addEventListener('input',e=>{if(e.target.id==='image-count')updatePairCount();});

let viewer=null,viewerLoad=0;
function viewerControls(){
 const i=viewer.ids.indexOf(viewer.id);
 return `<div class="toolbar viewer-controls"><button data-action="viewer-prev" ${i<=0?'disabled':''}>← ${tr('上一筆','Previous')}</button><span>${i+1} / ${viewer.ids.length}</span><button data-action="viewer-next" ${i>=viewer.ids.length-1?'disabled':''}>${tr('下一筆','Next')} →</button><button data-action="viewer-delete" class="danger">${tr('刪除','Delete')} · Del</button></div><p class="help">${tr('← → 切換 · ↑ ↓ 捲動 · 空白鍵 播放／暫停 · Del 刪除','← → Navigate · ↑ ↓ Scroll · Space Play/Pause · Del Delete')}</p>`;
}
function showViewer(name,html){
 $$('video.rollover').forEach(v=>v.pause());hoveredPreview=null;
 showDialog(name,viewerControls()+html,true);
 $('#dialog').scrollTop=0;$('#dialog-body').scrollTop=0;
 const video=$('#dialog-body video.viewer-media');
 if(video)video.play().catch(()=>{});
}
async function openAssetViewer(id,button){
 const container=button?.closest('[data-role]');
 const ids=vm.page==='assets'?$$('.asset-tile:not([hidden])').map(x=>x.dataset.key):container?$$('[data-pick]',container).map(x=>x.value):[id];
 viewer={scope:'asset',ids:ids.includes(id)?ids:[id],id};
 await renderViewer();
}
function resultTaskButtons(id,status){
 const regenerate=`<button data-action="regenerate" data-id="${esc(id)}" ${status==='succeeded'?'':'disabled'}>${tr('重新生成','Regenerate')}</button>`;
 return `<div class="result-tasks">${regenerate}${btn('gallery-compose',tr('下一步任務','Next task'),id)}${btn('gallery-settings',tr('重開原任務','Reopen task'),id)}</div>`;
}
async function openResultViewer(id){
 const ids=(vm.galleryView||vm.gallery||[]).map(x=>x.id);
 viewer={scope:'result',ids:ids.includes(id)?ids:[id],id};
 await renderViewer();
}
function linkedMedia(title,items,results){
 if(!items.length)return '';
 return `<section class="related"><h3>${title} (${items.length})</h3><div>${items.map(x=>{
  const url=results?mediaURL(x):x.member_path||'/media/asset/'+x.id;
  const video=results?x.ext==='mp4':isVideo(x);
  const audio=results?x.ext==='wav':x.category==='ref_voice'||/\.(wav|mp3|ogg|flac|m4a)$/i.test(x.blob||x.name);
  const caption=esc(x.name)+(results?' · #'+(x.position+1):'');
  const player=video?`<video controls playsinline preload="metadata" src="${url}#t=0.05"></video>`:audio?`<audio controls preload="none" src="${url}"></audio>`:['ref_mods','ref_latents'].includes(x.category)?'':`<a href="${url}" target="_blank" rel="noopener"><img loading="lazy" src="${url}" alt="${caption}"></a>`;
  return `<figure>${player}<figcaption><a href="${results?'#batch/'+x.batch:url}" ${results?'data-focus="'+x.id+'"':'target="_blank" rel="noopener"'}>${caption}</a></figcaption></figure>`;
 }).join('')}</div></section>`;
}
async function renderViewer(){
 const pending=++viewerLoad,{scope,id}=viewer;
 // Stop playback immediately while the next item's metadata loads.
 $$('#dialog video,#dialog audio').forEach(v=>v.pause());
 if(scope==='asset'){
  const [a,links]=await Promise.all([assetById(id)||api('assets.get',{id}),api('assets.usage',{id})]);
  if(pending!==viewerLoad||!viewer)return;
  const url='/media/asset/'+id;
  if(a.info?.pack){
   showViewer(a.name,packMembers(a)+`<div class="toolbar"><a class="button" download="${esc(a.name)}.zip" href="/media/pack/${id}">${tr('下載整包','Download ZIP')}</a>
    ${btn('asset-edit',tr('編輯描述','Edit description'),id)}</div><p class="proposal-text">${esc(a.description)}</p>`
    +linkedMedia(tr('相關生成結果','Related results'),links,true));
   return;
  }
  const media=a.category==='ref_voice'?`<audio controls src="${url}"></audio>`:['ref_mods','ref_latents'].includes(a.category)?`<a download href="${url}">${a.category==='ref_mods'?'RefMod':'Latent'}</a>`:isVideo(a)?`<video class="viewer-media" controls playsinline src="${url}"></video>`:`<img class="viewer-media" src="${url}" alt="${esc(a.name)}">`;
  showViewer(a.name,media+`<div class="toolbar"><a class="button" download href="${url}">${tr('下載','Download')}</a>${['ref_pics','ref_char'].includes(a.category)?btn('asset-edit',tr('編輯描述','Edit description'),id):''}</div><p class="proposal-text">${esc(a.description)}</p><p class="proposal-text">${esc(a.scene)}</p>`+linkedMedia(tr('相關生成結果','Related results'),links,true));
 }else{
  const job=await api('jobs.get',{id});
  if(pending!==viewerLoad||!viewer)return;
  const c=job.config,x=(vm.gallery||[]).find(x=>x.id===id)||{id,ext:c.output_ext||'mp4',name:id,status:job.status},url=mediaURL(x);
  const media=x.ext==='png'?`<img class="viewer-media" src="${url}" alt="${esc(x.name)}">`:x.ext==='mp4'?`<video class="viewer-media" controls playsinline src="${url}"></video>`:`<audio controls src="${url}"></audio>`;
  const inputs=[...new Map([...(c.images||[]),c.source,...Object.values(c.asset_map||{})].filter(a=>a?.id).map(a=>[a.id,a])).values()];
  showViewer(x.name,media+`<div class="toolbar"><a class="button" download href="${url}">${tr('下載','Download')}</a>${btn('result-import',tr('加入素材庫','Add to library'),id)}${resultTaskButtons(id,job.status)}</div><details open><summary>Prompt</summary><p class="proposal-text">${esc(c.prompt)}</p></details><details><summary>${tr('參數','Settings')}</summary><pre class="proposal-text">${esc(JSON.stringify({seed:c.seed,size:c.final_size,frames:c.frames,options:c.options,inputs:(c.images||[]).map(a=>a.name),source:c.source?.name},null,2))}</pre></details>`+linkedMedia(tr('來源素材','Source assets'),inputs,false));
 }
}
async function moveViewer(delta){
 if(!viewer||viewer.deleting)return;
 const i=viewer.ids.indexOf(viewer.id)+delta;
 if(i<0||i>=viewer.ids.length)return;
 viewer.id=viewer.ids[i];await renderViewer();
}
async function deleteViewerItem(){
 if(!viewer||viewer.deleting)return;
 const current=viewer,{id,scope}=current;
 if(!confirm(scope==='asset'?tr('刪除此素材？保留原檔及既有工作。','Remove this asset? Originals and existing jobs are kept.'):tr('將此成品移至資源回收桶？','Move this result to the Recycle Bin?')))return;
 current.deleting=true;
 try{
  $$('#dialog video,#dialog audio').forEach(v=>{v.pause();v.removeAttribute('src');v.load();});
  if(scope==='asset'){
   const a=await api('assets.get',{id});await api('assets.delete',{id,revision:a.revision});
   for(const key of ['assetSet','imageSet','secondarySet','sourceSet','voiceSet','firstSet','lastSet','canvasSet','maskSet'])vm[key].delete(id);
   vm.assets=vm.assets.filter(a=>a.id!==id);
   if(vm.page==='compose'){
    vm.carried=vm.carried?.filter(item=>item.id!==id);
    for(const files of taskFiles.values())files.delete(id);
    for(const input of $$('[data-pick]'))if(input.value===id)input.closest('.pick').remove();
    updateCanvasControls();updateVoiceControls();updatePairCount();
   }
   if(vm.page==='assets'){const q=$('#asset-search').value;renderAssets();$('#asset-search').value=q;filterAssets();}
  }else{
   const result=await api('gallery.recycle',{ids:[id]});
   if(result.errors.length)throw Error(result.errors.map(x=>x.error).join('\n'));
   selectedMedia.delete(id);vm.gallery=vm.gallery.filter(x=>x.id!==id);renderGallery();
  }
  const i=current.ids.indexOf(id);current.ids.splice(i,1);
  if(!current.ids.length){$('#dialog').close();return;}
  current.id=current.ids[Math.min(i,current.ids.length-1)];await renderViewer();
 }finally{current.deleting=false;}
}
document.addEventListener('keydown',e=>{
 if(!viewer||!$('#dialog').open||$('#dialog').dataset.viewer!=='true'||e.target.closest('textarea,input,select,[contenteditable=true]'))return;
 if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown',' ','Delete'].includes(e.key))e.preventDefault();else return;
 if(e.key==='ArrowLeft'||e.key==='ArrowRight')busy(null,()=>moveViewer(e.key==='ArrowLeft'?-1:1));
 else if(e.key==='ArrowUp'||e.key==='ArrowDown')$('#dialog').scrollBy({top:e.key==='ArrowUp'?-160:160,behavior:'smooth'});
 else if(e.key===' '){const v=e.target.closest('video,audio')||$$('#dialog video,#dialog audio').find(x=>!x.paused)||$('#dialog video');if(v)v.paused?v.play().catch(err=>{if(err.name!=='AbortError')error(err);}):v.pause();}
 else if(!e.repeat)busy(null,deleteViewerItem);
});
// Other dialogs must never inherit the viewer's keyboard shortcuts.
const baseShowDialog=showDialog;
showDialog=function(name,html,preview=false){
 $$('#dialog video,#dialog audio').forEach(v=>v.pause());
 const isViewer=preview&&html.includes('viewer-controls');
 $('#dialog').dataset.viewer=String(isViewer);
 if(!isViewer){viewer=null;viewerLoad++;}
 baseShowDialog(name,html,preview);
};
$('#dialog').addEventListener('close',()=>{viewer=null;viewerLoad++;});

function poseDialog(id,scope){
 const b=vm.batch,selected=scope==='selection'?selection().revisions:null;
 const jobs=b.jobs.filter(j=>j.status==='draft'&&!j.dispatched&&!j.skipped&&(scope!=='failed'||poseFailed(j))&&(!id||id===j.id)&&(!selected||Object.hasOwn(selected,j.id)));
 if(!jobs.length)throw Error(tr('沒有可校正的草稿','No editable drafts'));
 if(jobs.some(j=>awaitingAutoApply(j)||enhancing(j)))throw Error(tr('請等待進行中的校正或強化完成','Wait for pending alignment or enhancement'));
 vm.poseRequest={id:b.id,revisions:Object.fromEntries(jobs.map(j=>[j.id,j.revision]))};
 const routes=taskCatalog.motion.story_routes;
 showDialog(tr('起始姿勢一致','Align starting pose')+' · '+jobs.length,`<div class="field">
 <label for="pose-method">${tr('姿勢轉移方式','Pose transfer')}</label>
 <select id="pose-method">
 ${opt('ideogram',tr('Ideogram · 骨架引導（建議）','Ideogram · skeleton (recommended)'))}
 ${opt('outline',tr('Ideogram · 輪廓引導','Ideogram · outline'))}
 ${opt('controlnet',tr('ControlNet · 骨架短片取首幀（實驗）','ControlNet · first frame (experimental)'))}
 ${opt('h3',tr('H3 Image · 雙圖參考','H3 Image · raw references'))}</select>
 <small>${tr('從原照片重做。優先使用驅動影片第 10 幀。骨架模式需要 ViTPose，適合畫面中央的單人。','Starts from the original photo and prefers frame 10. Skeleton modes need ViTPose and a single centered performer.')}</small></div>
 <div class="field"><label for="pose-hint">${tr('動作補充（選填，整批共用）','Pose instruction (optional, shared)')}</label><input id="pose-hint" maxlength="1000" placeholder="Both arms are folded across the chest."></div>
 <label class="check"><input type="checkbox" id="pose-enhance" ${hasVlm()?'':'disabled'}>${tr('校正後強化提示詞並自動套用','Enhance and apply prompts after alignment')}</label>
 <div id="pose-options" hidden><div class="form-grid">
 <div class="field"><label for="pose-route">${tr('強化方式','Enhancement style')}</label><select id="pose-route">${routes.map(r=>opt(r.id,storyName('motion',r.id))).join('')}</select></div>
 <div class="field"><label for="pose-machine">${tr('VLM 執行機器','VLM worker')}</label><select id="pose-machine">${machineOptions(b.machine,true)}</select></div></div>
 <div class="field"><label for="pose-brief">${tr('故事方向與對白','Story and dialogue')}</label><textarea id="pose-brief" maxlength="12000"></textarea></div></div>
 <label class="check"><input type="checkbox" id="pose-enqueue">${tr('套用後自動排入任務','Queue automatically after applying')}</label>
 <p class="help">${tr('只有這次選取的項目會執行。任一項失敗、跳過或被修改，會停止自動排程。自動送出前不會人工檢查構圖與人物相似度。','Only these jobs are included. Failure, skip or draft edits stop automatic queuing. Visual quality is not reviewed automatically.')}</p>
 <button class="primary" data-action="pose-submit">${tr('開始校正','Start alignment')} (${jobs.length})</button>`);
 if(jobs.every(j=>j.pose_alignment?.skeleton_failed))$('#pose-method').value='outline';
 $('#pose-enhance').onchange=e=>$('#pose-options').hidden=!e.target.checked;
}
Object.assign(actions,{
 'align-pose':b=>poseDialog(b.dataset.id),
 'pose-all':()=>poseDialog(null,'all'),
 'pose-selection':()=>poseDialog(null,'selection'),
 'pose-submit':async()=>{
  const session=vm.poseRequest;
  const request={...session,method:$('#pose-method').value,hint:$('#pose-hint').value,enhance:$('#pose-enhance').checked,auto_enqueue:$('#pose-enqueue').checked};
  if(request.enhance)Object.assign(request,{machine:$('#pose-machine').value,route:$('#pose-route').value,brief:$('#pose-brief').value});
  await api('batches.align_pose',request);
  if(vm.poseRequest===session&&$('#pose-method'))$('#dialog').close();
  await refreshDraft(request.id);await refresh();
 }
});

function poseFailed(j){
 return j.status==='draft'&&!j.dispatched&&!j.skipped&&j.pose_alignment?.status==='failed';
}
function poseStatus(j){
 const p=j.pose_alignment;
 if(!p)return '';
 if(p.skeleton_failed)return tr('骨架辨識不足，建議改用輪廓引導','Insufficient skeleton. Try outline guidance.');
 if(p.status==='failed')return tr('校正失敗，保留原設定','Alignment failed. Previous selection retained.');
 if(p.status==='cancelled')return tr('校正已取消','Alignment cancelled');
 if(p.applied===-1)return tr('校正未套用','Alignment not applied');
 if(!p.applied)return tr('校正工作：','Alignment: ')+states[p.status];
 if(p.phase==='enhancing')return tr('校正已套用，強化中','Aligned, enhancing');
 return j.config.pose_alignment?tr('校正圖已套用','Aligned image applied'):tr('已退回原圖','Original restored');
}
function canComparePose(j){
 return j.config.kind==='motion'&&!!(j.config.original_images?.length||j.pose_alignment?.guide_id);
}
function posePanel(j,mode='compact'){
 if(!canComparePose(j))return '';
 const c=j.config,p=j.pose_alignment,active=!!c.pose_alignment;
 const original=c.original_images?.[0]||c.images[0],aligned=active?c.images[0]:c.aligned_images?.[0];
 const source=c.pose_alignment||c.last_pose_alignment||p;
 const guide=source?.guide_id||p?.guide_id;
 const column=(id,label,chosen)=>`<figure class="${chosen?'pose-active':''}"><figcaption>${label}${chosen?' · '+tr('使用中','Active'):''}</figcaption>
 ${id?`<button data-action="${mode==='compact'?'pose-open':'pose-zoom'}" data-id="${j.id}" title="${tr('放大比較','Enlarge')}"><img src="/media/asset/${esc(id)}" alt="${label}"></button>`:`<div class="pose-empty">${tr('尚無校正圖','No aligned image')}</div>`}</figure>`;
 const canSwitch=aligned&&j.status==='draft'&&!j.dispatched&&!j.skipped;
 return `<section class="pose-review pose-${mode}">
 <div class="pose-columns">${column(original.id,tr('原圖','Original'),!active)}
 ${guide?column(guide,(p?.method==='outline'&&!source.guide_id?tr('輪廓','Outline'):tr('驅動影格','Guide frame'))+' '+source.frame,false):''}
 ${column(aligned?.id,tr('校正圖','Aligned'),active)}</div>
 <div class="actions">${mode==='compact'?btn('pose-open',tr('放大比較','Compare'),j.id):''}
 ${canSwitch?`<button data-action="pose-switch" data-id="${j.id}" data-revision="${j.revision}" data-choice="${active?'original':'aligned'}">${active?tr('退回原圖','Restore original'):tr('重新套用校正圖','Use aligned image')}</button>`:''}
 ${poseFailed(j)&&mode!=='editor'?btn('align-pose',tr('重試校正','Retry alignment'),j.id):''}</div>
 ${p?.status==='failed'?`<small class="error-text">${esc(poseStatus(j))}</small>`:''}
 ${canSwitch?`<small>${tr('切換立即生效，保留提示詞、Seed 和影片設定。','Switching takes effect immediately and keeps prompts, seed and video settings.')}${['aligning','enhancing'].includes(p?.phase)?tr(' 切換將停止本批自動排程。',' Switching stops automatic queuing for this run.'):''}</small>`:''}</section>`;
}
function openPoseComparison(id){
 const list=vm.batch.jobs.filter(canComparePose),i=list.findIndex(j=>j.id===id);
 if(i<0)return;
 const j=list[i];
 const nav=(k,label)=>`<button data-action="pose-open" data-id="${list[k]?.id||''}" ${list[k]?'':'disabled'}>${label}</button>`;
 showDialog(tr('起始姿勢比較','Starting pose comparison')+' · #'+(j.position+1),
  `<div class="actions pose-navigation">${nav(i-1,tr('← 上一筆','← Previous'))} ${i+1} / ${list.length} ${nav(i+1,tr('下一筆 →','Next →'))} <small>${esc((j.config.original_images||j.config.images)[0]?.name)}</small></div>`+posePanel(j,'large'));
 $('#dialog').scrollTop=0;
}
Object.assign(actions,{
 'pose-open':b=>openPoseComparison(b.dataset.id),
 'pose-zoom':b=>b.closest('figure').classList.toggle('pose-zoom'),
 'pose-switch':async b=>{
  const id=b.dataset.id,batch=vm.batch.id,section=b.closest('.pose-review');
  const updated=await api('jobs.pose_image',{id,revision:Number(b.dataset.revision),choice:b.dataset.choice});
  if(vm.batch?.id!==batch)return;
  if(section.isConnected&&section.classList.contains('pose-editor')&&vm.editJob?.id===id)vm.editJob=updated;
  await refreshDraft(batch);
  if(!section.isConnected||vm.batch?.id!==batch)return;
  const j=vm.batch.jobs.find(x=>x.id===id);
  if(section.classList.contains('pose-editor')&&j)section.outerHTML=posePanel(j,'editor');
  else if(section.classList.contains('pose-large'))openPoseComparison(id);
 },
 'pose-failed':()=>poseDialog(null,'failed')
});
document.addEventListener('keydown',e=>{
 if(!$('#dialog[open] .pose-large')||!['ArrowLeft','ArrowRight'].includes(e.key))return;
 e.preventDefault();
 $$('.pose-navigation button')[e.key==='ArrowLeft'?0:1]?.click();
});
