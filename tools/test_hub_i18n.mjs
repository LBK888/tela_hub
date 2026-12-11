import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const source=fs.readFileSync(new URL('./tela_hub/static/i18n.js',import.meta.url),'utf8');
const dictionary=JSON.parse(fs.readFileSync(new URL('./tela_hub/static/i18n-en.json',import.meta.url),'utf8'));
const saved=new Map(),context=vm.createContext({
 localStorage:{getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)},
 document:{documentElement:{},querySelectorAll:()=>[]},
 fetch:async()=>({ok:true,json:async()=>dictionary}),
});
vm.runInContext(source,context);
await vm.runInContext('I18N.init()',context);
assert.equal(vm.runInContext("I18N.t('關閉')",context),'關閉');
vm.runInContext("const states={queued:'排隊中'};I18N.registerMap(states);I18N.set('en')",context);
assert.equal(vm.runInContext('states.queued',context),'Queued');
assert.equal(vm.runInContext("I18N.tpl`<b>下載 ${'關閉'}${'建立任務'}</b>`",context),'<b>Download 關閉建立任務</b>');
assert.equal(vm.runInContext("I18N.t(' 已完成 ')",context),' Completed ');
assert.equal(vm.runInContext("I18N.t('<button aria-label=\"播放\">關閉</button>')",context),'<button aria-label="Play">Close</button>');
assert.equal(vm.runInContext("I18N.t('SAM3.1 自動偵測與追蹤（預設）')",context),'SAM3.1 detection & tracking (default)');
assert.equal(saved.get('telaHub.language'),'en');
assert.equal(context.document.documentElement.lang,'en');
vm.runInContext("I18N.set('zh-Hant')",context);
assert.equal(vm.runInContext('states.queued',context),'排隊中');
assert.equal(vm.runInContext("I18N.t('關閉')",context),'關閉');
// Private browsing and blocked storage still support an in-memory language choice.
vm.runInContext("localStorage.getItem=()=>{throw Error('blocked')};localStorage.setItem=()=>{throw Error('blocked')};I18N.set('en')",context);
assert.equal(vm.runInContext("I18N.t('關閉')",context),'Close');
