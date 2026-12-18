'use client';

import { AppstoreOutlined, ArrowDownOutlined, ArrowUpOutlined, BellOutlined, CaretRightOutlined, CheckCircleOutlined, ClockCircleOutlined, CloseOutlined, DeleteOutlined, EditOutlined, FileTextOutlined, HolderOutlined, PlusOutlined, ReloadOutlined, SearchOutlined, SettingOutlined, StarOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { getItsmInlineError, showItsmError, useItsmErrorText } from '@/app/itsm/components/error-feedback';
import { Alert, App, Button, Empty, Input, Select, Tooltip } from 'antd';
import Link from 'next/link';
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import type { PortalData } from '../types';
import { groupPortalRows } from './portal-row';
import type { PortalDashboard, PortalLayout, WidgetType } from './workbench-types';
import { useUserInfoContext } from '@/context/userInfo';
import { useTranslation } from '@/utils/i18n';
import { PortalStatsGrid, QuickEntries, ServiceBrowser, ServiceListRows, TicketRows, TrendChart } from './workbench-widgets';
import './portal.css';

const RECENT_SEARCH_LIMIT = 8;

function recentSearchKey(userId: string, scopeKey: string) {
  return `itsm-portal-recent-searches:${userId}:${scopeKey}`;
}

function readRecentSearches(key: string) {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || '[]') as unknown;
    return Array.isArray(raw) ? raw.filter((item): item is string => typeof item === 'string' && item.trim().length > 0).slice(0, RECENT_SEARCH_LIMIT) : [];
  } catch {
    return [];
  }
}

function rememberSearch(key: string, keyword: string) {
  const current = readRecentSearches(key);
  if (current.includes(keyword) || current.length >= RECENT_SEARCH_LIMIT) return current;
  const next = [...current, keyword];
  localStorage.setItem(key, JSON.stringify(next));
  return next;
}

function forgetSearch(key: string, keyword: string) {
  const next = readRecentSearches(key).filter(item => item !== keyword);
  if (next.length) localStorage.setItem(key, JSON.stringify(next));
  else localStorage.removeItem(key);
  return next;
}

function PortalAnnouncement({ item }: { item: PortalDashboard['announcements'][number] }) {
  const [expanded, setExpanded] = useState(true);
  return (
    <details className="portal-announce" open={expanded} onToggle={(event) => {
      const next = event.currentTarget.open;
      setExpanded((current) => (current === next ? current : next));
    }}>
      <summary><CaretRightOutlined className="portal-announce-arrow" aria-hidden /><span className="portal-name truncate">{item.title}</span><time className="portal-meta shrink-0 tabular-nums">{item.created_at.slice(0, 10)}</time></summary>
      <p className="portal-desc portal-announce-body mb-0 whitespace-pre-wrap break-words">{item.content}</p>
    </details>
  );
}

const bone = 'animate-neutral-pulse motion-reduce:animate-none bg-[var(--color-fill-2)]';
const heroBone = 'portal-hero-bone animate-neutral-pulse motion-reduce:animate-none';
const titleIcons: Record<WidgetType, ReactNode> = { stats: <AppstoreOutlined />, services: <AppstoreOutlined />, todo: <ClockCircleOutlined />, tickets: <FileTextOutlined />, trend: <CheckCircleOutlined />, announcements: <BellOutlined />, quick: <ThunderboltOutlined />, recents: <ClockCircleOutlined />, favorites: <StarOutlined /> };
const widgetNameKeys: Record<WidgetType, string> = {
  stats: 'itsm.portalWidget.stats', services: 'itsm.portalWidget.services', todo: 'itsm.portalWidget.todo',
  tickets: 'itsm.portalWidget.tickets', trend: 'itsm.portalWidget.trend', announcements: 'itsm.portalWidget.announcements',
  quick: 'itsm.portalWidget.quick', recents: 'itsm.portalWidget.recents', favorites: 'itsm.portalWidget.favorites',
};

function Bone({ className, hero = false }: { className: string; hero?: boolean }) {
  return <div className={`${hero ? heroBone : bone} ${className}`} />;
}

function PortalHeroArt() {
  return <img className="portal-hero-art" src="/assets/itsm/portal-hero-laptop.png" alt="" />;
}

function PortalWidgetSkeleton({ kind }: { kind: 'rows' | 'tiles' }) {
  return <section className="portal-card portal-widget col-span-12 flex min-w-0 flex-col gap-3 overflow-hidden p-4 lg:col-span-6">
    <div className="portal-head flex h-8 shrink-0 items-center justify-between gap-3">
      <div className="portal-card-title flex min-w-0 items-center">
        <Bone className="portal-title-icon size-4 rounded-sm" />
        <Bone className="h-6 w-20 rounded-md" />
      </div>
      <Bone className="h-5 w-14 rounded-md" />
    </div>
    <div className="portal-body flex min-h-0 flex-1 flex-col">
      {kind === 'rows' ? <div className="flex min-h-0 flex-col">
        {Array.from({ length: 3 }, (_, index) => <div key={index} className="portal-row flex min-w-0 flex-col gap-1">
          <div className="flex items-center gap-3">
            <Bone className="h-5 min-w-0 flex-1 rounded-md" />
            <Bone className="h-[22px] w-12 shrink-0 rounded" />
          </div>
          <div className="flex items-center gap-2">
            <Bone className="h-4 w-24 rounded-md" />
            <Bone className="h-[18px] w-14 rounded" />
            <Bone className="size-3.5 rounded-full" />
            <Bone className="h-4 w-16 rounded-md" />
          </div>
        </div>)}
      </div> : <div className="portal-quick-grid">
        {Array.from({ length: 4 }, (_, index) => <div key={index} className="portal-tile portal-quick">
          <Bone className="size-9 shrink-0 rounded-[10px]" />
          <div className="min-w-0 flex-1">
            <Bone className="h-5 w-2/3 rounded-md" />
            <Bone className="mt-0.5 h-5 w-4/5 rounded-md" />
          </div>
          <Bone className="size-6 shrink-0 rounded-md" />
        </div>)}
      </div>}
    </div>
  </section>;
}

function PortalSkeleton({ label }: { label: string }) {
  return <div role="status" aria-busy="true" aria-label={label} className="itsm-portal is-blue flex flex-col gap-4">
    <div aria-hidden="true" className="portal-hero">
      <div className="portal-hero-copy min-w-0">
        <Bone hero className="h-[34px] w-36 rounded-md" />
        <Bone hero className="mt-3 h-[22px] w-64 max-w-full rounded-md" />
        <Bone hero className="portal-search-bar" />
        <div className="portal-recent-searches">
          <Bone hero className="h-[22px] w-14 rounded-md" />
          <Bone hero className="h-[26px] w-20 rounded-full" />
          <Bone hero className="h-[26px] w-20 rounded-full" />
        </div>
      </div>
    </div>
    <div aria-hidden="true" className="grid grid-cols-2 gap-4 md:grid-cols-4">
      {Array.from({ length: 4 }, (_, index) => <div key={index} className="portal-card portal-stat flex min-h-[80px] items-center gap-3 px-4">
        <Bone className="portal-glyph rounded-[10px]" />
        <div className="min-w-0">
          <Bone className="h-[18px] w-16 rounded-md" />
          <Bone className="mt-1.5 h-8 w-10 rounded-md" />
        </div>
      </div>)}
    </div>
    <div aria-hidden="true" className="portal-grid flex flex-col gap-4">
      <div className="portal-row-line">
        <PortalWidgetSkeleton kind="rows" />
        <PortalWidgetSkeleton kind="tiles" />
      </div>
      <div className="portal-row-line">
        <PortalWidgetSkeleton kind="rows" />
        <PortalWidgetSkeleton kind="tiles" />
      </div>
    </div>
  </div>;
}

export default function PortalPage() {
  const errorText = useItsmErrorText();
  const api = useItsmApi();
  const { t } = useTranslation();
  const { userId, scopeKey } = useUserInfoContext();
  const recentSearchStorageKey = recentSearchKey(userId, scopeKey);
  const widgetName = (type: WidgetType) => t(widgetNameKeys[type]);
  const { message } = App.useApp();
  const fail = (error: unknown) => showItsmError(error, errorText('itsm.common.operationFailed', '操作失败，请重试'), message.error);
  const [portal, setPortal] = useState<PortalData>();
  const [layout, setLayout] = useState<PortalLayout>();
  const [dashboard, setDashboard] = useState<PortalDashboard>();
  const [draft, setDraft] = useState<PortalLayout>();
  const [search, setSearch] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [recentSearches, setRecentSearches] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [titleError, setTitleError] = useState('');
  const [favoriteBusy, setFavoriteBusy] = useState<number>();
  const [dragged, setDragged] = useState<number>();
  const [dropIndex, setDropIndex] = useState<number>();
  const [serviceFilterSlot, setServiceFilterSlot] = useState<HTMLDivElement | null>(null);
  const [servicePromptSlot, setServicePromptSlot] = useState<HTMLDivElement | null>(null);
  const load = useCallback(async (manual = false) => {
    setError('');
    if (manual) setRefreshing(true);
    const started = Date.now();
    try {
      const [p, l, d] = await Promise.all([api.portal(), api.portalLayout(), api.portalDashboard()]);
      setPortal(p as PortalData); setLayout(l as PortalLayout); setDashboard(d as PortalDashboard);
    } catch (reason) { setError(getItsmInlineError(reason, errorText('itsm.ticket.loadFailed', '加载失败')) || ''); }
    finally {
      if (manual) {
        const wait = 500 - (Date.now() - started);
        if (wait > 0) await new Promise(resolve => setTimeout(resolve, wait));
        setRefreshing(false);
      }
    }
  }, [api.portal, api.portalLayout, api.portalDashboard]);
  useEffect(() => { if (api.ready) void load(); }, [api.ready, load]);
  useEffect(() => { setRecentSearches(readRecentSearches(recentSearchStorageKey)); }, [recentSearchStorageKey]);
  const favorite = async (id: number) => {
    if (favoriteBusy !== undefined) return;
    setFavoriteBusy(id);
    try { await api.toggleFavorite(id); setPortal(await api.portal() as PortalData); } catch (reason) { fail(reason); } finally { setFavoriteBusy(undefined); }
  };
  const save = async () => {
    if (!draft?.title.trim()) { setTitleError(t('itsm.portalPage.titleRequired')); return; }
    setTitleError('');
    setBusy(true);
    try { setLayout(await api.savePortalLayout(draft) as PortalLayout); setDraft(undefined); message.success(t('itsm.portalPage.layoutPublished')); } catch (reason) { fail(reason); } finally { setBusy(false); }
  };
  const move = (from: number, to: number) => {
    if (!draft || to < 0 || to >= draft.widgets.length) return;
    const widgets = [...draft.widgets]; const [item] = widgets.splice(from, 1); widgets.splice(to, 0, item); setDraft({ ...draft, widgets });
  };
  const upload = (file?: File) => {
    if (!file || !draft) return;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 1024 * 1024) { message.warning(t('itsm.portalPage.imageValidation')); return; }
    const reader = new FileReader();
    reader.onload = () => setDraft(value => value ? { ...value, background: String(reader.result) } : value);
    reader.onerror = () => message.error(t('itsm.portalPage.imageReadFailed'));
    reader.readAsDataURL(file);
  };
  if (error) return <div className="itsm-portal is-plain"><Alert type="error" message={error} action={<Button onClick={() => void load()}>{t('itsm.common.retry')}</Button>} /></div>;
  if (!portal || !layout || !dashboard) return <PortalSkeleton label={t('itsm.portalPage.loading')} />;
  const current = draft || layout;
  const isImage = current.background.startsWith('data:image/');
  const canvas = isImage ? 'is-image' : current.background === 'blue' || current.background === 'violet' || current.background === 'mint' ? `is-${current.background}` : 'is-plain';
  const widget = (type: WidgetType, half: boolean) => {
    switch (type) {
      case 'services': return <ServiceBrowser portal={portal} search={appliedSearch} onFavorite={favorite} pending={favoriteBusy} filterSlot={serviceFilterSlot} promptSlot={servicePromptSlot} hideInlineFilter compact={half} tiles />;
      case 'quick': return <QuickEntries portal={portal} items={(portal.hots.length ? portal.hots : portal.services).slice(0, 6)} onFavorite={favorite} pending={favoriteBusy} expand />;
      case 'recents': return <ServiceListRows variant="memory" empty={t('itsm.quickSubmit.emptyRecents')} portal={portal} items={portal.recents} onFavorite={favorite} pending={favoriteBusy} />;
      case 'favorites': return <ServiceListRows variant="memory" empty={t('itsm.quickSubmit.emptyFavorites')} portal={portal} items={portal.favorites} onFavorite={favorite} pending={favoriteBusy} />;
      case 'todo': case 'tickets': return <TicketRows items={dashboard[type]} allowed={dashboard.can_view_tickets} />;
      case 'trend': return <TrendChart data={dashboard.trend} />;
      case 'announcements': return dashboard.announcements.length ? <div className="portal-announce-list">{dashboard.announcements.map(item => <PortalAnnouncement key={item.id} item={item} />)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('itsm.portalWidget.emptyAnnouncements')} />;
      case 'stats': return <PortalStatsGrid stats={dashboard.stats} half={half} />;
    }
  };
  // 搜索始终显示服务结果，不依赖管理员是否配置了目录组件。
  const visibleWidgets = appliedSearch ? [{ type: 'services' as const, width: 12 as const }] : current.widgets;
  const submitSearch = (keyword = search) => {
    const value = keyword.trim();
    setSearch(value);
    setAppliedSearch(value);
    if (value) setRecentSearches(rememberSearch(recentSearchStorageKey, value));
  };
  return <div className={`itsm-portal ${canvas} flex flex-col gap-4`} style={isImage ? { ['--portal-image' as string]: `url("${current.background}")` } : undefined}>
    <section className="portal-hero">
      <PortalHeroArt />
      <div className="portal-hero-copy min-w-0">
        <div className={`portal-hero-actions${draft ? ' is-draft' : ''}`}>
          {!draft && <Tooltip title={t('itsm.portalPage.reload')}><Button aria-label={t('itsm.portalPage.reload')} aria-busy={refreshing} loading={refreshing} icon={<ReloadOutlined />} onClick={() => void load(true)} /></Tooltip>}
          {portal.can_manage && !draft && <><Button className="portal-hero-edit" icon={<EditOutlined aria-hidden="true" />} onClick={() => { setSearch(''); setAppliedSearch(''); setDraft(structuredClone(layout)); }}>{t('itsm.portalPage.arrange')}</Button><Link href="/itsp/portal/services"><Button icon={<SettingOutlined aria-hidden="true" />}>{t('itsm.portalPage.manageServices')}</Button></Link></>}
          {draft && <><Button disabled={busy} onClick={() => setDraft(undefined)}>{t('itsm.portalPage.cancelEdit')}</Button><Button type="primary" loading={busy} onClick={() => void save()}>{t('itsm.portalPage.publishLayout')}</Button></>}
        </div>
        <div className="portal-hero-lead min-w-0">
          <h1 className="portal-hero-title text-pretty">{current.title}</h1>
          <p className="portal-hero-desc line-clamp-2">{current.subtitle}</p>
        </div>
        <div className="portal-search-bar">
          <Input variant="borderless" aria-label={t('itsm.portalPage.searchServices')} name="service-search" autoComplete="off" className="portal-search" prefix={<SearchOutlined />} placeholder={t('itsm.portalPage.searchPlaceholder')} allowClear value={search} onChange={event => { const value = event.target.value; setSearch(value); if (!value.trim()) setAppliedSearch(''); }} onPressEnter={event => submitSearch(event.currentTarget.value)} />
          <Button type="primary" autoInsertSpace={false} className="portal-search-submit" onClick={() => submitSearch()}>{t('itsm.portalPage.search')}</Button>
        </div>
        {recentSearches.length > 0 && <div className="portal-recent-searches">
          <span className="portal-recent-label">{t('itsm.portalPage.recentSearches')}</span>
          <div className="portal-recent-list">
            {recentSearches.map(item => <span key={item} className="portal-recent-item">
              <button type="button" className={`portal-recent-search${item === appliedSearch ? ' is-active' : ''}`} aria-label={item} onClick={() => submitSearch(item)}><ClockCircleOutlined aria-hidden /><span>{item}</span></button>
              <button type="button" className="portal-recent-clear" aria-label={t('itsm.portalPage.clearRecent', undefined, { item })} onClick={() => setRecentSearches(forgetSearch(recentSearchStorageKey, item))}><CloseOutlined /></button>
            </span>)}
          </div>
        </div>}
      </div>
    </section>
    {draft && <section aria-label={t('itsm.portalPage.configuration')} className="portal-card p-5">
      <p className="portal-desc mb-4">{t('itsm.portalPage.layoutInstructions')}</p>
      <div className="grid gap-4 md:grid-cols-3">
        <label className="portal-desc flex flex-col gap-2"><span><span className="mr-1 text-[var(--color-fail)]" aria-hidden="true">*</span>{t('itsm.portalPage.title')}</span><Input aria-label={t('itsm.portalPage.title')} status={titleError ? 'error' : undefined} maxLength={60} value={draft.title} onChange={event => { setTitleError(''); setDraft({ ...draft, title: event.target.value }); }} />{titleError && <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{titleError}</p>}</label>
        <label className="portal-desc flex flex-col gap-2">{t('itsm.portalPage.welcomeText')}<Input aria-label={t('itsm.portalPage.welcomeText')} maxLength={160} value={draft.subtitle} onChange={event => setDraft({ ...draft, subtitle: event.target.value })} /></label>
        <div className="flex min-w-0 flex-col gap-2"><span className="portal-desc">{t('itsm.portalPage.background')}</span><div className="flex gap-2"><Select aria-label={t('itsm.portalPage.backgroundStyle')} className="min-w-0 flex-1" value={isImage ? 'custom' : draft.background} options={[{ value: '', label: t('itsm.portalPage.noBackground') }, { value: 'blue', label: t('itsm.portalPage.blueBackground') }, { value: 'violet', label: t('itsm.portalPage.violetBackground') }, { value: 'mint', label: t('itsm.portalPage.mintBackground') }, ...(isImage ? [{ value: 'custom', label: t('itsm.portalPage.customImage') }] : [])]} onChange={value => setDraft({ ...draft, background: value === 'custom' ? draft.background : value })} /><label className="portal-name flex shrink-0 cursor-pointer items-center rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-3 focus-within:ring-2 focus-within:ring-[var(--color-primary)]">{t('itsm.portalPage.uploadImage')}<input aria-label={t('itsm.portalPage.uploadBackground')} type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" onChange={event => { upload(event.target.files?.[0]); event.target.value = ''; }} /></label></div><span className="portal-meta">{t('itsm.portalPage.imageFormatLimit')}</span></div>
      </div>
      <div className="mt-4 flex flex-wrap gap-2">{(Object.keys(widgetNameKeys) as WidgetType[]).filter(type => !draft.widgets.some(item => item.type === type)).map(type => <Button key={type} size="small" icon={<PlusOutlined />} onClick={() => setDraft({ ...draft, widgets: [...draft.widgets, { type, width: 6 }] })}>{widgetName(type)}</Button>)}</div>
    </section>}
    <div className={`portal-grid flex flex-col gap-4${refreshing ? ' is-refreshing' : ''}`} aria-busy={refreshing}>
      {refreshing && <div className="portal-refresh-mask" role="status" aria-label={t('itsm.portalPage.refreshing')}><span className="portal-refresh-spin" /></div>}
      {groupPortalRows(visibleWidgets.map((item, index) => ({ ...item, index }))).map(row => <div key={row.map(item => item.type).join('-')} className="portal-row-line">
      {row.map(item => {
        const index = item.index;
        const half = item.width === 6;
        const name = widgetName(item.type);
        const layoutOps = draft && !appliedSearch ? <div className="portal-layout-ops"><Tooltip title={t('itsm.portalPage.dragWidget', undefined, { name })}><button type="button" aria-label={t('itsm.portalPage.dragWidget', undefined, { name })} draggable className="portal-layout-handle" onDragStart={event => { event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', item.type); setDragged(index); }} onDragEnd={() => { setDragged(undefined); setDropIndex(undefined); }}><HolderOutlined aria-hidden /></button></Tooltip><div className="portal-layout-bar"><Select aria-label={t('itsm.portalPage.widgetWidth', undefined, { name })} size="small" className="portal-layout-width" popupMatchSelectWidth={false} value={item.width} options={[{ value: 6, label: t('itsm.portalPage.halfWidth') }, { value: 12, label: t('itsm.portalPage.fullRow') }]} onChange={width => { const next = Number(width) === 12 ? 12 : 6; setDraft({ ...draft, widgets: draft.widgets.map((w, i) => i === index ? { ...w, width: next } : w) }); }} /><span className="portal-layout-rule" aria-hidden /><Tooltip title={t('itsm.portalPage.moveWidgetUp', undefined, { name })}><span className="inline-flex"><Button type="text" aria-label={t('itsm.portalPage.moveWidgetUp', undefined, { name })} disabled={index === 0} icon={<ArrowUpOutlined />} onClick={() => move(index, index - 1)} /></span></Tooltip><Tooltip title={t('itsm.portalPage.moveWidgetDown', undefined, { name })}><span className="inline-flex"><Button type="text" aria-label={t('itsm.portalPage.moveWidgetDown', undefined, { name })} disabled={index === draft.widgets.length - 1} icon={<ArrowDownOutlined />} onClick={() => move(index, index + 1)} /></span></Tooltip><Tooltip title={t('itsm.portalPage.removeWidget', undefined, { name })}><span className="inline-flex"><Button type="text" className="is-remove" aria-label={t('itsm.portalPage.removeWidget', undefined, { name })} icon={<DeleteOutlined />} onClick={() => setDraft({ ...draft, widgets: draft.widgets.filter((_, i) => i !== index) })} /></span></Tooltip></div></div> : null;
        const dropMark = dropIndex === index && dragged !== index ? 'outline outline-2 outline-[var(--color-primary)]' : '';
        if (item.type === 'stats') return <section key={item.type} onDragOver={event => { if (draft && dragged !== undefined) { event.preventDefault(); setDropIndex(index); } }} onDrop={event => { event.preventDefault(); if (dragged !== undefined) move(dragged, index); setDragged(undefined); setDropIndex(undefined); }} className={`portal-stats col-span-12 min-h-0 min-w-0 ${half ? 'lg:col-span-6' : ''} ${dropMark}`}>
          {draft ? <div className="mb-2 flex h-8 items-center justify-end">{layoutOps}</div> : null}
          {widget(item.type, half)}
        </section>;
        return <section key={item.type} onDragOver={event => { if (draft && dragged !== undefined) { event.preventDefault(); setDropIndex(index); } }} onDrop={event => { event.preventDefault(); if (dragged !== undefined) move(dragged, index); setDragged(undefined); setDropIndex(undefined); }} className={`portal-card portal-widget col-span-12 flex min-w-0 flex-col gap-3 overflow-hidden p-4 ${half ? 'lg:col-span-6' : ''} ${draft ? 'is-draft' : ''} ${dropMark}`}>
          <div className={`portal-head flex shrink-0 justify-between gap-3 ${item.type === 'services' ? 'min-h-8 items-start' : 'h-8 items-center'}`}>
            {item.type === 'services' ? <div className="portal-head-copy min-w-0">
              <span className="portal-title-icon" aria-hidden>{titleIcons[item.type]}</span>
              <h2 className="portal-card-title min-w-0 truncate">{widgetName(item.type)}</h2>
              <div ref={setServicePromptSlot} className="portal-head-slot" />
            </div> : <h2 className="portal-card-title flex min-w-0 items-center"><span className="portal-title-icon" aria-hidden>{titleIcons[item.type]}</span><span className="truncate">{widgetName(item.type)}</span></h2>}
            <div className="flex shrink-0 items-center gap-1">
              {item.type === 'services' ? <div ref={setServiceFilterSlot} /> : null}
              {layoutOps ?? ((item.type === 'todo' || item.type === 'tickets') && dashboard.can_view_tickets ? <Link className="portal-link inline-flex items-center focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)]" href={item.type === 'todo' ? '/itsp/tickets?tab=mine' : '/itsp/tickets'}>{t('itsm.portalWidget.viewAll')}</Link> : null)}
            </div>
          </div>
          <div className="portal-body flex min-h-0 flex-1 flex-col">{widget(item.type, half)}</div>
        </section>;
      })}
      </div>)}
    </div>
    {!visibleWidgets.length && <Empty description={t('itsm.portalWidget.emptyWidgets')} />}
  </div>;
}
