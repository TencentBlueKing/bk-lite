import { normalizeLocale } from '@/utils/userPreferences';

export const htmlLangFromLocale = (locale?: string | null): 'en' | 'zh-Hans' =>
  normalizeLocale(locale);

export const HTML_LANG_BOOTSTRAP_SCRIPT = `(()=>{let l='en';try{const q=new URLSearchParams(location.search).get('locale');const s=q||localStorage.getItem('locale')||navigator.language;const n=String(s||'').trim().toLowerCase();l=n.startsWith('zh')?'zh-Hans':'en'}catch{}document.documentElement.lang=l})();`;
