'use strict';
const tr=(zh,en)=>I18N.language==='en'?en:zh;
const btn=(action,text,id='',cl='')=>`<button class="${cl}" ${['bulk-enhance','resolve-failed','retry-issue'].includes(action)&&!canExpand(vm.batch?.kind)?'disabled':''} data-action="${action}" data-id="${esc(id)}">${esc(text)}</button>`;
const opt=(key,label,chosen=false)=>`<option value="${esc(key)}" ${chosen?'selected':''}>${esc(label)}</option>`;
const defaultH3='Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors';
const profileFields=[
 ['image','H3 Image'],['image','H3 Image · LoRA','lora','image_lora'],
 ['fl2va','FL2VA'],['fl2va','FL2VA · LoRA','lora','fl2va_lora'],
 ['pi','π-H3'],['pi','π-H3 · DWD Adapter','dwd_adapter','dwd_adapter'],
 ['anyflow','AnyFlow'],['anyflow','AnyFlow · LoRA','lora','anyflow_lora'],
 ['viggle_swap','Viggle Swap'],['viggle_edit','Viggle Edit'],
 ['ideogram','Ideogram 4.6'],['ideogram','Ideogram · LoRA','lora','ideogram_lora'],['ideogram','Ideogram · Qwen3-VL','text_encoder','ideogram_text'],['ideogram','Ideogram · VAE','vae','ideogram_vae']
];
const inheritedProfiles=['fl2va','pi','anyflow'];
const fileLabel=path=>path.split(/[\\/]/).pop();
function h3Field(x){
 const current=x.model_policy?.checkpoint||(!x.id?defaultH3:'');
 return `<section class="h3-choice">
 <label for="m-installed">${tr('指定 H3 影片主模型','H3 video checkpoint')}</label>
 <select id="m-installed">${opt('',tr('沿用 Tela preset','Use Tela preset'),!current)}${current?opt(current,current,true):''}</select>
 <small id="m-scan"></small><small>${tr('影片 VAE 固定使用 Tela INT8。H3 Image、Viggle 與 Ideogram 各自設定。','Video VAE uses Tela INT8. H3 Image, Viggle and Ideogram have separate settings.')}</small></section>`;
}
function profileFieldsHtml(){
 return `<details id="m-profiles"><summary>${tr('專用模型設定','Task model settings')}</summary>
 <p class="help">${tr('專用模型優先。自動選擇會沿用 H3 影片主模型或該任務預設值。','Task selections take priority. Auto uses the H3 video choice or task defaults.')}</p>
 <div class="form-grid">${profileFields.map(([id,title,key='checkpoint',group=id])=>`<label class="field">${title}
 <select disabled data-profile="${id}" data-field="${key}" data-group="${group}"></select></label>`).join('')}</div></details>`;
}
function fillProfiles(x,groups){
 const policy=x.model_policy;
 for(const el of $$('[data-profile]')){
  const {profile,field,group}=el.dataset;
  const original=x.model_profiles?.[profile]?.[field];
  let value=original||'';
  if(field==='lora')value=original?.find(v=>v!=='none'&&(profile!=='anyflow'||/anyflow/i.test(v)))?.replace(/:[\d.e+-]+:(branch|fold)$/i,'')||'';
  if(field==='checkpoint'&&policy&&inheritedProfiles.includes(profile)&&!policy.profile_overrides?.includes(profile))value='';
  if(profile==='image'&&field==='checkpoint'&&/(sulphur|ref2va|fl2va)/i.test(fileLabel(value)))value='';
  const files=groups?.[group]||[];
  const match=files.includes(value)?value:files.find(p=>fileLabel(p)===value);
  const choices=files.map(p=>{
   const source=/[\\/]ComfyUI[\\/]/i.test(p)?'ComfyUI':'Tela';
   return opt(p,fileLabel(p)+' · '+source,p===match);
  }).join('');
  el.innerHTML=opt('',tr('自動選擇','Auto'),!value)+choices+(value&&!match?opt(value,fileLabel(value)+(groups?tr('（原設定，未偵測到）',' (previous, missing)'):''),true):'');
  el.disabled=!groups;
  el.dataset.original=el.value;
 }
}
function readProfiles(c){
 const profiles=structuredClone(c.model_profiles||{}),overrides=new Set(c.model_policy?.profile_overrides||[]);
 const checkpoint=$('#m-installed').value;
 for(const el of $$('[data-profile]')){
  if(el.disabled)continue;
  const {profile,field}=el.dataset,value=el.value;
  const settings=profiles[profile]||{};
  if(field==='lora'){
   if(value===el.dataset.original)continue;
   const old=settings.lora||[],spec=old.find(v=>v!=='none'&&(profile!=='anyflow'||/anyflow/i.test(v)));
   const other=old.filter(v=>v!=='none'&&v!==spec);
   if(value)other.push(value+(spec?.match(/:[\d.e+-]+:(branch|fold)$/i)?.[0]||(profile==='anyflow'?':1:branch':':1:fold')));
   if(other.length)settings.lora=other;
   else delete settings.lora;
  }else{
   if(field==='checkpoint'&&inheritedProfiles.includes(profile)){
    if(value)overrides.add(profile);else overrides.delete(profile);
   }
   if(profile==='image'&&/(sulphur|ref2va|fl2va)/i.test(fileLabel(settings.checkpoint||''))){
    for(const key of ['steps','cfg','shift','sampler'])delete settings[key];
   }
   if(value)settings[field]=value;
   else delete settings[field];
  }
  if(Object.keys(settings).length)profiles[profile]=settings;
  else delete profiles[profile];
 }
 for(const settings of Object.values(profiles)){
  delete settings.video_vae;delete settings.video_vae_decode;
 }
 c.model_profiles=profiles;
 c.fixed_video_vae=true;
 if(checkpoint)c.model_policy={checkpoint,video_vae:'minimax_h3_video_vae_int8_convrot.safetensors',profile_overrides:[...overrides]};
 else delete c.model_policy;
}
async function setupH3(x){
 const list=$('#m-installed'),status=$('#m-scan');
 fillProfiles(x,null);
 if(!x.id){status.textContent=tr('儲存機器後可掃描已安裝的模型。','Save the machine to scan its models.');return;}
 status.textContent=tr('掃描此機器的模型中…','Scanning installed models…');
 try{
  const groups=await api('machines.profile_models',{id:x.id});
  if(!list.isConnected)return;
  const value=list.value,names=groups.video;
  list.innerHTML=opt('',tr('沿用 Tela preset','Use Tela preset'),!value)+names.map(n=>opt(n,n,n===value)).join('');
  if(value&&!names.includes(value))list.add(new Option(value+tr('（原設定，未偵測到）',' (previous, missing)'),value,true,true));
  fillProfiles(x,groups);
  status.textContent=tr('偵測到 ','Found ')+names.length+tr(' 個影片模型',' video checkpoints');
 }catch(err){status.textContent=tr('掃描失敗，保留原設定。','Scan failed. Keeping existing settings. ')+err.message;}
}
const picked=(set,id,on)=>on?set.add(id):set.delete(id);
const selectedJobs=new Set(), selectedMedia=new Set();
const filter={tileSize:'medium',query:'',machine:'',draft:'',asset:''};
function filteredBatches(){
 return vm.state.batches.filter(b=>(!filter.machine||filter.machine===b.machine)&&
  [b.name,labels[b.kind],b.id].join(' ').toLowerCase().includes(filter.query.toLowerCase()));
}
function batchMeter(b){
 const total=Object.values(b.counts).reduce((a,n)=>a+n,0),n=b.counts.succeeded||0,fail=b.counts.failed||0;
 if(!['running','queued','failed'].includes(b.status))return `<small>${total} ${tr('項','items')}</small>`;
 const avg=vm.state.history?.[b.machine+'/'+b.kind]?.average;
 const eta=avg&&b.status!=='failed'?`<small>${tr('粗估剩餘','Est.')} ~${Math.ceil(avg*(total-n-fail-(b.counts.cancelled||0))/60)} min</small>`:'';
 return `<small>${n} / ${total} ${fail?' · '+tr('失敗 ','failed ')+fail:''}</small><progress value="${n}" max="${total||1}"></progress>${eta}`;
}
async function toggleIssue(id,undo){
 const issue=(undo?vm.state.dismissed_issues:vm.state.issues).find(x=>x.id===id);
 if(!issue)return;
 await api('issues.dismiss',{id,occurrence:issue.occurrence,undo});
 await refresh();renderQueue();
}
function queueTools(){
 const batches=new Set(filteredBatches().map(b=>b.id));
 const issues=(vm.state.issues||[]).filter(x=>batches.has(x.batch));
 const hidden=(vm.state.dismissed_issues||[]).filter(x=>batches.has(x.batch));
 return `<div class="toolbar queue-tools"><input id="queue-query" type="search" placeholder="${tr('搜尋任務或編號','Find batch or ID')}" value="${esc(filter.query)}"><select id="queue-machine">${opt('',tr('所有機器','All machines'))}${machineOptions(filter.machine)}</select>${btn('queue-filter',tr('搜尋','Search'))}${btn('queue-reset',tr('重設','Reset'))}</div>
 ${issues.length?`<details class="panel attention" ${vm.issueFold?'':'open'}><summary>${tr('需要處理','Needs attention')} · ${issues.length}</summary>${issues.map(x=>`<div class="issue"><div><a href="#batch/${x.batch}" data-focus="${x.id}">${esc(x.name)} · #${x.position+1}</a><small>${esc(x.machine)} · ${esc(x.error||states[x.status])}</small></div>${x.repair?btn('repair-compare',tr('只補比較影片','Repair comparison'),x.id):x.kind==='enhance_prompt'?btn('retry-issue',tr('重試此項','Retry item'),x.id):`<a class="button" data-focus="${x.id}" href="#batch/${x.batch}">${tr('查看','Inspect')}</a>`}${btn('dismiss-issue',tr('已排除','Dismiss'),x.id)}</div>`).join('')}</details>`:''}
 ${hidden.length?`<details class="panel excluded" ${vm.showExcluded?'open':''}><summary>${tr('已排除','Dismissed')} · ${hidden.length}</summary>${hidden.map(x=>`<div class="issue"><div><a href="#batch/${x.batch}">${esc(x.name)} · #${x.position+1}</a><small>${esc(x.error||'')}</small></div>${btn('restore-issue',tr('恢復提醒','Restore'),x.id)}</div>`).join('')}</details>`:''}`;
}
document.addEventListener('toggle',e=>{
 if(e.target.matches?.('.attention'))vm.issueFold=!e.target.open;
 if(e.target.matches?.('.excluded'))vm.showExcluded=e.target.open;
},true);
document.addEventListener('dragstart',e=>{vm.dragGroup=e.target.closest('[data-group]')?.dataset.group;});
document.addEventListener('dragend',()=>vm.dragGroup=null);
document.addEventListener('dragover',e=>{if(vm.dragGroup&&e.target.closest('[data-group]'))e.preventDefault();});
document.addEventListener('drop',async e=>{
 const b=e.target.closest('[data-group]'),id=vm.dragGroup;
 if(!b||!id)return;
 e.preventDefault();vm.dragGroup=null;
 const all=[...vm.state.batches],i=all.findIndex(x=>x.id===id),j=all.findIndex(x=>x.id===b.dataset.group);
 if(i<0||j<0||i===j||all[i].status!==all[j].status)return;
 all.splice(j,0,all.splice(i,1)[0]);
 try{await api('batches.reorder',{ids:all.map(x=>x.id)});await refresh();renderQueue();}catch(e){error(e);}
});
function failedEnhance(j){
 const e=j.enhancement;
 return canEnhance(j)&&!e?.stale&&!e?.result?.prompts&&(e?.status==='failed'||e?.result?.error);
}
function prepareSelection(b){
 if(vm.selectionId!==b.id){vm.selectionId=b.id;selectedJobs.clear();filter.draft='';}
 for(const id of selectedJobs)if(!b.jobs.some(j=>j.id===id&&j.status==='draft'))selectedJobs.delete(id);
 if(vm.focusJob){vm.job=b.jobs.find(j=>j.id===vm.focusJob);const id=vm.focusJob;vm.focusJob=null;requestAnimationFrame(()=>document.querySelector('[data-job-id="'+id+'"]')?.scrollIntoView({block:'center'}));}
}
function draftCheck(j){
 return j.status==='draft'&&'seed' in j.config?`<input type="checkbox" data-draft="${j.id}" aria-label="${tr('選取','Select')} ${j.position+1}" ${selectedJobs.has(j.id)?'checked':''}>`:'';
}
function resourcePanel(b){
 if(b.jobs[0]?.config.comfy)return `<p class="notice">ComfyUI · ${esc(b.jobs[0].config.comfy.name)} · ${b.jobs[0].config.comfy.low.join(' × ')} → ×${b.jobs[0].config.comfy.scale}</p>`;
 const html=batchResources(b);
 return html?`<details class="resources"><summary>${tr('生成資源設定','Resources')} · VRAM</summary>${html}</details>`:'';
}
function selectionBar(b){
 if(b.status!=='draft'||!b.jobs.some(j=>'seed' in j.config))return '';
 const failed=b.jobs.filter(failedEnhance).length,poseFailures=b.jobs.filter(poseFailed).length;
 const applied=b.jobs.filter(j=>j.enhancement?.applied&&!j.enhancement.stale).length;
 return `<div class="batch-tools">
 <strong>${tr('已套用','Applied')} ${applied} / ${b.jobs.length}</strong>
 ${failed?btn('failed-only',tr('強化失敗 ','Failed ')+failed,'','warn')+btn('resolve-failed',tr('只重試失敗項目','Retry failed only'),b.id):''}
 <select id="draft-filter">${[['',tr('全部','All')],['issue',tr('失敗','Failed')],['unapplied',tr('未套用','Not applied')],['selected',tr('選取項目','Selected')]].map(([k,v])=>opt(k,v,k===filter.draft)).join('')}</select>
 ${btn('check-all',tr('全選可見','Select visible'))}${btn('check-none',tr('清空選取','Deselect'))}
 <span id="pick-total">${selectedJobs.size}</span>
 ${btn('bulk-edit',tr('批次編輯','Bulk edit'))}${btn('bulk-copy',tr('複製','Duplicate'))}
 ${b.kind==='motion'?btn('pose-all',tr('整批起始姿勢一致','Align all poses'))+btn('pose-selection',tr('校正所選姿勢','Align selected poses')):''}
 ${poseFailures?btn('pose-failed',tr('重試校正失敗項目','Retry failed alignments')+' ('+poseFailures+')','','warn'):''}
 ${b.jobs.some(j=>j.pose_alignment?.phase==='stopped')?`<small>${tr('姿勢校正自動流程已停止，請檢查各項結果。','Pose automation stopped. Review individual results.')}</small>`:''}
 ${b.jobs.some(canEnhance)?btn('bulk-enhance',tr('強化所選','Enhance selection')):''}
 ${!b.jobs.some(j=>j.config.story_ref)?btn('bulk-send',tr('只排程所選','Queue selection')):''}</div>`;
}
function filterDraft(){
 if(!$('#draft-filter'))return;
 $('#draft-filter').value=filter.draft;
 $('#pick-total').textContent=tr('已選 ','Selected ')+selectedJobs.size;
 const rows=$$('.job-row');
 rows.forEach((r,i)=>{
  const j=vm.batch.jobs[i];
  r.hidden=filter.draft==='issue'?!(failedEnhance(j)||poseFailed(j)):filter.draft==='unapplied'?!!j.enhancement?.applied&&!j.enhancement.stale:filter.draft==='selected'&&!selectedJobs.has(j.id);
  const x=$('[data-draft]',r);if(x)x.checked=selectedJobs.has(j.id);
 });
 alignJobPreview();
}
function extraJobButtons(j){
 if(taskCatalog.motion?.pose_alignment_supported&&j.config.kind==='motion'&&j.status==='draft'&&!j.dispatched&&!j.skipped){
  const p=j.pose_alignment,pending=awaitingAutoApply(j)||enhancing(j);
  const status=poseStatus(j);
  return `<button data-action="align-pose" data-id="${j.id}" ${pending?'disabled':''}>${pending?tr('起始姿勢校正中…','Aligning starting pose…'):tr('起始姿勢一致','Align starting pose')}</button>`+(canComparePose(j)?btn('pose-open',tr('前後比較','Compare poses'),j.id):'')+(p?`<small>${esc(status)} · ${esc(p.method||"H3")} · frame ${p.frame}</small><a href="#batch/${p.batch}">${tr('查看校正工作','View alignment')}</a>`:'');
 }

 if(j.status==='succeeded'&&'seed' in j.config&&!['upscale','refmod_build','latent_decode'].includes(j.config.kind))return btn('regenerate',tr('重新生成','Regenerate'),j.id);
 if(j.status==='failed'&&[...vm.state.issues||[],...vm.state.dismissed_issues||[]].find(x=>x.id===j.id)?.repair)return btn('repair-compare',tr('只補比較影片','Repair comparison'),j.id);
 return '';
}
function sharedPromptWarning(){
 return tr('長影片將共用同一份提示詞，動作和台詞可能每隔幾秒重播。可取消並回到草稿使用提示詞強化或手動分段。',
  'A long video will reuse one prompt across windows. Actions and dialogue may replay. Cancel to enhance or split the draft.');
}
function windowPreview(j){
 const plan=j.window_plan;
 if(!plan)return '';
 const text=j.config.prompt,beats=text.split(/(?<=\s)\|\|(?=\s)/);
 if(beats.length===1&&!text.includes('\n'))beats.splice(0,1,...text.split(' | '));
 let end=0;
 const ranges=plan.frames.map((frames,i)=>{
  const start=end;end+=frames;
  const label='#'+(i+1)+' · '+(start/24).toFixed(2)+'–'+(end/24).toFixed(2)+' s';
  if(plan.shared)return label;
  return `<details><summary>${label}</summary><div class="proposal-text">${esc(beats[i]?.trim())}</div></details>`;
 });
 const mode=plan.memory_source?(plan.target_segments?tr('約 ','Target ')+Number(plan.target_segments)+tr(' 段',''):tr('自動分段','Automatic')):tr('手動視窗','Manual windows');
 const memory=plan.budget_gb?' · '+tr('規劃顯存 ','Planning budget ')+Number(plan.budget_gb).toFixed(1)+' GiB':'';
 return `<section class="window-plan"><h3>${tr('分段提示詞','Window prompts')} · ${plan.prompts} / ${ranges.length}</h3>
 <div>${plan.latent_chain?'Latent · ':''}${mode} → ${ranges.length}${tr(' 段',' windows')}${memory}</div>
 <small>${tr('視窗','Window')} ${Number(plan.window_frames)} · ${tr('設定重疊','Configured overlap')} ${Number(plan.window_overlap)} ${tr('幀','frames')}</small>
 ${plan.adjusted?`<p class="notice">${tr('依顯存預算、幀數與尾段長度調整了段數，提示詞強化將採用實際段數。','Count adjusted for VRAM, frame grid and final interval. Enhancement uses the actual count.')}</p>`:''}
 ${plan.memory_source==='fallback'?`<p class="help">${tr('未取得顯存容量，使用指定預算或預估值。可在機器設定重新檢查。','GPU capacity unavailable. Using the configured cap or an estimate. Recheck the machine to refresh.')}</p>`:''}
 ${plan.shared?`<p class="notice">${tr('每段共用下方全文。','All windows share the full text. ')}${j.status==='draft'?tr('請用「提示詞強化」自動分段，或編輯提示詞，以 [Chunk 1]、[Chunk 2] 等獨立標題安排動作和台詞。','Enhance to split the story or edit using [Chunk 1], [Chunk 2], etc. on separate lines.'):''}</p>`:''}
 <small>${tr('新增畫面時間（不含重疊）','New footage excluding overlap')}</small>
 <div class="help">${ranges.join(plan.shared?'　':'')}</div></section>`;
}
function previewDraft(j){
 const c=j.config,e=j.enhancement;
 if(c.kind==='latent_decode'){
  $('#job-preview').innerHTML=`<h2>Latent Decode · ${esc(c.output_ext.toUpperCase())}</h2>
   <p>${esc(c.size)} · ${c.frames?c.frames+tr(' 幀',' frames'):tr('解碼時確認長度','Duration determined at decode')}</p>
   <ol>${c.refs.map((x,i)=>`<li>${esc(x.name)} ${i?' · '+tr('重疊 ','Overlap ')+esc(c.options.decode_overlaps?.[i-1]??c.options.decode_overlap):''}</li>`).join('')}</ol>`;
  return;
 }
 const text=c.kind==='storyboard'?JSON.stringify(c.options.shots,null,2):c.prompt;
 const lines=text.match(/<d>[\s\S]*?<\/d>/g)||[];
 const warnings=[];
 if(/\b(?:subtitles?|captions?)\b/i.test(text.replace(/<d>[\s\S]*?<\/d>/g,'')))warnings.push(tr('檢查字幕相關措辭','Check caption references'));
 if(lines.length!==new Set(lines).size)warnings.push(tr('有重複台詞，請確認','Check repeated lines'));
 $('#job-preview').innerHTML=`<div class="section-head"><h2>#${j.position+1} · ${tr('最終提示詞','Final prompt')}</h2>${btn('job-edit',tr('編輯','Edit'),j.id)}</div>
 ${posePanel(j)}
 ${c.options?.initial_latent_id?'<p>Latent · '+esc(c.asset_map[c.options.initial_latent_id].name)+' · '+tr('片尾 39 幀','39 tail frames')+'</p>':''}
 <div class="draft-media">${[...(canComparePose(j)?[]:jobImages(c)),...c.source&&c.kind!=='lip'?[c.source]:[]].slice(0,4).map(a=>`<button data-action="asset-preview" data-id="${a.id}">${thumb(a)}</button>`).join('')}</div>
 <small>Seed ${c.seed} · ${c.latent_target_size?esc(c.size)+' → ':''}${esc(c.final_size)} · ${esc(c.has_audio===true?tr('原音','Original'):c.has_audio===false?'Silent':c.options?.audio||'')}</small>
 ${e?.result?.error?`<p class="error-text">${esc(e.result.error)}</p>`:''}
 ${warnings.map(w=>`<p class="notice">${w}</p>`).join('')}
 ${windowPreview(j)}
 ${lines.length?`<details open><summary>${tr('台詞','Lines')} · ${lines.length}</summary>${lines.map(x=>`<p>${esc(x.slice(3,-4))}</p>`).join('')}</details>`:''}
 <div class="proposal-text final-copy">${esc(text)}</div>`;
}
function promptDiff(a='',b=''){
 const parts=s=>s.split(/(?=^(?:subject_definitions|summary|retention_analysis|detailed_description|integrated_multimodal_description|overall_soundscape|non_diegetic_music):)/mi);
 const map=s=>new Map(parts(s).map((p,i)=>[p.match(/^([a-z_]+):/i)?.[1]||'#'+(i+1),p.trim()]));
 const l=map(a),r=map(b);
 function compare(left,right){
  // Longest common subsequence on words and CJK characters, bounded for large scripts.
  const tokens=s=>s.match(/[a-z0-9_]+|\s+|./gi)||[];
  const x=tokens(left),y=tokens(right);
  if(x.length*y.length>1500000||x.length+y.length>9000)return `<del>${esc(left)}</del><ins>${esc(right)}</ins>`;
  const dp=Array.from({length:x.length+1},()=>new Uint16Array(y.length+1));
  for(let i=x.length-1;i>=0;i--)for(let j=y.length-1;j>=0;j--)dp[i][j]=x[i]===y[j]?1+dp[i+1][j+1]:Math.max(dp[i+1][j],dp[i][j+1]);
  let i=0,j=0,html='';
  while(i<x.length||j<y.length){
   if(x[i]===y[j]){html+=esc(x[i++]);j++;}
   else if(j===y.length||i<x.length&&dp[i+1][j]>=dp[i][j+1])html+='<del>'+esc(x[i++])+'</del>';
   else html+='<ins>'+esc(y[j++])+'</ins>';
  }
  return html;
 }
 return `<div class="diff">${[...new Set([...l.keys(),...r.keys()])].map(k=>`<details ${l.get(k)!==r.get(k)?'open':''}><summary>${esc(k)} ${l.get(k)===r.get(k)?tr('相同','Unchanged'):''}</summary><div class="proposal-text">${compare(l.get(k)||'',r.get(k)||'')}</div></details>`).join('')}</div>`;
}
function selection(){
 const jobs=vm.batch.jobs.filter(j=>selectedJobs.has(j.id));
 if(!jobs.length)throw Error(tr('先勾選任務','Select jobs first'));
 return {id:vm.batch.id,revisions:Object.fromEntries(jobs.map(j=>[j.id,j.revision]))};
}
async function submitBulk(action,data={},target=selection()){
 const b=await api('batches.bulk',{...target,action,...data});
 selectedJobs.clear();filter.draft='';$('#dialog').close();await refresh();
 if(b.id===vm.batch.id){vm.batch=b;renderBatch();}else location.hash='batch/'+b.id;
}
function bulkEditor(){
 vm.bulkTarget=selection();
 showDialog(tr('批次編輯','Bulk edit')+' · '+selectedJobs.size,`<div class="form-grid">
 <label>Seed<select id="bulk-seed">${opt('',tr('不變','Keep'))}${opt('random',tr('逐筆隨機','Random per item'))}${opt('fixed',tr('指定','Fixed'))}</select></label>
 <label>Seed #<input id="bulk-number" type="number" min="0" max="4294967295"></label>
 <label>VRAM (GB)<input id="bulk-vram" type="number" min="0" placeholder="${tr('不變，0 自動','Keep, 0 auto')}"></label>
 <label>Prompt<select id="bulk-mode">${opt('',tr('不變','Keep'))}${opt('append',tr('追加','Append'))}${opt('replace',tr('搜尋取代','Find and replace'))}${opt('set',tr('覆寫','Overwrite'))}</select></label></div>
 <div class="field"><input id="bulk-find" placeholder="${tr('要搜尋的文字','Find')}"><textarea rows="6" id="bulk-text" placeholder="${tr('新文字','New text')}"></textarea></div>
 ${btn('bulk-save',tr('套用變更','Apply changes'),'','primary')}`);
}

function workflowField(){
 return `<div class="form-grid workflow"><label>${tr('生成引擎','Render engine')}<select id="workflow">${opt('','Tela')}${(vm.templates||[]).map(t=>opt(t.name,'ComfyUI · '+t.name)).join('')}</select></label>
 <label hidden id="port-label">ComfyUI · ${tr('執行機器連接埠','Worker port')}<input type="number" id="comfy-port" value="8188" min="1" max="65535"></label></div>
 <div id="workflow-check" hidden><label class="check" id="gb-option"><input type="checkbox" id="gb-mode">${tr('GB10 相容版 · 改用 H3 FP16 放大，不使用 Semantic Bridge','GB10 variant · H3 FP16 upscale, bypass Semantic Bridge')}</label>${btn('check-comfy',tr('檢查節點與模型','Check nodes and models'))}<small id="check-result"></small></div><p id="workflow-help" class="help"></p>`;
}
function workflowValue(){return $('#workflow')?.value?{name:$('#workflow').value,port:Number($('#comfy-port').value),gb10:$('#gb-mode').checked}:null;}
function workflowHint(){
 const t=vm.templates.find(t=>t.name===$('#workflow').value);
 $('#port-label').hidden=!t;
 $('#workflow-check').hidden=!t;
 $('#check-result').textContent='';
 $('#gb-option').hidden=t?.scale!==1.4;$('#gb-mode').checked=false;
 $('#workflow-help').textContent=t?tr('採樣段數 ','Passes ')+t.passes+' · ×'+t.scale+' · '+t.slots.filter(s=>/REF_|FRAME|AUD/.test(s)).join(' + ')+' · '+t.audio.join(', ')+' · '+tr('音訊和模型依工作流，最終尺寸可能取整。','Workflow controls sound and models. Output size may round.'):'';
}
function mediaActions(a,scope){
 return `<div class="media-tags">${btn('star',a.notes?.favorite?tr('已收藏','Saved'):tr('收藏','Save'),a.id,a.notes?.favorite?'star':'')}${btn('tag-one',tr('標記','Tag'),a.id)}${scope==='asset'?`<button data-action="usage" data-id="${a.id}" ${a.usage_count?'':'disabled'}>${tr('紀錄','Usage')}(${a.usage_count||0})</button>`:''}
 <small>${esc([a.notes?.collection,a.notes?.tags,a.notes?.rating?a.notes.rating+'/5':''].filter(Boolean).join(' · '))}</small></div>`;
}
const libraryOrders=new Map();
function librarySort(category){
 if(!libraryOrders.has(category)){
  let mode='name';
  try{mode=localStorage.getItem('telaHub.library.sort.'+category)||mode;}catch{}
  libraryOrders.set(category,mode);
 }
 return libraryOrders.get(category);
}
function librarySortField(){
 const modes=[['name','名稱 · 升冪','Name A–Z'],['desc','名稱 · 降冪','Name Z–A'],
  ['new','入庫時間 · 新到舊','Newest first'],['old','入庫時間 · 舊到新','Oldest first'],
  ['favorite','收藏優先','Favorites first'],['rating','評分 · 高到低','Highest rated'],
  ['most','使用紀錄 · 多到少','Most used'],['usage','使用紀錄 · 少到多','Least used']];
 if(['ref_vids','ref_voice'].includes(vm.category))modes.push(['short','時長 · 短到長','Shortest first'],['long','時長 · 長到短','Longest first']);
 return `<label>${tr('排序','Sort')} <select id="asset-sort">${modes.map(([key,zh,en])=>opt(key,tr(zh,en),librarySort(vm.category)===key)).join('')}</select></label>`;
}
function assetTools(){
 return `<select id="media-filter">${opt('',tr('全部','All'))}${opt('*',tr('收藏','Favorites'),filter.asset==='*')}${[...new Set(vm.assets.map(a=>a.notes?.collection).filter(Boolean))].map(x=>opt(x,x,filter.asset===x)).join('')}</select>
 ${btn('tag-many',tr('批次標記','Tag selected'))}${btn('asset-all',tr('全選可見','Select visible'))}
 ${btn('asset-clear',tr('清空選取','Deselect'))}${btn('asset-hide',tr('移除所選','Remove selection'))}
 ${librarySortField()}<select id="tile-size">${opt('medium',tr('一般縮圖','Medium'),filter.tileSize==='medium')}${opt('small',tr('小縮圖','Small'),filter.tileSize==='small')}${opt('large',tr('大縮圖','Large'),filter.tileSize==='large')}</select>`;
}
function assetThumb(a){
 if(a.category==='ref_voice')return btn('waveform',tr('查看波形','Waveform'),a.id);
 return `<button class="media-thumbnail" data-action="asset-preview" data-id="${a.id}" aria-label="${esc(tr('查看 ','View ')+a.name)}">${thumb(a)}</button>`;
}
function filterAssets(){
 const q=$('#asset-search').value.toLowerCase();
 const byId=new Map(vm.assets.map(a=>[a.id,a]));
 $$('.asset-tile').forEach(x=>{
  const a=byId.get(x.dataset.key);
  x.hidden=!x.dataset.name.includes(q)||(filter.asset==='*'?!a.notes?.favorite:!!filter.asset&&a.notes?.collection!==filter.asset);
 });
}
function mediaSet(){return vm.page==='assets'?vm.assetSet:selectedMedia;}
function mediaItem(id){return (vm.page==='assets'?vm.assets:vm.gallery).find(x=>x.id===id);}
async function updateMedia(ids,changes){
 const asset=vm.page==='assets';
 await api('media.notes',{ids,scope:asset?'asset':'result',...changes});
 $('#dialog').close();
 for(const id of ids){const x=mediaItem(id);x.notes={...x.notes,...changes};}
 if(asset){const q=$('#asset-search').value;renderAssets();$('#asset-search').value=q;filterAssets();}else renderGallery();
}
function tagDialog(ids){
 if(!ids.length)throw Error(tr('請先選擇素材','Select media'));
 vm.tagTargets=ids;
 const meta=ids.length===1?mediaItem(ids[0]).notes||{}:{};
 showDialog(tr('整理素材','Organize media')+' · '+ids.length,`<div class="field"><label>${tr('集合','Collection')}</label><input id="collection" value="${esc(meta.collection)}"></div>
 <div class="field"><label>${tr('標籤','Tags')}</label><input id="tags" value="${esc(meta.tags)}"></div>
 <div class="field"><label>${tr('評分','Rating')}</label><select id="rating">${opt('',tr('維持原值','Keep'))}${[0,1,2,3,4,5].map(n=>opt(n,n?n+'/5':tr('無','None'),n===meta.rating)).join('')}</select></div>
 ${btn('tag-save',tr('儲存','Save'),'','primary')}`);
}

function gallerySortOptions(){
 const choices=[
  ['newest','最新優先','Newest first'],['oldest','最舊優先','Oldest first'],
  ['name','名稱 A → Z','Name A → Z'],['name-desc','名稱 Z → A','Name Z → A'],
  ['favorite','收藏優先','Favorites first'],['rating-desc','評分高到低','Highest rated'],['rating-asc','評分低到高','Lowest rated']
 ];
 return choices.map(([key,zh,en])=>opt(key,tr(zh,en),key===vm.galleryOrder)).join('');
}
function galleryComparator(mode){
 const names=new Intl.Collator(I18N.locale(),{numeric:true,sensitivity:'base'});
 return (a,b)=>{
  const latest=b.updated-a.updated;
  if(mode==='oldest')return -latest;
  if(mode==='name'||mode==='name-desc')return (mode==='name'?1:-1)*names.compare(a.name,b.name)||latest;
  if(mode==='favorite')return Number(!!b.notes.favorite)-Number(!!a.notes.favorite)||latest;
  if(mode==='rating-desc'||mode==='rating-asc'){
   const left=a.notes.rating||0,right=b.notes.rating||0;
   if(!left||!right)return right-left||latest;
   return (mode==='rating-desc'?right-left:left-right)||latest;
  }
  return latest;
 };
}
function nextRating(value){return value?value%5+1:3;}
function ratingButton(x){
 const n=x.notes.rating||0,face=['😐','😭','🙁','😐','🙂','😄'][n];
 const label=(n?n+'/5':tr('尚未評分','Unrated'))+' · '+tr('按一下改為 ','Click for ')+nextRating(n)+'/5';
 return `<button class="quick-rating" data-action="rate-result" data-id="${esc(x.id)}" data-rating="${n}" title="${label}" aria-label="${label}"><span aria-hidden="true">${face}</span> ${n||'–'}</button>`;
}
function galleryControls(x){
 const tags=[x.notes.collection,x.notes.tags].filter(Boolean).join(' · ');
 return `${tags?`<small class="gallery-tags">${esc(tags)}</small>`:''}
 <div class="gallery-controls">
  <div class="gallery-tools">
   <a class="button" download="${esc(x.id)}.${x.ext}" href="${mediaURL(x)}">${tr('下載','Download')}</a>
   ${btn('star',x.notes.favorite?tr('已收藏','Saved'):tr('收藏','Save'),x.id,x.notes.favorite?'star':'')}
   ${btn('tag-one',tr('標記','Tag'),x.id)}${btn('recycle',tr('刪除','Delete'),x.id,'danger')}
  </div>
  ${resultTaskButtons(x.id,x.status)}
  <div class="gallery-more">${btn('result-import',tr('加入素材庫','Add to library'),x.id)}${btn('inspect-media',tr('放大預覽','Preview'),x.id)}${ratingButton(x)}</div>
 </div>`;
}
async function openGallery(){
 const list=await api('gallery.list');if(vm.page!=='gallery')return;
 vm.gallery=list;
 for(const id of selectedMedia)if(!list.some(x=>x.id===id))selectedMedia.delete(id);
 const select=(key,label)=>`<select id="gallery-${key}">${opt('',label)}${[...new Set(list.map(x=>x[key]).filter(Boolean))].map(v=>opt(v,v)).join('')}</select>`;
 $('#main').innerHTML=title(tr('生成畫廊','Gallery'),tr('成品與參數 · 可選取 2 至 4 支影片同步比較','Results and settings · Select 2–4 clips for playback'))+
 `<div class="toolbar gallery-filter"><input type="search" id="gallery-query" placeholder="${tr('搜尋名稱、標籤、Seed','Search, tags, seed')}">${select('machine',tr('機器','Machine'))}${select('kind',tr('類型','Task'))}${select('model',tr('模型 / 工作流','Model / Workflow'))}${select('ext',tr('格式','Format'))}
 <input type="date" id="gallery-day"><label class="check"><input type="checkbox" id="fav-only">${tr('收藏','Favorites')}</label>
 <label>${tr('顯示排序','Sort by')} <select id="gallery-sort">${gallerySortOptions()}</select></label></div>
 <div class="batch-tools"><strong id="gallery-total"></strong>${btn('ab',tr('同步比較','Compare'),'','primary')}${btn('tag-many',tr('批次標記','Tag selection'))}${btn('downloads',tr('下載所選','Download selection'))}<button data-action="select-all-media" title="${tr('選取所有頁面符合篩選的成品','Select all matching results across pages')}">${tr('全部選取','Select all')}</button>${btn('clear-media',tr('取消選取','Deselect'))}${btn('recycle-many',tr('刪除選取項目','Delete selected'),'','danger')}</div>
 <div id="gallery-grid"></div><div id="gallery-page" class="toolbar"></div>`;
 vm.gp=0;renderGallery();
}
const mediaURL=x=>'/media/result/'+x.id+'/output.'+x.ext;
function renderGallery(){
 const q=$('#gallery-query').value.toLowerCase(),date=$('#gallery-day').value;
 const list=vm.gallery.filter(x=>['machine','kind','model','ext'].every(k=>!$('#gallery-'+k).value||$('#gallery-'+k).value===x[k])&&
  (!$('#fav-only').checked||x.notes.favorite)&&(!date||new Date(x.updated*1000).toLocaleDateString('sv-SE')===date)&&
  [x.name,x.id,x.seed,x.notes.tags,x.notes.collection].join(' ').toLowerCase().includes(q));
 vm.galleryOrder=$('#gallery-sort').value;
 vm.galleryView=list.sort(galleryComparator(vm.galleryOrder));
 const pages=Math.max(1,Math.ceil(list.length/24));vm.gp=Math.min(vm.gp,pages-1);
 $('#gallery-total').textContent=list.length+tr(' 件成品 · 已選 ',' results · selected ')+selectedMedia.size;
 $('#gallery-grid').innerHTML=list.slice(vm.gp*24,vm.gp*24+24).map(x=>`<article class="gallery-item">
 <div class="gallery-media" data-view-id="${x.id}">${x.ext==='mp4'?`<video class="rollover" loop playsinline preload="metadata" src="${mediaURL(x)}#t=0.15"></video>`:x.ext==='png'?`<img loading="lazy" src="${mediaURL(x)}" alt="">`:`<audio controls src="${mediaURL(x)}"></audio>`}
 <input type="checkbox" aria-label="${tr('選取','Select')}" data-media="${x.id}" ${selectedMedia.has(x.id)?'checked':''}></div>
 <a href="#batch/${x.batch}" data-focus="${x.id}">${esc(x.name)}</a>
 <small>${esc(x.machine)} · ${esc(x.kind)} · ${esc(x.size)}<br>${new Date(x.updated*1000).toLocaleString()} · Seed ${x.seed}</small>
 ${galleryControls(x)}</article>`).join('')||`<p>${tr('找不到成品','No results')}</p>`;
 $('#gallery-page').innerHTML=(vm.gp?btn('gallery-prev','←'):'')+' '+(vm.gp+1)+' / '+pages+' '+(vm.gp+1<pages?btn('gallery-next','→'):'');
}
function confirmRecycle(ids){
 if(!ids.length)throw Error(tr('請先選取成品','Select results first'));
 const items=ids.map(id=>{
  const job=vm.batch?.jobs.find(j=>j.id===id);
  return job?{id,name:vm.batch.name,ext:job.config.output_ext||'mp4'}:mediaItem(id);
 });
 vm.toRecycle=ids;
 showDialog(tr('刪除成品','Delete results')+' · '+ids.length,`<p>${tr('將下列主成品移至 Hub 主機的 Windows 資源回收桶。原素材、比較影片和任務紀錄會保留。','Move these main outputs to the Windows Recycle Bin on the Hub host. Keep sources, comparisons and job records.')}</p>
 <ol class="delete-list">${items.map(x=>`<li>${esc(x.name)} · ${esc(x.id)}.${esc(x.ext)}</li>`).join('')}</ol>
 <div class="actions">${btn('close-dialog',tr('取消','Cancel'))}${btn('confirm-recycle',tr('移至資源回收桶','Move to Recycle Bin'),'','danger')}</div>`);
}
function compareMedia(){
 const items=[...selectedMedia].map(mediaItem);
 if(items.length<2||items.length>4||items.some(x=>x?.ext!=='mp4'))throw Error(tr('請選 2 到 4 支影片','Choose 2–4 videos'));
 showDialog(tr('同步比較','Compare'),`<div class="ab-grid">${items.map((x,i)=>`<div><video playsinline preload="auto" ${i?'muted':''} src="${mediaURL(x)}"></video><small>${'ABCD'[i]} · ${esc(x.name)} · Seed ${x.seed}</small></div>`).join('')}</div>
 <div class="toolbar">${btn('ab-play',tr('播放 / 暫停','Play / Pause'))}${btn('ab-reset',tr('回到開頭','Start over'))}
 <select id="ab-audio">${items.map((x,i)=>opt(i,tr('音訊 ','Audio ')+'ABCD'[i])).join('')}${opt(-1,tr('靜音','Mute'))}</select>
 <input type="range" id="ab-time" min="0" value="0" step=".01" max="1"></div>`);
 const v=$$('.ab-grid video');
 v.forEach(x=>{x.onended=()=>v.forEach(z=>z.pause());x.onloadedmetadata=()=>$('#ab-time').max=Math.min(...v.map(z=>z.duration||Infinity));});
 v[0].ontimeupdate=()=>{if(!$('#ab-time'))return;$('#ab-time').value=v[0].currentTime;for(const x of v.slice(1))if(Math.abs(v[0].currentTime-x.currentTime)>.12)x.currentTime=v[0].currentTime;};
 $('#ab-time').oninput=e=>v.forEach(x=>x.currentTime=+e.target.value);
 $('#ab-audio').onchange=e=>v.forEach((x,i)=>x.muted=i!==+e.target.value);
}
$('#dialog').addEventListener('close',()=>$$('#dialog video,#dialog audio').forEach(x=>x.pause()));

Object.assign(actions,{
 'asset-clear':()=>{vm.assetSet.clear();$$('[data-asset-pick]').forEach(x=>x.checked=false);$('#asset-selection').textContent=tr('已選 0','Selected 0');},
 'asset-hide':async()=>{
  if(!vm.assetSet.size||!confirm(tr('移出素材庫，保留原始檔及既有工作？','Remove from library, keeping originals and existing jobs?')+' '+vm.assetSet.size))return;
  const revisions=Object.fromEntries([...vm.assetSet].map(id=>[id,assetById(id).revision]));
  await api('assets.hide_many',{revisions});
  for(const id of vm.assetSet)for(const key of ['imageSet','secondarySet','sourceSet','voiceSet','firstSet','lastSet','canvasSet','maskSet'])vm[key].delete(id);
  const q=$('#asset-search').value;vm.assetSet.clear();await loadAssets();await refresh();renderAssets();$('#asset-search').value=q;filterAssets();
 },
 'usage':async b=>{
  const jobs=await api('assets.usage',{id:b.dataset.id});
  const total=assetById(b.dataset.id)?.usage_count||0;
  showDialog(tr('累計使用','Total uses')+' · '+total,`<p class="help">${tr('每筆成功生成計一次，包含已清除的歷史。可開啟的成品','One use per successful job, including cleared history. Available results')} · ${jobs.length}</p>`+jobs.map(x=>`<p><a data-focus="${x.id}" href="#batch/${x.batch}">${esc(x.name)} · #${x.position+1}</a> ${badge(x.status)}</p>`).join(''));
 },
 'waveform':async b=>{
  const url='/media/asset/'+b.dataset.id;
  showDialog(assetById(b.dataset.id).name,`<canvas id="wave" width="960" height="135"></canvas><audio controls id="wave-player" src="${url}"></audio>`);
  const canvas=$('#wave'),player=$('#wave-player'),ctx=canvas.getContext('2d');
  const ac=new AudioContext();
  try{
   const decoded=await ac.decodeAudioData(await (await fetch(url)).arrayBuffer());
   const samples=decoded.getChannelData(0),n=Math.ceil(samples.length/canvas.width);
   ctx.fillStyle='#8cd7bd';
   for(let x=0;x<canvas.width;x++){
    let peak=0;
    for(let i=x*n;i<Math.min(samples.length,(x+1)*n);i++)peak=Math.max(peak,Math.abs(samples[i]));
    ctx.fillRect(x,67-peak*65,1,Math.max(1,130*peak));
   }
   canvas.onclick=e=>player.currentTime=e.offsetX/canvas.clientWidth*decoded.duration;
  }finally{await ac.close();}
 },
 'check-comfy':async()=>{
  const option=workflowValue(),machine=$('#task-machine').value;
  const r=await api('comfy.check',{machine,...option});
  $('#check-result').textContent=machine+' · '+r.nodes+tr(' 個節點及模型選項通過',' nodes and model choices OK');
 },
 'queue-filter':()=>{filter.query=$('#queue-query').value;filter.machine=$('#queue-machine').value;vm.resultPage=1;renderQueue();},
 'queue-reset':()=>{filter.query=filter.machine='';renderQueue();},
 'failed-only':()=>{filter.draft='issue';filterDraft();const row=$('.job-row:not([hidden])');if(row)chooseJobRow(row);},
 'dismiss-issue':b=>toggleIssue(b.dataset.id,false),
 'restore-issue':b=>toggleIssue(b.dataset.id,true),
 'retry-issue':async b=>{
  const id=b.dataset.id,issue=vm.state.issues.find(x=>x.id===id);
  vm.batch=await api('batches.get',{id:issue.batch});vm.job=null;
  if(!vm.batch.jobs.some(x=>x.id===id&&failedEnhance(x)))throw Error(tr('此項狀態已變更','Issue changed'));
  history.replaceState(null,'','#batch/'+issue.batch);renderBatch();await openEnhance(id,new Set([id]));
 },
 'resolve-failed':async b=>{
  const batch=await api('batches.get',{id:b.dataset.id});
  if(!batch.jobs.some(failedEnhance))throw Error(tr('無待重試項目','No failed items'));
  vm.batch=batch;go('queue');history.replaceState(null,'','#batch/'+batch.id);renderBatch();actions['failed-only']();
  const jobs=batch.jobs.filter(failedEnhance);
  await openEnhance(jobs.length===1?jobs[0].id:null,new Set(jobs.map(x=>x.id)));
 },
 'repair-compare':async b=>{await api('jobs.compare',{id:b.dataset.id});await refresh();await route();},
 'check-all':()=>{$$('.job-row:not([hidden]) [data-draft]').forEach(x=>selectedJobs.add(x.dataset.draft));filterDraft();},
 'check-none':()=>{selectedJobs.clear();filter.draft='';filterDraft();},
 'bulk-edit':bulkEditor,
 'bulk-save':()=>{
  const mode=$('#bulk-mode').value,seed=$('#bulk-seed').value,gb=$('#bulk-vram').value,data={};
  if(mode)Object.assign(data,{mode,find:$('#bulk-find').value,prompt:$('#bulk-text').value});
  if(seed==='fixed'&&!$('#bulk-number').value)throw Error('Seed?');
  if(seed)data.seed=seed==='fixed'?Number($('#bulk-number').value):null;
  if(gb!=='')data.vram_gb=Number(gb)||null;
  if(!Object.keys(data).length)throw Error(tr('請選擇要修改的設定','Choose a change'));
  return submitBulk('edit',data,vm.bulkTarget);
 },
 'bulk-copy':()=>submitBulk('copy'),
 'bulk-send':()=>{
  const shared=vm.batch.jobs.some(j=>selectedJobs.has(j.id)&&j.window_plan?.shared);
  if(confirm((shared?sharedPromptWarning()+'\n\n':'')+tr('只排程已選取的任務？','Queue selected tasks only?')+' '+selectedJobs.size))return submitBulk('enqueue');
 },
 'bulk-enhance':()=>{selection();return openEnhance(null,selectedJobs);},
 'gallery-compose':async b=>{
  const id=b.dataset.id;
  const asset=await api('jobs.import_result',{id,name:id,task_only:true});
  vm.pendingOutput=asset;
  $('#dialog').close();
  location.hash='compose';
 },
 'gallery-settings':async b=>{
  const id=b.dataset.id,job=await api('jobs.get',{id});
  const item=vm.gallery?.find(x=>x.id===id)||vm.state.batches.find(x=>x.id===job.batch);
  // Never import sibling jobs, even when the gallery has a multi-selection.
  const batch={name:item?.name||labels[job.config.kind],machine:item?.machine||job.config.machine?.id,jobs:[job]};
  vm.pendingReuse={batch,job,fromGallery:true};
  $('#dialog').close();
  location.hash='compose';
 },
 'regenerate':async b=>{
  const result=await api('jobs.regenerate',{id:b.dataset.id});
  $('#dialog').close();await refresh();location.hash='batch/'+result.id;
 },
 'rate-result':async b=>{
  const item=mediaItem(b.dataset.id),rating=nextRating(item.notes.rating);
  await api('media.notes',{scope:'result',ids:[item.id],rating});
  item.notes.rating=rating;
  if(!b.isConnected)return;
  if(vm.galleryOrder.startsWith('rating-'))renderGallery();
  else{
   const focused=document.activeElement===b,container=b.parentElement;
   b.outerHTML=ratingButton(item);
   if(focused)$('.quick-rating',container).focus({preventScroll:true});
  }
 },
 'star':b=>updateMedia([b.dataset.id],{favorite:!mediaItem(b.dataset.id).notes?.favorite}),
 'tag-many':()=>tagDialog([...mediaSet()]),
 'tag-one':b=>tagDialog([b.dataset.id]),
 'tag-save':()=>{
  const changes={};
  for(const k of ['collection','tags','rating']){
   const v=$('#'+k).value;
   if(v||vm.tagTargets.length===1&&k!=='rating')changes[k]=k==='rating'?+v:v;
  }
  return updateMedia(vm.tagTargets,changes);
 },
 'asset-all':()=>{$$('.asset-tile:not([hidden]) [data-asset-pick]').forEach(x=>{x.checked=true;vm.assetSet.add(x.dataset.assetPick);});$('#asset-selection').textContent=tr('已選 ','Selected ')+vm.assetSet.size;},
 'ab':compareMedia,
 'ab-play':async()=>{const v=$$('.ab-grid video');if(v[0].paused)await Promise.all(v.map(x=>x.play()));else v.forEach(x=>x.pause());},
 'ab-reset':()=>$$('.ab-grid video').forEach(x=>x.currentTime=0),
 'gallery-prev':()=>{vm.gp--;renderGallery();window.scrollTo(0,0);},
 'gallery-next':()=>{vm.gp++;renderGallery();window.scrollTo(0,0);},
 'recycle':b=>confirmRecycle([b.dataset.id]),
 'recycle-many':()=>confirmRecycle([...selectedMedia]),
 'confirm-recycle':async()=>{
  const ids=vm.toRecycle,batchId=vm.batch?.id;
  if(ids.includes(vm.job?.id))for(const el of $$('#job-preview video,#job-preview audio')){
   el.pause();el.removeAttribute('src');el.load();
  }
  for(const card of $$('.gallery-item')){
   if(!ids.includes($('[data-media]',card).dataset.media))continue;
   for(const el of $$('video,audio',card)){el.pause();el.removeAttribute('src');el.load();}
  }
  try{
   const r=await api('gallery.recycle',{ids});
   for(const id of r.recycled)selectedMedia.delete(id);
   if(vm.gallery)vm.gallery=vm.gallery.filter(x=>!r.recycled.includes(x.id));
   $('#dialog').close();
   if(r.errors.length)throw Error(r.errors.map(x=>x.id.slice(0,8)+' · '+x.error).join('\n'));
  }finally{
   if($('#gallery-grid'))renderGallery();
   if(batchId&&vm.batch?.id===batchId){
    const batch=await api('batches.get',{id:batchId});
    if(vm.batch?.id===batchId){vm.batch=batch;renderBatch();}
   }
  }
 },
 'select-all-media':()=>{selectedMedia.clear();for(const x of vm.galleryView)selectedMedia.add(x.id);renderGallery();},
 'clear-media':()=>{selectedMedia.clear();renderGallery();},
 'downloads':async()=>{for(const id of selectedMedia){const a=document.createElement('a');a.href=mediaURL(mediaItem(id));a.download=id+'.'+mediaItem(id).ext;a.click();await new Promise(r=>setTimeout(r,250));}}
});
document.addEventListener('click',e=>{const link=e.target.closest('[data-focus]');if(link){vm.focusJob=link.dataset.focus;$('#dialog').close();}});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.id==='queue-query')actions['queue-filter']();});
document.addEventListener('input',e=>{if(e.target.closest('.gallery-filter')){vm.gp=0;renderGallery();}});
document.addEventListener('change',e=>{
 const t=e.target;
 if(t.dataset.draft){picked(selectedJobs,t.dataset.draft,t.checked);filterDraft();}
 if(t.dataset.media){picked(selectedMedia,t.dataset.media,t.checked);$('#gallery-total').textContent=tr('已選 ','Selected ')+selectedMedia.size;}
 if(t.id==='draft-filter'){filter.draft=t.value;filterDraft();}
 if(t.id==='queue-machine')actions['queue-filter']();
 if(t.id==='asset-sort'){
  libraryOrders.set(vm.category,t.value);
  try{localStorage.setItem('telaHub.library.sort.'+vm.category,t.value);}catch{}
  const grid=$('#asset-grid'),tiles=new Map($$('.asset-tile',grid).map(el=>[el.dataset.key,el]));
  for(const asset of vm.assets.filter(a=>tiles.has(a.id)).sort(assetComparator(t.value)))grid.append(tiles.get(asset.id));
 }
 if(t.id==='tile-size')$('#asset-grid').dataset.size=filter.tileSize=t.value;
 if(t.id==='media-filter'){filter.asset=t.value;filterAssets();}
 if(t.id==='workflow')workflowHint();
 if(['task-machine','gb-mode','comfy-port'].includes(t.id)&&$('#check-result'))$('#check-result').textContent='';
});

function loraPanel(kind){
 if(!taskCatalog[kind]?.lora_modes?.length)return '';
 return `<details id="lora-panel"><summary>LoRA · ${tr('選用已安裝的權重','Choose installed weights')}</summary>
 <p class="help">${tr('掃描執行機器的 Tela 與 ComfyUI loras 資料夾。請確認 LoRA 與主模型相容；相同檔名不代表相容。請勿重複疊加加速權重。','Scan the worker’s Tela and ComfyUI loras folders. Check base model compatibility and avoid stacking acceleration adapters.')}</p>
 <div class="actions">${btn('lora-scan',tr('掃描 LoRA','Scan LoRAs'))}<small id="lora-info"></small></div>
 <div id="lora-rows"></div><button hidden data-action="lora-add">${tr('新增 LoRA','Add LoRA')}</button></details>`;
}
function loraRows(){
 const panel=$('#lora-panel');
 if(!panel||panel.hidden)return [];
 const specs=[];
 for(const row of $$('.lora-row',panel)){
  const file=$('select',row).value;
  if(!file)continue;
  const strength=$('input',row).valueAsNumber;
  if(!Number.isFinite(strength))throw Error(tr('請填寫 LoRA 強度','Specify LoRA strength'));
  if(specs.some(s=>s.startsWith(file+':')))throw Error(tr('請勿重複選擇 LoRA','Duplicate LoRA'));
  specs.push(file+':'+strength+':'+$('.lora-mode',row).value);
 }
 return specs;
}
function loraOptions(models){
 return opt('',tr('不套用','None'))+models.map(x=>opt(x.path,
  [x.name,x.family,x.format==='LoKr'?'LoKr':'',x.source].filter(Boolean).join(' · '))).join('');
}
function addLoraRow(){
 const panel=$('#lora-panel');
 const models=panel.available||[];
 if(!models.length)return;
 $('#lora-rows').insertAdjacentHTML('beforeend',`<div class="lora-row">
 <label>LoRA<select>${loraOptions(models)}</select></label>
 <label>${tr('強度','Strength')}<input type="number" step="0.05" value="0.7"></label>
 <label>${tr('載入方式','Mode')}<select class="lora-mode"><option value="fold">Fold</option>${vm.kind.startsWith('ideogram')?'':'<option value="branch">Branch</option>'}</select></label>
 ${btn('lora-remove',tr('移除','Remove'))}</div>`);
}
Object.assign(actions,{
 'lora-scan':async()=>{
  const machine=$('#task-machine').value,panel=$('#lora-panel');
  const models=await api('machines.loras',{id:machine});
  if(!panel.isConnected||machine!==$('#task-machine').value)return;
  panel.available=models;
  const choices=loraOptions(models);
  for(const select of $$('.lora-row select:not(.lora-mode)',panel)){
   const current=select.value;
   select.innerHTML=choices;
   if(current&&!models.some(x=>x.path===current)){
    select.add(new Option(current+tr('（未掃描到）',' (not found in scan)'),current));
   }
   select.value=current;
  }
  $('#lora-info').textContent=tr('偵測到 ','Found ')+models.length+tr(' 個 LoRA',' LoRAs');
  $('[data-action=lora-add]').hidden=!models.length;
  if(!$('.lora-row',panel))addLoraRow();
 },
 'lora-add':addLoraRow,
 'lora-remove':b=>b.closest('.lora-row').remove()
});
document.addEventListener('change',e=>{
 if(!$('#lora-panel'))return;
 if(e.target.id==='workflow')$('#lora-panel').hidden=!!e.target.value;
 if(e.target.id==='task-machine'){
  $('#lora-panel').available=[];$('#lora-rows').replaceChildren();$('#lora-info').textContent='';
  $('[data-action=lora-add]').hidden=true;
 }
});
