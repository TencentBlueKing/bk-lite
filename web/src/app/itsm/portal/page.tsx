'use client';

import { AppstoreOutlined, ArrowDownOutlined, ArrowUpOutlined, BellOutlined, CaretRightOutlined, CheckCircleOutlined, ClockCircleOutlined, CloseOutlined, DeleteOutlined, EditOutlined, FileTextOutlined, HolderOutlined, PlusOutlined, ReloadOutlined, SearchOutlined, SettingOutlined, StarOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { getItsmInlineError, showItsmError, useItsmErrorText } from '@/app/itsm/components/error-feedback';
import { Alert, App, Button, Empty, Input, Select, Tooltip } from 'antd';
import Link from 'next/link';
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import type { PortalData } from '../types';
import { groupPortalRows } from './portal-row';
import { widgetNames } from './workbench-types';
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

const bone = 'animate-neutral-pulse motion-reduce:animate-none bg-[var(--color-fill-2)]';
const heroBone = 'portal-hero-bone animate-neutral-pulse motion-reduce:animate-none';
const titleIcons: Record<WidgetType, ReactNode> = { stats: <AppstoreOutlined />, services: <AppstoreOutlined />, todo: <ClockCircleOutlined />, tickets: <FileTextOutlined />, trend: <CheckCircleOutlined />, announcements: <BellOutlined />, quick: <ThunderboltOutlined />, recents: <ClockCircleOutlined />, favorites: <StarOutlined /> };

function Bone({ className, hero = false }: { className: string; hero?: boolean }) {
  return <div className={`${hero ? heroBone : bone} ${className}`} />;
}

function PortalHeroArt() {
  return <img className="portal-hero-art" src="/assets/itsm/portal-hero-laptop.png" alt="" />;
}

function PortalWidgetSkeleton({ kind }: { kind: 'rows' | 'tiles' }) {
  return <section className="portal-card portal-widget col-span-12 flex min-w-0 flex-col gap-3 overflow-hidden p-4 lg:col-span-6">
    <div className="portal-head flex h-8 shrink-0 items-center justify-between gap-3">
      <div className="flex min-w-0 items-center">
        <Bone className="mr-2 size-4 rounded-sm" />
        <Bone className="h-4 w-20 rounded-md" />
      </div>
      <Bone className="h-3.5 w-14 rounded-md" />
    </div>
    {kind === 'rows' ? <div className="flex min-h-0 flex-col">
      {Array.from({ length: 3 }, (_, index) => <div key={index} className="portal-row flex flex-col gap-2">
        <div className="flex items-center justify-between gap-3">
          <Bone className="h-4 w-2/5 rounded-md" />
          <Bone className="h-5 w-12 rounded-full" />
        </div>
        <div className="flex items-center gap-2">
          <Bone className="h-3 w-24 rounded-md" />
          <Bone className="h-3 w-14 rounded-md" />
          <Bone className="size-3.5 rounded-full" />
          <Bone className="h-3 w-16 rounded-md" />
        </div>
      </div>)}
    </div> : <div className="portal-quick-grid">
      {Array.from({ length: 4 }, (_, index) => <div key={index} className="portal-tile portal-quick">
        <Bone className="size-9 shrink-0 rounded-[10px]" />
        <div className="min-w-0 flex-1 space-y-2">
          <Bone className="h-4 w-2/3 rounded-md" />
          <Bone className="h-3 w-4/5 rounded-md" />
        </div>
      </div>)}
    </div>}
  </section>;
}

function PortalSkeleton() {
  return <div role="status" aria-busy="true" aria-label="门户加载中…" className="itsm-portal is-blue flex flex-col gap-4">
    <div aria-hidden="true" className="portal-hero">
      <Bone hero className="h-8 w-48 rounded-md" />
      <Bone hero className="mt-2 h-4 w-72 max-w-full rounded-md" />
      <Bone hero className="portal-hero-search mt-4 h-11 w-full max-w-[600px] rounded-[10px]" />
    </div>
    <div aria-hidden="true" className="grid grid-cols-2 gap-4 md:grid-cols-4">
      {Array.from({ length: 4 }, (_, index) => <div key={index} className="portal-card portal-stat flex min-h-[92px] items-center gap-3 px-4">
        <Bone className="size-10 shrink-0 rounded-[10px]" />
        <div className="min-w-0">
          <Bone className="h-3.5 w-16 rounded-md" />
          <Bone className="mt-2 h-7 w-10 rounded-md" />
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
    if (!draft?.title.trim()) { setTitleError('请填写门户标题'); return; }
    setTitleError('');
    setBusy(true);
    try { setLayout(await api.savePortalLayout(draft) as PortalLayout); setDraft(undefined); message.success('门户布局已发布'); } catch (reason) { fail(reason); } finally { setBusy(false); }
  };
  const move = (from: number, to: number) => {
    if (!draft || to < 0 || to >= draft.widgets.length) return;
    const widgets = [...draft.widgets]; const [item] = widgets.splice(from, 1); widgets.splice(to, 0, item); setDraft({ ...draft, widgets });
  };
  const upload = (file?: File) => {
    if (!file || !draft) return;
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 1024 * 1024) { message.warning('请选择 1 MB 以内的 PNG、JPEG 或 WebP 图片'); return; }
    const reader = new FileReader();
    reader.onload = () => setDraft(value => value ? { ...value, background: String(reader.result) } : value);
    reader.onerror = () => message.error('图片读取失败');
    reader.readAsDataURL(file);
  };
  if (error) return <div className="itsm-portal is-plain"><Alert type="error" message={error} action={<Button onClick={() => void load()}>重试</Button>} /></div>;
  if (!portal || !layout || !dashboard) return <PortalSkeleton />;
  const current = draft || layout;
  const isImage = current.background.startsWith('data:image/');
  const canvas = isImage ? 'is-image' : current.background === 'blue' || current.background === 'violet' || current.background === 'mint' ? `is-${current.background}` : 'is-plain';
  const widget = (type: WidgetType, half: boolean) => {
    switch (type) {
      case 'services': return <ServiceBrowser portal={portal} search={appliedSearch} onFavorite={favorite} pending={favoriteBusy} filterSlot={serviceFilterSlot} promptSlot={servicePromptSlot} hideInlineFilter compact={half} tiles />;
      case 'quick': return <QuickEntries portal={portal} items={(portal.hots.length ? portal.hots : portal.services).slice(0, 6)} onFavorite={favorite} pending={favoriteBusy} />;
      case 'recents': return <ServiceListRows variant="memory" empty={t('itsm.quickSubmit.emptyRecents')} portal={portal} items={portal.recents} onFavorite={favorite} pending={favoriteBusy} />;
      case 'favorites': return <ServiceListRows variant="memory" empty={t('itsm.quickSubmit.emptyFavorites')} portal={portal} items={portal.favorites} onFavorite={favorite} pending={favoriteBusy} />;
      case 'todo': case 'tickets': return <TicketRows items={dashboard[type]} allowed={dashboard.can_view_tickets} />;
      case 'trend': return <TrendChart data={dashboard.trend} />;
      case 'announcements': return dashboard.announcements.length ? <div className="portal-announce-list">{dashboard.announcements.map(item => <details key={item.id} className="portal-announce"><summary><CaretRightOutlined className="portal-announce-arrow" aria-hidden /><span className="portal-name truncate">{item.title}</span><time className="portal-meta shrink-0 tabular-nums">{item.created_at.slice(0, 10)}</time></summary><p className="portal-desc portal-announce-body mb-0 whitespace-pre-wrap break-words">{item.content}</p></details>)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无公告" />;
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
          {!draft && <Tooltip title="刷新门户"><Button aria-label="刷新门户" aria-busy={refreshing} loading={refreshing} icon={<ReloadOutlined />} onClick={() => void load(true)} /></Tooltip>}
          {portal.can_manage && !draft && <><Button className="portal-hero-edit" icon={<EditOutlined />} onClick={() => { setSearch(''); setAppliedSearch(''); setDraft(structuredClone(layout)); }}>编排门户</Button><Link href="/itsp/portal/services"><Button icon={<SettingOutlined />}>管理服务</Button></Link></>}
          {draft && <><Button disabled={busy} onClick={() => setDraft(undefined)}>取消编辑</Button><Button type="primary" loading={busy} onClick={() => void save()}>发布布局</Button></>}
        </div>
        <div className="portal-hero-lead min-w-0">
          <h1 className="portal-hero-title text-pretty">{current.title}</h1>
          <p className="portal-hero-desc line-clamp-2">{current.subtitle}</p>
        </div>
        <div className="portal-search-bar">
          <Input variant="borderless" aria-label="搜索服务" name="service-search" autoComplete="off" className="portal-search" prefix={<SearchOutlined />} placeholder="搜索服务名称、描述或流程，回车搜索" allowClear value={search} onChange={event => { const value = event.target.value; setSearch(value); if (!value.trim()) setAppliedSearch(''); }} onPressEnter={event => submitSearch(event.currentTarget.value)} />
          <Button type="primary" autoInsertSpace={false} className="portal-search-submit" onClick={() => submitSearch()}>搜索</Button>
        </div>
        {recentSearches.length > 0 && <div className="portal-recent-searches">
          <span className="portal-recent-label">最近搜索</span>
          <div className="portal-recent-list">
            {recentSearches.map(item => <span key={item} className="portal-recent-item">
              <button type="button" className={`portal-recent-search${item === appliedSearch ? ' is-active' : ''}`} aria-label={item} onClick={() => submitSearch(item)}><ClockCircleOutlined aria-hidden /><span>{item}</span></button>
              <button type="button" className="portal-recent-clear" aria-label={`清除${item}`} onClick={() => setRecentSearches(forgetSearch(recentSearchStorageKey, item))}><CloseOutlined /></button>
            </span>)}
          </div>
        </div>}
      </div>
    </section>
    {draft && <section aria-label="门户配置" className="portal-card p-5">
      <p className="portal-desc mb-4">调整组件顺序和宽度，发布后对当前域用户生效。可拖动组件，或使用上下箭头排序。</p>
      <div className="grid gap-4 md:grid-cols-3">
        <label className="portal-desc flex flex-col gap-2"><span><span className="mr-1 text-[var(--color-fail)]" aria-hidden="true">*</span>门户标题</span><Input aria-label="门户标题" status={titleError ? 'error' : undefined} maxLength={60} value={draft.title} onChange={event => { setTitleError(''); setDraft({ ...draft, title: event.target.value }); }} />{titleError && <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{titleError}</p>}</label>
        <label className="portal-desc flex flex-col gap-2">欢迎文案<Input aria-label="欢迎文案" maxLength={160} value={draft.subtitle} onChange={event => setDraft({ ...draft, subtitle: event.target.value })} /></label>
        <div className="flex min-w-0 flex-col gap-2"><span className="portal-desc">背景</span><div className="flex gap-2"><Select aria-label="背景样式" className="min-w-0 flex-1" value={isImage ? 'custom' : draft.background} options={[{ value: '', label: '无背景' }, { value: 'blue', label: '晴空蓝' }, { value: 'violet', label: '浅紫' }, { value: 'mint', label: '薄荷' }, ...(isImage ? [{ value: 'custom', label: '自定义图片' }] : [])]} onChange={value => setDraft({ ...draft, background: value === 'custom' ? draft.background : value })} /><label className="portal-name flex shrink-0 cursor-pointer items-center rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-3 focus-within:ring-2 focus-within:ring-[var(--color-primary)]">上传图片<input aria-label="上传背景图" type="file" accept="image/png,image/jpeg,image/webp" className="sr-only" onChange={event => { upload(event.target.files?.[0]); event.target.value = ''; }} /></label></div><span className="portal-meta">PNG / JPEG / WebP，最大 1 MB</span></div>
      </div>
      <div className="mt-4 flex flex-wrap gap-2">{(Object.keys(widgetNames) as WidgetType[]).filter(type => !draft.widgets.some(item => item.type === type)).map(type => <Button key={type} size="small" icon={<PlusOutlined />} onClick={() => setDraft({ ...draft, widgets: [...draft.widgets, { type, width: 6 }] })}>{widgetNames[type]}</Button>)}</div>
    </section>}
    <div className={`portal-grid flex flex-col gap-4${refreshing ? ' is-refreshing' : ''}`} aria-busy={refreshing}>
      {refreshing && <div className="portal-refresh-mask" role="status" aria-label="正在刷新门户"><span className="portal-refresh-spin" /></div>}
      {groupPortalRows(visibleWidgets.map((item, index) => ({ ...item, index }))).map(row => <div key={row.map(item => item.type).join('-')} className="portal-row-line">
      {row.map(item => {
        const index = item.index;
        const half = item.width === 6;
        const name = widgetNames[item.type];
        const layoutOps = draft && !appliedSearch ? <div className="portal-layout-ops"><Tooltip title={`拖动${name}`}><button type="button" aria-label={`拖动${name}`} draggable className="portal-layout-handle" onDragStart={event => { event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', item.type); setDragged(index); }} onDragEnd={() => { setDragged(undefined); setDropIndex(undefined); }}><HolderOutlined aria-hidden /></button></Tooltip><div className="portal-layout-bar"><Select aria-label={`${name}宽度`} size="small" className="portal-layout-width" popupMatchSelectWidth={false} value={item.width} options={[{ value: 6, label: '半宽' }, { value: 12, label: '整行' }]} onChange={width => { const next = Number(width) === 12 ? 12 : 6; setDraft({ ...draft, widgets: draft.widgets.map((w, i) => i === index ? { ...w, width: next } : w) }); }} /><span className="portal-layout-rule" aria-hidden /><Tooltip title={`上移${name}`}><span className="inline-flex"><Button type="text" aria-label={`上移${name}`} disabled={index === 0} icon={<ArrowUpOutlined />} onClick={() => move(index, index - 1)} /></span></Tooltip><Tooltip title={`下移${name}`}><span className="inline-flex"><Button type="text" aria-label={`下移${name}`} disabled={index === draft.widgets.length - 1} icon={<ArrowDownOutlined />} onClick={() => move(index, index + 1)} /></span></Tooltip><Tooltip title={`移除${name}`}><span className="inline-flex"><Button type="text" className="is-remove" aria-label={`移除${name}`} icon={<DeleteOutlined />} onClick={() => setDraft({ ...draft, widgets: draft.widgets.filter((_, i) => i !== index) })} /></span></Tooltip></div></div> : null;
        const dropMark = dropIndex === index && dragged !== index ? 'outline outline-2 outline-[var(--color-primary)]' : '';
        if (item.type === 'stats') return <section key={item.type} onDragOver={event => { if (draft && dragged !== undefined) { event.preventDefault(); setDropIndex(index); } }} onDrop={event => { event.preventDefault(); if (dragged !== undefined) move(dragged, index); setDragged(undefined); setDropIndex(undefined); }} className={`portal-stats col-span-12 min-h-0 min-w-0 ${half ? 'lg:col-span-6' : ''} ${dropMark}`}>
          {draft ? <div className="mb-2 flex h-8 items-center justify-end">{layoutOps}</div> : null}
          {widget(item.type, half)}
        </section>;
        return <section key={item.type} onDragOver={event => { if (draft && dragged !== undefined) { event.preventDefault(); setDropIndex(index); } }} onDrop={event => { event.preventDefault(); if (dragged !== undefined) move(dragged, index); setDragged(undefined); setDropIndex(undefined); }} className={`portal-card portal-widget col-span-12 flex min-w-0 flex-col gap-3 overflow-hidden p-4 ${half ? 'lg:col-span-6' : ''} ${draft ? 'is-draft' : ''} ${dropMark}`}>
          <div className={`portal-head flex shrink-0 justify-between gap-3 ${item.type === 'services' ? 'min-h-8 items-start' : 'h-8 items-center'}`}>
            {item.type === 'services' ? <div className="portal-head-copy min-w-0">
              <span className="portal-title-icon" aria-hidden>{titleIcons[item.type]}</span>
              <h2 className="portal-card-title min-w-0 truncate">{widgetNames[item.type]}</h2>
              <div ref={setServicePromptSlot} className="portal-head-slot" />
            </div> : <h2 className="portal-card-title flex min-w-0 items-center"><span className="portal-title-icon" aria-hidden>{titleIcons[item.type]}</span><span className="truncate">{widgetNames[item.type]}</span></h2>}
            <div className="flex shrink-0 items-center gap-1">
              {item.type === 'services' ? <div ref={setServiceFilterSlot} /> : null}
              {layoutOps ?? ((item.type === 'todo' || item.type === 'tickets') && dashboard.can_view_tickets ? <Link className="portal-link inline-flex items-center focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)]" href={item.type === 'todo' ? '/itsp/tickets?tab=mine' : '/itsp/tickets'}>查看全部</Link> : null)}
            </div>
          </div>
          <div className="portal-body flex min-h-0 flex-1 flex-col">{widget(item.type, half)}</div>
        </section>;
      })}
      </div>)}
    </div>
    {!visibleWidgets.length && <Empty description="暂无工作台组件" />}
  </div>;
}
