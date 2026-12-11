'use strict';
// Translate only developer-owned static text. Interpolated user data is opaque.
const I18N = (() => {
  const storageKey = 'telaHub.language', maps = [], cache = new Map();
  let language = 'zh-Hant', dictionary = {}, pattern;
  try { if (localStorage.getItem(storageKey) === 'en') language = 'en'; } catch (_) {}
  const locale = () => language === 'en' ? 'en-US' : 'zh-TW';
  function t(value) {
    if (language !== 'en' || typeof value !== 'string' || !pattern) return value;
    if (cache.has(value)) return cache.get(value);
    const trimmed = value.trim();
    const translated = Object.hasOwn(dictionary, trimmed)
      ? value.replace(trimmed, () => dictionary[trimmed])
      : value.replace(pattern, key => dictionary[key]);
    cache.set(value, translated);
    return translated;
  }
  function tpl(strings, ...values) {
    return strings.reduce((out, part, i) => {
      let text=t(part);
      if(language==='en' && i && Number(values[i-1])===1){
        const singular={'groups':'group','items':'item','images':'image','sources':'source','audio tracks':'audio track','output tasks':'output task','drafts':'draft','shots':'shot','segments':'segment'};
        text=text.replace(/^(\s*)(groups|items|images|sources|audio tracks|output tasks|drafts|shots|segments)\b/,(_,space,unit)=>space+singular[unit]);
      }
      return out + (i ? values[i - 1] : '') + text;
    }, '');
  }
  function registerMap(map) {
    maps.push([map, {...map}]);
    for (const key of Object.keys(map)) map[key] = t(map[key]);
  }
  function shell() {
    document.documentElement.lang = language;
    document.querySelectorAll('[data-i18n]').forEach(el => el.textContent = t(el.dataset.i18n));
    document.querySelectorAll('[data-i18n-aria-label]').forEach(el => el.setAttribute('aria-label', t(el.dataset.i18nAriaLabel)));
    document.querySelectorAll('[data-language]').forEach(el => {
      const active = el.dataset.language === language;
      el.classList.toggle('active', active);
      el.setAttribute('aria-pressed', String(active));
    });
  }
  function set(next) {
    if (!['zh-Hant', 'en'].includes(next)) throw Error('Unknown language');
    language = next;
    cache.clear();
    try { localStorage.setItem(storageKey, language); } catch (_) {}
    for (const [map, raw] of maps) for (const key of Object.keys(raw)) map[key] = t(raw[key]);
    shell();
  }
  async function init() {
    const response = await fetch('/i18n-en.json');
    if (!response.ok) throw Error('Unable to load UI translations');
    dictionary = await response.json();
    const escape = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    pattern = new RegExp(Object.keys(dictionary).sort((a,b) => b.length-a.length).map(escape).join('|'), 'g');
    set(language);
  }
  return {init, t, tpl, registerMap, set, shell, locale, get language() { return language; }};
})();
