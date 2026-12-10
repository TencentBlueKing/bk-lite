'use client';

import { Modal } from 'antd';
import { useRouter } from 'next/navigation';
import { useEffect, useRef } from 'react';
import { useTranslation } from '@/utils/i18n';

type Translate = (id: string) => string;

export function confirmLeave(dirty: boolean, leave: () => void, t?: Translate) {
  if (!dirty) { leave(); return; }
  Modal.confirm({ centered: true, zIndex: 1400,
    title: t?.('itsm.common.unsavedChangesTitle') || '放弃未保存的修改？',
    content: t?.('itsm.common.unsavedChangesDescription') || '离开后，本次修改不会保存。',
    okText: t?.('itsm.common.discardChanges') || '放弃修改',
    cancelText: t?.('itsm.common.continueEditing') || '继续编辑',
    onOk: leave });
}

export function usePageLeave(dirty: boolean) {
  const router = useRouter();
  const { t } = useTranslation();
  const confirmed = useRef(false);
  useEffect(() => {
    if (!dirty) {confirmed.current=false;return;}
    const beforeUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    const click = (event: MouseEvent) => {
      const link=(event.target as HTMLElement).closest?.('a[href]') as HTMLAnchorElement | null;
      if (!link || link.target==='_blank' || link.hasAttribute('download') || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0 || link.href===location.href) return;
      event.preventDefault();event.stopImmediatePropagation();
      confirmLeave(true,()=>{confirmed.current=true;window.removeEventListener('beforeunload',beforeUnload);const target = new URL(link.href);
        if (target.origin === location.origin) router.push(target.pathname + target.search + target.hash);
        else location.assign(link.href);}, t);
    };
    // 在历史导航提交前取消，避免 popstate 后回跳破坏 Next.js 路由状态。
    const navigation = (window as Window & { navigation?: EventTarget }).navigation;
    const back = (event: Event) => {
      const kind=(event as Event & { navigationType?: string }).navigationType;
      if (confirmed.current) {confirmed.current=false;return;}
      if ((kind==='traverse' || kind==='push') && event.cancelable) {
        if (!window.confirm(`${t('itsm.common.unsavedChangesTitle')} ${t('itsm.common.unsavedChangesDescription')}`)) event.preventDefault();
        else window.removeEventListener('beforeunload',beforeUnload);
      }
    };
    window.addEventListener('beforeunload', beforeUnload);
    navigation?.addEventListener('navigate',back);
    document.addEventListener('click',click,true);
    return () => {window.removeEventListener('beforeunload',beforeUnload);navigation?.removeEventListener('navigate',back);document.removeEventListener('click',click,true);};
  }, [dirty, router, t]);
  return (leave: () => void) => confirmLeave(dirty, () => {confirmed.current=dirty;leave();}, t);
}
