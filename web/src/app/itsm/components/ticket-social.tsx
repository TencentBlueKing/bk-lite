'use client';
import { ItsmDrawer } from './interaction-surfaces';
import { showItsmError, getItsmInlineError } from './error-feedback';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { Alert, App, Button, Empty, Input, Popconfirm, Popover, Select, Spin, Tag, Tooltip } from 'antd';
import { CopyOutlined, StarFilled, StarOutlined, TagsOutlined } from '@ant-design/icons';
import { useItsmApi } from '../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';

interface TagsData { items: { id: number; name: string; color?: string }[]; can_manage: boolean }
interface FollowData { items: string[]; following: boolean }
interface Relation { id: number; related_id: number; related_sn: string; related_title: string; relation_type: string; can_remove: boolean }
interface RelationsData { items: Relation[]; can_manage: boolean }

const TAG_COLORS = ['#1677ff', '#13c2c2', '#52c41a', '#faad14', '#fa8c16', '#f5222d', '#eb2f96', '#722ed1'];
const pulse = 'animate-neutral-pulse motion-reduce:animate-none rounded-md bg-[var(--color-fill-1)]';

export function TicketHeaderSocial({ ticketId, sn }: { ticketId: number; sn?: string }) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const { message } = App.useApp();
  const [followers, setFollowers] = useState<FollowData>({ items: [], following: false });
  const [tags, setTags] = useState<TagsData>({ items: [], can_manage: false });
  const [name, setName] = useState('');
  const [color, setColor] = useState(TAG_COLORS[0]);
  const [tagOpen, setTagOpen] = useState(false);
  const [choices, setChoices] = useState<{ name: string; color?: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => {
    const [followData, tagData] = await Promise.all([api.listFollowers(ticketId), api.listTags(ticketId)]);
    setFollowers(followData as FollowData); setTags(tagData as TagsData); setLoaded(true); setError('');
  }, [api.listFollowers, api.listTags, ticketId]);
  useEffect(() => { if (api.ready) void load().catch((e: unknown) => setError(getItsmInlineError(e, t('itsm.common.operationFailed')) || '')); }, [api.ready, load, t]);
  useEffect(() => {
    if (!tagOpen) return;
    let active = true;
    const timer = window.setTimeout(() => {
      void api.searchTicketTags(name).then(value => { if (active) setChoices((value as { items: { name: string; color?: string }[] }).items); })
        .catch((e: unknown) => { if (active) showItsmError(e, t('itsm.common.operationFailed'), message.error); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [tagOpen, name, api.searchTicketTags, message, t]);
  const mutate = async (operation: () => Promise<unknown>) => {
    setBusy(true);
    try { await operation(); await load(); } catch (e) { showItsmError(e, t('itsm.common.operationFailed'), message.error); } finally { setBusy(false); }
  };
  if (error) return <Alert type="error" message={error} action={<Button onClick={() => void load().catch((e: unknown) => setError(getItsmInlineError(e, t('itsm.common.operationFailed')) || ''))}>{t('itsm.common.retry')}</Button>} />;
  if (!loaded) return <div role="status" aria-busy="true" aria-label={t('itsm.ticketSocial.loadingOperations')} className="flex items-center gap-2">
    <div aria-hidden="true" className={`h-6 w-6 ${pulse}`} />
    <div aria-hidden="true" className={`h-6 w-6 ${pulse}`} />
    <div aria-hidden="true" className={`h-6 w-16 ${pulse}`} />
  </div>;
  return <div className="flex flex-wrap items-center gap-1">
    <div className="flex items-center gap-1" role="group" aria-label={t('itsm.ticketSocial.quickActions')}>
      {sn ? <CopyTicketNumber sn={sn} /> : null}
      <Tooltip title={t(followers.following ? 'itsm.ticketSocial.unfollow' : 'itsm.ticketSocial.follow')}><Button size="small" type="text" aria-label={t(followers.following ? 'itsm.ticketSocial.unfollow' : 'itsm.ticketSocial.follow')} aria-pressed={followers.following} loading={busy} icon={followers.following ? <StarFilled style={{ color: '#faad14' }} /> : <StarOutlined />} onClick={() => void mutate(() => api.toggleFollow(ticketId, !followers.following))} /></Tooltip>
      {tags.can_manage ? <Popover trigger="click" open={tagOpen} onOpenChange={setTagOpen} title={t('itsm.ticketSocial.tags')} content={<div className="flex w-72 flex-col gap-3">
        <Select aria-label={t('itsm.ticketSocial.selectExistingTag')} showSearch filterOption={false} placeholder={t('itsm.ticketSocial.searchExistingTag')} onSearch={setName} value={undefined} disabled={busy} options={choices.filter(item => !tags.items.some(tag => tag.name === item.name)).map(item => ({ value: item.name, label: <Tag color={item.color || '#1677ff'}>{item.name}</Tag> }))} onChange={value => void mutate(() => api.addTag(ticketId, value))} />
        <Input aria-label={t('itsm.ticketSocial.tagName')} placeholder={t('itsm.ticketSocial.newTagName')} maxLength={64} value={name} onChange={event => setName(event.target.value)} />
        <div role="group" aria-label={t('itsm.ticketSocial.recommendedColors')} className="flex gap-2">{TAG_COLORS.map(value => <button key={value} type="button" aria-label={t('itsm.ticketSocial.color', undefined, { color: value })} aria-pressed={color === value} onClick={() => setColor(value)} className="h-6 w-6 rounded-full border-2 border-white outline-offset-2 focus-visible:outline" style={{ backgroundColor: value, outline: color === value ? `2px solid ${value}` : undefined }} />)}</div>
        <Tag className="w-fit" color={color}>{name.trim() || t('itsm.ticketSocial.tagPreview')}</Tag>
        <Button loading={busy} disabled={!name.trim()} onClick={() => void mutate(async () => { await api.addTag(ticketId, name.trim(), color); setName(''); })}>{t('itsm.ticketSocial.add')}</Button>
      </div>}><Tooltip title={t('itsm.ticketSocial.tags')}><Button type="text" size="small" aria-label={t('itsm.ticketSocial.tags')} icon={<TagsOutlined />} /></Tooltip></Popover> : null}
    </div>
    {tags.items.map(tag => <span key={tag.id} className="group/tag inline-flex items-center"><Tag className="!m-0" color={tag.color || '#1677ff'}>{tag.name}</Tag>{tags.can_manage ? <Popconfirm title={t('itsm.ticketSocial.removeTagConfirm', undefined, { name: tag.name })} description={t('itsm.ticketSocial.removeTagDescription')} onConfirm={() => mutate(() => api.removeTag(ticketId, tag.id))}><Button className="!ms-0 !h-4 !w-0 !min-w-0 shrink-0 !overflow-hidden !p-0 opacity-0 transition-all group-hover/tag:!ms-1 group-hover/tag:!w-4 group-hover/tag:opacity-100 group-focus-within/tag:!ms-1 group-focus-within/tag:!w-4 group-focus-within/tag:opacity-100" size="small" type="text" disabled={busy} aria-label={t('itsm.ticketSocial.removeTag', undefined, { name: tag.name })}>×</Button></Popconfirm> : null}</span>)}
  </div>;
}

export function CopyTicketNumber({ sn }: { sn: string }) {
  const { t } = useTranslation();
  const { message } = App.useApp();
  return <Tooltip title={t('itsm.ticketSocial.copyNumber')}><Button type="text" size="small" aria-label={t('itsm.ticketSocial.copyNumber')} icon={<CopyOutlined />} onClick={() => {
    void navigator.clipboard.writeText(sn).then(() => message.success(t('itsm.ticketSocial.numberCopied'))).catch(() => message.error(t('itsm.ticketSocial.copyFailed')));
  }} /></Tooltip>;

}

export function TicketRelations({ ticketId }: { ticketId: number }) {
  const { t } = useTranslation();
  const [selectOpen,setSelectOpen]=useState(false);
  const api = useItsmApi();
  const { message } = App.useApp();
  const [data, setData] = useState<RelationsData>({ items: [], can_manage: false });
  const [keyword, setKeyword] = useState('');
  const [options, setOptions] = useState<{ value: number; label: string; sn: string; title: string }[]>([]);
  const [selected, setSelected] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [searching, setSearching] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const load = useCallback(async () => { setData(await api.listRelations(ticketId) as RelationsData); setLoaded(true); setError(''); }, [api.listRelations, ticketId]);
  useEffect(() => { if (api.ready) void load().catch((e: unknown) => setError(getItsmInlineError(e, t('itsm.common.operationFailed')) || '')); }, [api.ready, load, t]);
  useEffect(() => {
    if (!data.can_manage || !api.ready || !selectOpen) return;
    let active = true;
    setSearching(true);
    const timer = window.setTimeout(() => {
      void api.listTickets({ q: keyword, relation_for: ticketId, page_size: 20 }).then((result) => {
        if (active) setOptions((result.items as { id: number; sn: string; title: string }[]).map((item) => ({ value: item.id, label: `${item.sn} · ${item.title}`, sn: item.sn, title: item.title })));
      }).catch((e: unknown) => { if (active) { setOptions([]); showItsmError(e, t('itsm.common.operationFailed'), message.error, true); } }).finally(() => { if (active) setSearching(false); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [api.ready, api.listTickets, keyword, ticketId, data, message, selectOpen, t]);
  const mutate = async (operation: () => Promise<unknown>) => {
    setBusy(true);
    try { await operation(); setSelected(undefined); setSelectOpen(false); await load(); } catch (e) { showItsmError(e, t('itsm.common.operationFailed'), message.error); } finally { setBusy(false); }
  };
  if (error) return <Alert type="error" message={error} action={<Button onClick={() => void load().catch((e: unknown) => setError(getItsmInlineError(e, t('itsm.common.operationFailed')) || ''))}>{t('itsm.common.retry')}</Button>} />;
  if (!loaded) return <div role="status" aria-busy="true" aria-label={t('itsm.ticketSocial.loadingRelations')} className="flex flex-col gap-3 py-2">
    <div aria-hidden="true" className={`h-8 w-28 ${pulse}`} />
    <div aria-hidden="true" className={`h-16 rounded-lg ${pulse}`} />
    <div aria-hidden="true" className={`h-16 rounded-lg ${pulse}`} />
  </div>;
  return <div className="flex flex-col gap-4 py-2">
    {data.can_manage ? <><Button onClick={() => setSelectOpen(true)}>{t('itsm.ticketSocial.addRelatedTicket')}</Button><ItsmDrawer title={t('itsm.ticketSocial.selectRelatedTicket')} open={selectOpen} onCancel={() => setSelectOpen(false)} confirmLoading={busy} footer={null}><div className="flex flex-col gap-2"><Select aria-label={t('itsm.ticketSocial.searchRelatedTickets')} showSearch filterOption={false} placeholder={t('itsm.ticketSocial.searchByNumberOrTitle')} searchValue={keyword} onSearch={setKeyword} loading={searching} value={selected} onChange={setSelected} options={options} virtual={false} optionRender={(option) => <div className="flex flex-col gap-1 py-1"><span className="whitespace-normal break-words text-sm">{option.data.title}</span><span className="text-xs text-[var(--color-text-3)]">{option.data.sn}</span></div>} notFoundContent={searching ? <Spin size="small" /> : t('itsm.ticketSocial.noRelatedCandidates')} className="w-full" /><Button disabled={!selected} loading={busy} onClick={() => selected && void mutate(() => api.addRelation(ticketId, selected))}>{t('itsm.ticketSocial.createRelation')}</Button></div></ItsmDrawer></> : null}
    {data.items.length ? data.items.map((item) => <div key={item.id} className="flex flex-col gap-2 rounded-lg border border-[var(--color-border)] p-3"><Link href={`/itsp/tickets/${item.related_id}`} className="break-words text-sm text-[var(--color-primary)]">{item.related_sn}<span className="mt-1 block text-[var(--color-text-1)]">{item.related_title}</span></Link><div className="flex items-center justify-between"><Tag>{t(item.relation_type === 'related' ? 'itsm.ticketSocial.relationRelated' : item.relation_type === 'child' ? 'itsm.ticketSocial.relationChild' : 'itsm.ticketSocial.relationBusiness')}</Tag>{item.can_remove ? <Popconfirm title={t('itsm.ticketSocial.removeRelationConfirm')} description={t('itsm.ticketSocial.removeRelationDescription')} onConfirm={() => mutate(() => api.removeRelation(ticketId, item.id))}><Button size="small" type="text" danger disabled={busy}>{t('itsm.ticketSocial.removeRelation')}</Button></Popconfirm> : null}</div></div>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('itsm.ticketSocial.emptyRelations')} />}
  </div>;
}
