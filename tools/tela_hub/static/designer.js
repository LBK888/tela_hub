'use strict';
// Settings and visible preview both use the same server-side H3 compiler as batches.plan.
const sheetLabels={
 five:'標準五視圖',basic:'基礎四視圖',detail:'全部 13 視圖',turnaround:'全身三視圖',single:'單張全身',head:'頭部六視圖',clothing:'服裝正反面',
 face_front:'頭部正面',face_left:'頭部朝右',face_right:'頭部朝左',face_back:'頭部背面',face_3q_left:'頭部右斜側',face_3q_right:'頭部左斜側',
 body_front:'全身正面',body_left:'全身側面',body_back:'全身背面',clothing_front:'服裝正面',clothing_back:'服裝背面',hands:'雙手',feet:'雙腳',
 expression_neutral:'平靜',expression_joy:'微笑',expression_surprise:'驚訝',expression_anger:'憤怒',expression_sadness:'悲傷',expression_confusion:'驚恐',
 same_character:'同一角色',face:'臉部',footwear:'鞋履',head_hair:'頭髮與頭飾',upper_clothing:'上衣',back_clothing:'背部衣物',lower_body:'下身',other:'其他',
 none:'沿用原畫風',anime:'動漫',photo:'照片',realistic_painting:'寫實繪畫',semi_realistic_anime:'半寫實動漫',oil_painting:'油畫',watercolor:'水彩',gouache:'水粉',colored_pencil:'色鉛筆','3d':'3D',
 reference:'依參考圖',bare:'赤手',gloved:'手套',shod:'穿鞋',unshod:'赤腳',worn:'穿著展示',garment:'平鋪展示',pants:'長褲',skirt_robe:'裙裝／長袍',short_skirt:'短裙 · 沿用裙長',
 current:'標準',high:'高解析',max_8mp:'8 MP',max_16mp:'16 MP',auto:'自動',manual:'手動'
};
const sheetLabel=k=>tr(sheetLabels[k]||k,({five:'Standard 5',basic:'Basic 4',detail:'All 13',single:'Single',expression_confusion:'Frightened'})[k]||k.replaceAll('_',' '));
function sheetForm(){
 const c=taskCatalog.character_designer.designer;
 const select=(key,title,keys,labels={})=>`<div class="field"><label for="sheet-${key}">${title}</label><select id="sheet-${key}">${keys.map(k=>opt(k,labels[k]||sheetLabel(k))).join('')}</select></div>`;
 const size=(key,title)=>`<div class="field"><label for="sheet-${key}">${title}</label><input type="number" id="sheet-${key}" min="32" max="16384" step="32"></div>`;
 const toggle=(key,title)=>`<label class="check"><input type="checkbox" id="sheet-${key}">${title}</label>`;
 return `<section id="sheet-tool">
 <div class="section-head"><h2>Character Designer</h2><span id="sheet-dims" class="badge"></span></div>
 <div class="form-grid">
 ${select('preset',tr('視圖組合','View preset'),[...Object.keys(c.presets),'custom'],{custom:tr('自訂','Custom')})}
 ${select('style',tr('繪製風格','Style'),c.styles)}
 ${toggle('expression_sheet',tr('六格表情','Six expressions'))}
 ${toggle('layout',tr('使用版面引導圖','Use layout image'))}
 </div>
 <div id="sheet-views" class="actions">${c.views.map(k=>toggle(k,sheetLabel(k))).join('')}</div>
 <div id="sheet-appearance" class="form-grid">
 ${select('clothing_type',tr('服裝形狀','Clothing shape'),['reference','pants','skirt_robe','short_skirt','none'],{none:tr('無衣物 · 動物／吉祥物','Natural surface (mascots)')})}
 ${select('clothing_mode',tr('服裝展示','Clothing presentation'),['garment','worn'])}
 ${select('hand_state',tr('手部','Hands'),['reference','bare','gloved'])}
 ${select('footwear_state',tr('鞋履','Footwear'),['reference','shod','unshod'])}
 </div>
 <div class="form-grid">
 ${select('mode',tr('輸出尺寸','Sizing'),['auto','manual'])}
 ${select('resolution_profile',tr('解析度','Resolution'),c.profiles)}
 ${size('body_height',tr('全身高度（px）','Body height (px)'))}
 ${size('manual_width',tr('寬度（32 的倍數）','Width (step 32)'))}${size('manual_height',tr('高度（32 的倍數）','Height (step 32)'))}
 </div>
 <div id="sheet-roles" class="form-grid">${[1,2,3].map(i=>select('role'+i,tr('部位參考 ','Part image ')+i,c.roles,{head:tr('整個頭部','Head'),clothing:tr('衣物','Clothing')})).join('')}</div>
 <p class="help">${tr('下方選一張主圖。部位參考依勾選順序指派，開啟引導時第 2 張為版面圖。點選預覽中的格子可編輯個別提示詞。','Select a main image below. Roles follow selection order. The optional guide uses Picture 2. Click a panel to edit its prompt.')}</p>
 <div class="error-text" role="alert" id="sheet-error"></div>
 <div class="sheet-editor"><div id="sheet-map"></div>
 <div class="field"><label for="sheet-view-text" id="sheet-view-title"></label><textarea id="sheet-view-text" maxlength="2000" rows="4"></textarea>
 <div class="actions"><button type="button" id="sheet-reset">${tr('還原此格提示詞','Reset this prompt')}</button></div></div></div>
 <details id="sheet-parts"><summary>${tr('部位提示詞','Part prompts')}</summary><div class="form-grid">${c.parts.map(k=>`<div class="field"><label for="sheet-part-${k}">${sheetLabel(k)}</label><textarea rows="2" maxlength="1000" id="sheet-part-${k}"></textarea></div>`).join('')}</div></details>
 <div class="field"><label for="sheet-note">${tr('整張設定表的補充要求','Additional instructions')}</label><textarea rows="2" id="sheet-note"></textarea></div>
 <details><summary>${tr('預覽完整提示詞','Preview compiled prompt')}</summary><pre id="sheet-preview" class="log"></pre></details>
 </section>`;
}
const sheetEl=k=>document.getElementById('sheet-'+k);
function sheetSettings(){
 const c=taskCatalog.character_designer.designer,root=sheetEl('tool');
 const state={schema_version:3,views:c.views.filter(k=>sheetEl(k).checked),expression_sheet:sheetEl('expression_sheet').checked,
  size:{mode:sheetEl('mode').value},view_prompts:{...root.prompts},part_prompts:{},reference_roles:{}};
 for(const k of ['clothing_type','clothing_mode','hand_state','footwear_state','resolution_profile'])state[k]=sheetEl(k).value;
 for(const k of ['body_height','manual_width','manual_height'])state.size[k]=sheetEl(k).valueAsNumber;
 for(const k of c.parts)if(sheetEl('part-'+k).value.trim())state.part_prompts[k]=sheetEl('part-'+k).value;
 for(let i=1;i<=3;i++)state.reference_roles['reference_image_'+i]=sheetEl('role'+i).value;
 return {state,style:sheetEl('style').value,use_layout_image:sheetEl('layout').checked};
}
function initSheet(config){
 const c=taskCatalog.character_designer.designer,root=sheetEl('tool');
 let saved={};
 if(!config)try{saved=JSON.parse(localStorage.getItem('telaHub.sheet')||'{}')||{};}catch{}
 const opts=config?.options.designer||saved,s={...c.defaults,...opts.state};
 root.prompts={...s.view_prompts};
 for(const k of c.views)sheetEl(k).checked=s.views.includes(k);
 for(const k of ['clothing_type','clothing_mode','hand_state','footwear_state','resolution_profile'])sheetEl(k).value=s[k];
 for(const [k,v]of Object.entries({...c.defaults.size,...s.size}))sheetEl(k).value=v;
 sheetEl('expression_sheet').checked=!!s.expression_sheet;
 sheetEl('layout').checked=!!opts.use_layout_image;
 sheetEl('style').value=opts.style||'none';
 for(const k of c.parts)sheetEl('part-'+k).value=s.part_prompts[k]||'';
 for(let i=1;i<=3;i++)sheetEl('role'+i).value=s.reference_roles?.['reference_image_'+i]||'same_character';
 sheetEl('note').value=config?.sheet_note||'';
 root.oninput=e=>{
  const x=e.target;
  if(x===sheetEl('preset')&&c.presets[x.value])for(const k of c.views)sheetEl(k).checked=c.presets[x.value].includes(k);
  if(x===sheetEl('view-text')&&root.active){
   if(x.value.trim())root.prompts[root.active]=x.value;else delete root.prompts[root.active];
  }
  refreshSheet();
 };
 sheetEl('reset').onclick=()=>{delete root.prompts[root.active];refreshSheet();};
}
function refreshSheet(){
 const root=sheetEl('tool');if(!root?.prompts)return;
 const c=taskCatalog.character_designer.designer,designer=sheetSettings(),s=designer.state;
 sheetEl('preset').value=Object.keys(c.presets).find(k=>c.presets[k].length===s.views.length&&c.presets[k].every(id=>s.views.includes(id)))||'custom';
 sheetEl('preset').disabled=s.expression_sheet;
 for(const k of ['views','appearance','parts'])sheetEl(k).hidden=s.expression_sheet;
 for(const k of ['manual_width','manual_height','body_height','resolution_profile'])sheetEl(k).parentElement.hidden=k.startsWith('manual')?s.size.mode==='auto':s.size.mode==='manual';
 const refs=[...vm.secondarySet];
 for(let i=1;i<=3;i++){
  const field=sheetEl('role'+i).parentElement;
  field.hidden=!refs[i-1];
  $('label',field).textContent='Picture '+(i+1+Number(designer.use_layout_image))+' · '+(assetById(refs[i-1])?.name||'');
 }
 const rev=root.rev=(root.rev||0)+1;
 clearTimeout(root.timer);
 root.timer=setTimeout(async()=>{
  try{
   const info=await api('designer.preview',{designer,references:refs.length});
   if(!root.isConnected||rev!==root.rev)return;
   if(!root.closest('[data-reused]'))try{localStorage.setItem('telaHub.sheet',JSON.stringify(designer));}catch{}
   sheetEl('dims').textContent=info.width+' × '+info.height+' · '+(info.width*info.height/1e6).toFixed(2)+' MP';
   sheetEl('error').textContent='';
   sheetEl('preview').textContent=info.prompt+'\n'+sheetEl('note').value;
   const panels=info.semantic_layout.panels,box=sheetEl('map');
   box.replaceChildren();box.style.aspectRatio=info.width+'/'+info.height;
   const choose=k=>{
    root.active=k;
    for(const x of box.children)x.setAttribute('aria-pressed',String(x.dataset.view===k));
    sheetEl('view-title').textContent=sheetLabel(k);
    const input=sheetEl('view-text');
    if(document.activeElement!==input)input.value=root.prompts[k]||info.default_view_prompts[k]||'';
   };
   for(const p of panels){
    const b=document.createElement('button');b.type='button';b.dataset.view=p.id;
    b.textContent=sheetLabel(p.id);b.title=b.textContent;
    const [x,y,w,h]=p.rect.map(n=>100*n+'%');
    Object.assign(b.style,{left:x,top:y,width:w,height:h});
    b.onclick=()=>choose(p.id);box.append(b);
   }
   choose(panels.some(p=>p.id===root.active)?root.active:panels[0].id);
  }catch(e){if(root.isConnected&&rev===root.rev){sheetEl('error').textContent=e.message;sheetEl('map').replaceChildren();sheetEl('dims').textContent='';sheetEl('preview').textContent='';}}
 },180);
}
