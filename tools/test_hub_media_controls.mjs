import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

// Exercise the shared viewer against fake Service responses, including deletion
// and delayed metadata. No browser, real media or user data is changed.
const listeners={},pending=[],deleted=[],errors=[];
const dialog={open:false,dataset:{},scrollTop:0,addEventListener:(name,fn)=>(listeners['dialog:'+name]??=[]).push(fn),
 close(){this.open=false;for(const fn of listeners['dialog:close']||[])fn();},scrollBy({top}){this.scrollTop+=top;}};
const nodes={'#dialog':dialog,'#dialog-body':{scrollTop:0},'#asset-search':{value:''}};
const assets=['a','b','c'].map(id=>({id,name:id+'.png',blob:id+'.png',category:'ref_pics',revision:7,description:'Prompt '+id}));
const context=vm.createContext({document:{addEventListener:(name,fn)=>(listeners[name]??=[]).push(fn)},
 I18N:{language:'en',t:s=>s},actions:{},nodes,assets,dialog,deleted,errors,pending,console,
 confirm:()=>true,innerHeight:800,
 $:s=>nodes[s]||null,
 $$:s=>s==='.asset-tile:not([hidden])'?assets.map(a=>({dataset:{key:a.id}})):[],
 esc:s=>String(s??''),tr:(_zh,en)=>en,opt:()=>'',btn:()=>'',taskCatalog:{},
 isVideo:()=>false,mediaURL:x=>'/media/result/'+x.id+'/output.'+x.ext,
 renderAssets:()=>{},filterAssets:()=>{},renderGallery:()=>{},
 assetById:id=>assets.find(a=>a.id===id),
 api:async(op,args)=>{if(op==='assets.usage')return [{id:'linked',name:'Linked',position:0,ext:'mp4'}];if(op==='assets.get')return assets.find(a=>a.id===args.id);if(op==='assets.delete'){deleted.push(args);return{};}throw Error(op);},
 error:e=>errors.push(e),busy:(_button,fn)=>{const p=fn();pending.push(p);return p;},
 showDialog:(name,html,preview)=>{dialog.open=true;dialog.name=name;dialog.html=html;dialog.dataset.preview=String(preview);},
});
vm.runInContext(`const vm={page:'assets',assets,gallery:[]};for(const key of ['assetSet','imageSet','secondarySet','sourceSet','voiceSet','firstSet','lastSet','canvasSet','maskSet'])vm[key]=new Set(['c']);const selectedMedia=new Set();`,context);
vm.runInContext(fs.readFileSync(new URL('./tela_hub/static/media.js',import.meta.url),'utf8'),context);

// Use the real click wrapper too: replacing it with a stub hid the bug where
// its loading label removed the image/video inside the clicked thumbnail.
const appSource=fs.readFileSync(new URL('./tela_hub/static/app.js',import.meta.url),'utf8');
vm.runInContext(appSource.slice(appSource.indexOf('async function busy('),appSource.indexOf('\nfunction title(')),context);
const realBusy=context.busy;
context.busy=(button,fn)=>{const promise=realBusy(button,fn);pending.push(promise);return promise;};
class MediaButton {
 constructor(child){this.childNodes=[child];this.dataset={id:'b'};this.disabled=false;this.attributes=new Map();}
 get textContent(){return '';}
 set textContent(value){this.childNodes=[];}
 getAttribute(name){return this.attributes.get(name)??null;}
 setAttribute(name,value){this.attributes.set(name,value);}
 removeAttribute(name){this.attributes.delete(name);}
 closest(){return null;}
}
for(const tagName of ['IMG','VIDEO']){
 const child={tagName},button=new MediaButton(child);
 let retainedDuringAction=false;
 await context.busy(button,async()=>{retainedDuringAction=button.childNodes[0]===child;await context.actions['asset-preview'](button);});
 dialog.close();
 assert.ok(retainedDuringAction,'Loading a preview must preserve the clicked '+tagName+' node');
 assert.equal(button.childNodes[0],child,'Closing a preview must leave its original thumbnail intact');
 assert.equal(button.disabled,false);
}

await vm.runInContext("openAssetViewer('b')",context);
assert.equal(dialog.name,'b.png');assert.match(dialog.html,/\/media\/asset\/b/);assert.match(dialog.html,/Prompt b/);
assert.match(dialog.html,/Related results/);assert.ok(dialog.html.includes('/media/result/linked/output.mp4'));
await vm.runInContext('moveViewer(1)',context);assert.equal(dialog.name,'c.png');
await vm.runInContext('moveViewer(1)',context);assert.equal(dialog.name,'c.png');
await vm.runInContext('deleteViewerItem()',context);
assert.equal(dialog.name,'b.png');assert.deepEqual(JSON.parse(JSON.stringify(deleted)),[{id:'c',revision:7}]);
assert.equal(vm.runInContext('vm.secondarySet.size',context),0);

function key(key,editing=false){let prevented=false;for(const fn of listeners.keydown)fn({key,repeat:false,target:{closest:()=>editing},preventDefault(){prevented=true;}});return prevented;}
assert.equal(key('ArrowLeft',true),false);assert.equal(dialog.name,'b.png');
assert.equal(key('ArrowUp'),true);assert.equal(dialog.scrollTop,-160);
assert.equal(key('ArrowRight'),true);await Promise.all(pending.splice(0));assert.equal(dialog.name,'b.png');
await vm.runInContext('deleteViewerItem()',context);assert.equal(dialog.name,'a.png');
await vm.runInContext('deleteViewerItem()',context);assert.equal(dialog.open,false);
assert.equal(key('Delete'),false);

// A slow previous item cannot overwrite a newer navigation result.
const responses=new Map();
context.api=(op,args)=>new Promise(resolve=>responses.set(args.id,resolve));
vm.runInContext("vm.page='gallery';vm.gallery=vm.galleryView=[{id:'x',name:'X',ext:'png'},{id:'y',name:'Y',ext:'png'}]",context);
const first=vm.runInContext("openResultViewer('x')",context);
const second=vm.runInContext('moveViewer(1)',context);
responses.get('y')({status:'succeeded',config:{kind:'image',images:[assets[0]||{id:'a',name:'a.png'}],asset_map:{voice:{id:'voice',category:'ref_voice',name:'v.wav'}},prompt:'Y prompt'}});await second;
responses.get('x')({status:'succeeded',config:{kind:'image',images:[],prompt:'X prompt'}});await first;
assert.equal(dialog.name,'Y');assert.match(dialog.html,/Y prompt/);assert.match(dialog.html,/Source assets/);assert.ok(dialog.html.includes('/media/asset/voice'));
nodes['#dialog video']={paused:true,play(){this.paused=false;return Promise.resolve();},pause(){this.paused=true;}};
assert.equal(key(' '),true);assert.equal(nodes['#dialog video'].paused,false);
assert.equal(key(' '),true);assert.equal(nodes['#dialog video'].paused,true);
context.showDialog('Editor','<textarea></textarea>');assert.equal(key('Delete'),false);
assert.equal(errors.length,0);
// Missing deferred modules produce one explicit startup error instead of
// rendering a partly functional UI with unregistered thumbnail handlers.
vm.runInContext(appSource.slice(appSource.indexOf('async function startUI('),appSource.indexOf('// Deferred modules must')),context);
let initCalls=0,copyObservers=0;
context.watchCopyBoxes=()=>copyObservers++;
context.init=async()=>initCalls++;
await assert.rejects(context.startUI(),/介面模組載入不完整/);
assert.equal(initCalls,0);assert.equal(copyObservers,0);
context.openStories=()=>{};
await context.startUI();assert.equal(initCalls,1);assert.equal(copyObservers,1);
console.log('Shared viewer navigation, keyboard, deletion and async race checks passed.');

// Switching an image must leave the open prompt editor intact.
const poseItem={id:'motion1',revision:5,status:'draft',position:0,
 config:{kind:'motion',images:[assets[1]],original_images:[assets[0]],pose_alignment:{frame:10}},
 pose_alignment:{status:'succeeded',applied:1,guide_id:'c',frame:10}};
const failedPose={id:'motion2',position:1,status:'draft',config:{kind:'motion',images:[assets[0]]},
 pose_alignment:{status:'failed',skeleton_failed:true,guide_id:'c',frame:10}};
const model=vm.runInContext('vm',context);
model.batch={id:'batch',jobs:[poseItem,failedPose]};
model.editJob=poseItem;
context.openPoseComparison('motion1');
assert.equal(dialog.html.match(/media\/asset/g).length,3);
assert.match(dialog.html,/Restore original/);
assert.match(dialog.html,/1 \/ 2/);
assert.equal(context.poseFailed(poseItem),false);
assert.equal(context.poseFailed(failedPose),true);
assert.match(context.posePanel(failedPose),/Insufficient skeleton/);
assert.doesNotMatch(context.posePanel(failedPose),/pose-switch/);
const section={isConnected:true,classList:{contains:n=>n==='pose-editor'}};
nodes['#edit-prompt']={value:'unsaved edits'};
context.api=async(op,args)=>{
 assert.equal(op,'jobs.pose_image');
 assert.deepEqual({...args},{id:'motion1',revision:5,choice:'original'});
 return {...poseItem,revision:6,config:{...poseItem.config,pose_alignment:null,images:[assets[0]],aligned_images:[assets[1]]}};
};
context.refreshDraft=async()=>{model.batch.jobs[0]=model.editJob;};
await context.actions['pose-switch']({dataset:{id:'motion1',revision:'5',choice:'original'},closest:()=>section});
assert.equal(model.editJob.revision,6);
assert.equal(nodes['#edit-prompt'].value,'unsaved edits');
assert.match(section.outerHTML,/Use aligned image/);
assert.match(section.outerHTML,/Original · Active/);
console.log('Pose comparison, failure labels and editor image switch passed.');

context.taskCatalog.motion={story_routes:[]};
context.hasVlm=()=>true;context.machineOptions=()=>'';
context.awaitingAutoApply=context.enhancing=()=>false;
nodes['#pose-method']={value:'ideogram'};
nodes['#pose-enhance']={};
failedPose.revision=3;
context.actions['pose-failed']();
assert.deepEqual({...model.poseRequest.revisions},{motion2:3});
assert.equal(nodes['#pose-method'].value,'outline');
console.log('Failed-only selection and outline recommendation passed.');

// A gallery result may point to a removed pose image and a task-only guide.
// Keep the settings and guide, without importing other gallery selections.
{
 const source={id:'guide',name:'guide.mp4',task_only:true,category:'ref_vids'};
 const image={id:'lost',name:'aligned.png'};
 const job={id:'one',config:{kind:'motion',images:[image],source,seed:12,prompt:'Keep me'}};
 const state={page:'compose',assets:[image],imageSet:new Set(['sibling']),sourceSet:new Set()};
 for(const role of ['secondary','voice','first','last','canvas','mask'])state[role+'Set']=new Set();
 const files=new Map();
 let restored;
 const ctx=vm.createContext({vm:state,taskFiles:files,window:{scrollTo(){}},
  taskForm:()=>({roles:{image:{},source:{}}}),taskField:()=>false,
  clearComposeSelection:()=>state.imageSet.clear(),
  renderCompose:data=>restored=data,
  api:async(op,{id})=>{
   assert.equal(op,'assets.read');
   if(id===image.id)throw Error('deleted');
   return source;
  }});
 vm.runInContext(appSource.slice(appSource.indexOf('function pickSet('),appSource.indexOf('const composePreferences')),ctx);
 vm.runInContext(appSource.slice(appSource.indexOf('async function reuseCompose('),appSource.indexOf('function fillReuse(')),ctx);
 await ctx.reuseCompose({batch:{jobs:[job],machine:'local'},job,fromGallery:true});
 assert.deepEqual([...restored.missing],[image.name]);
 assert.equal(restored.job.config.prompt,'Keep me');
 assert.equal(restored.job.config.seed,12);
 assert.equal(state.imageSet.size,0);
 assert.deepEqual([...state.sourceSet],['guide']);
 assert.equal(files.get('source').get('guide'),source);
 console.log('Gallery reuse with a missing image and a temporary guide passed.');
}

// Use the actual compose serializer so imported prompts cannot be shadowed by
// the editor or lose their shared references when changing the output mode.
{
 const state={kind:'multi_reference',imageSet:new Set(['person-a','person-b']),sourceSet:new Set(),voiceSet:new Set(),
  promptBatch:{index:1,rows:['One','Two','Three'].map((positive,i)=>({positive,seconds:4+i})),chain:false}};
 const inputs={'#task-machine':{value:'local'},'#task-name':{value:'Test'},'#native-prompt':{value:'Edited two'},
  '#native-options':{value:'{}'},'#native-seconds':{value:'5'},'#pack-voice':{checked:true}};
 const ctx=vm.createContext({vm:state,$:key=>inputs[key]||null,taskForm:()=>({roles:{image:{categories:['ref_char'],min:0,max:16}}}),
  assetById:()=>({category:'ref_char'}),taskField:()=>false,syncExtraSettings:()=>{},loraRows:()=>[],tr:(zh,en)=>en});
 const run=(start,end)=>vm.runInContext(appSource.slice(appSource.indexOf('function '+start+'('),appSource.indexOf('function '+end+'(')),ctx);
 run('applyPromptBatch','switchTask');
 run('composeRequest','sharedModelSettings');
 const req=ctx.composeRequest();
 assert.deepEqual([...req.images],['person-a','person-b']);
 assert.deepEqual([...req.prompts],['One','Edited two','Three']);
 assert.equal(req.prompt,undefined);
 assert.equal(req.seconds,5);
 assert.equal(req.prompt_seconds,undefined);
 state.kind='native_long_video';state.promptBatch.chain=true;
 inputs['#latent-chain']={value:'on'};inputs['#initial-latent']={value:''};
 const chain=ctx.composeRequest();
 assert.deepEqual([...chain.prompt_seconds],[4,5,6]);
 assert.deepEqual([...chain.images],[...req.images]);
 assert.equal(chain.seconds,undefined);
 assert.equal(chain.options.latent_chain,true);
 inputs['#native-prompt'].value=' ';
 assert.throws(()=>ctx.composeRequest(),/Check prompt and duration/);
 console.log('Shared cast and ordered prompt import passed.');
}

// Switch tasks using the same role sets that feed composeRequest.
{
 const roles=['image','secondary','source','voice','first','last','canvas','mask'];
 const state={kind:'motion',carried:[]};
 for(const role of roles)state[role+'Set']=new Set();
 const source=max=>({categories:['ref_vids'],max});
 const image={categories:['ref_pics'],max:16};
 const task=(roles,prompt_template)=>({form:{roles},prompt_template});
 const catalog={motion:task({image,source:source(16)}),dub:task({source:source(10000)},'Foley'),
  extend:task({source:source(1)},'Extend'),text:task({},'Text'),upscale:task({image,source:source(10000)})};
 let editor;
 const ctx=vm.createContext({vm:state,taskCatalog:catalog,
  taskForm:()=>catalog[state.kind].form,taskField:()=>false,
  selectedInputs:()=>roles.map(role=>[role,role,[...state[role+'Set']]]),
  assetById:id=>({category:id==='photo'?'ref_pics':'ref_vids'}),
  $:s=>s==='#native-prompt'?editor:null,saveComposePreferences:()=>{},
  renderCompose:()=>{
   const value=catalog[state.kind].prompt_template;
   editor=value?{value:state.customPrompt??value,defaultValue:value}:null;
  }});
 const run=(start,end)=>vm.runInContext(appSource.slice(appSource.indexOf(start),appSource.indexOf(end)),ctx);
 run('function pickSet(','const composePreferences');
 run('function rememberInputs(','function renderCompose(');
 state.imageSet.add('photo');state.sourceSet.add('a');state.sourceSet.add('b');
 ctx.switchTask('dub');
 assert.deepEqual([...state.sourceSet],['a','b']);
 assert.equal(state.imageSet.size,0);
 ctx.switchTask('extend');
 assert.equal(editor.value,'Extend');
 assert.deepEqual([...state.sourceSet],['a']);
 assert.equal(state.carried.filter(x=>!x.role).length,2);
 editor.value='User text';ctx.switchTask('upscale');
 assert.deepEqual([...state.imageSet],['photo']);
 assert.deepEqual([...state.sourceSet],['a','b']);
 ctx.switchTask('text');
 assert.equal(editor.value,'User text');
 assert.equal(state.carried.every(x=>!x.role),true);
 ctx.switchTask('extend');
 state.sourceSet.delete('a');ctx.rememberInputs();ctx.assignInputs(true);
 assert.deepEqual([...state.sourceSet],['b']);
 ctx.switchTask('dub');
 assert.equal(editor.value,'User text');
 assert.deepEqual([...state.sourceSet],['b']);
 console.log('Task switching, inactive inputs, capacity and edited prompts passed.');
}

{
 const rect=(top,bottom)=>({getBoundingClientRect:()=>({top,bottom})});
 const list={...rect(80,1800),contains:()=>true},panel={...rect(280,930),scrollTop:0,previousElementSibling:list,style:{}};
 let row=rect(820,940),wide=true;
 const ctx=vm.createContext({matchMedia:()=>({matches:wide}),
  $:key=>key==='#job-preview'?panel:key.startsWith('.job-row')?row:rect(400,800)});
 vm.runInContext(appSource.slice(appSource.indexOf('function alignJobPreview('),appSource.indexOf("window.addEventListener('resize',alignJobPreview)")),ctx);
 ctx.alignJobPreview();assert.equal(panel.style.marginTop,'340px');
 row=rect(180,300);ctx.alignJobPreview();assert.equal(panel.style.marginTop,'0px');
 row=rect(820,940);wide=false;ctx.alignJobPreview();assert.equal(panel.style.marginTop,'0px');
 console.log('Output bottom alignment, upper clamp and narrow layout passed.');
}

{
 const studio=fs.readFileSync(new URL('./tela_hub/static/studio.js',import.meta.url),'utf8');
 const ctx=vm.createContext({I18N:{locale:()=>'zh-TW'}});
 vm.runInContext(studio.slice(studio.indexOf('function galleryComparator('),studio.indexOf('function ratingButton(')),ctx);
 let n=0;
 for(const expected of [3,4,5,1,2,3]){
  n=ctx.nextRating(n);assert.equal(n,expected);
 }
 const items=[0,4,1,5].map((rating,updated)=>({notes:{rating},updated}));
 const sorted=mode=>[...items].sort(ctx.galleryComparator(mode)).map(x=>x.notes.rating);
 assert.deepEqual(sorted('rating-asc'),[1,4,5,0]);
 assert.deepEqual(sorted('rating-desc'),[5,4,1,0]);
 console.log('Gallery rating cycle and unrated-last sorting passed.');
}
