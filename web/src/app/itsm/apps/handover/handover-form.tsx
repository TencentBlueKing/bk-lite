'use client';

import { useEffect, useId, useState } from 'react';
import { Alert, Button, Input, Pagination, Table } from 'antd';
import { useItsmApi } from '../../api/useItsmApi';
import { ItsmModal } from '../../components/interaction-surfaces';
import { itsmTableEmpty } from '../../components/itsm-list-table';
import { UserSelector } from '../../components/user-selector';
import type { HandoverCandidate, HandoverRecord } from '../../types';
import { useTranslation } from '@/utils/i18n';

const PAGE_SIZE = 20;
const MAX_TICKETS = 50;

export function HandoverForm({ onCreated, onClose }: {
  onCreated: (record: HandoverRecord) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const { searchHandoverCandidates, createHandover } = useItsmApi();
  const fromId = useId();
  const toId = useId();
  const opinionId = useId();
  const [fromUser, setFromUser] = useState('');
  const [toUser, setToUser] = useState('');
  const [opinion, setOpinion] = useState('');
  const [selected, setSelected] = useState(() => new Map<number, boolean>());
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState({ keyword: '', page: 1 });
  const [result, setResult] = useState<{
    query: typeof query;
    fromUser: string;
    items: HandoverCandidate[];
    count: number;
    failed?: boolean;
  }>();
  const page = result?.query === query && result.fromUser === fromUser ? result : undefined;
  const loading = Boolean(fromUser && !page);

  useEffect(() => {
    if (!fromUser) return;
    let active = true;
    void searchHandoverCandidates(fromUser, query.keyword, query.page).then(result => {
      if (active) setResult({ ...result, query, fromUser });
    }).catch(() => {
      if (active) setResult({ query, fromUser, count: 0, items: [], failed: true });
    });
    return () => { active = false; };
  }, [fromUser, query, searchHandoverCandidates]);

  const changeSource = ([username = '']: string[]) => {
    setFromUser(username);
    setSelected(new Map());
    setSearch('');
    setQuery({ keyword: '', page: 1 });
  };
  const sameUser = Boolean(fromUser && fromUser === toUser);
  const selectedIds = Array.from(selected.keys());
  const opinionRequired = Array.from(selected.values()).some(Boolean);
  const note = opinion.trim();
  const overLimit = selectedIds.length > MAX_TICKETS;
  const canSubmit = Boolean(fromUser && toUser && selectedIds.length && !sameUser && !overLimit && (!opinionRequired || note));

  return <ItsmModal open title={t('itsm.handover.newTitle')} width={760} okText={t('itsm.handover.confirm')} onCancel={onClose}
    formValue={{ fromUser, toUser, selectedIds, opinion }} okButtonProps={{ disabled: !canSubmit }} onOk={async () => {
      if (!canSubmit) return;
      onCreated(await createHandover({
        from_user: fromUser,
        to_user: toUser,
        ticket_ids: selectedIds,
        ...(note ? { opinion: note } : {}),
      }));
    }}>
    <div className="flex flex-col gap-4 py-2">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-2">
          <label htmlFor={fromId}>{t('itsm.handover.fromUser')}</label>
          <UserSelector id={fromId} ariaLabel={t('itsm.handover.fromUser')} placeholder={t('itsm.handover.selectFromUser')} multiple={false} allowClear
            value={fromUser ? [fromUser] : []} onChange={changeSource} />
        </div>
        <div className="flex flex-col gap-2">
          <label htmlFor={toId}>{t('itsm.handover.toUser')}</label>
          <UserSelector id={toId} ariaLabel={t('itsm.handover.toUser')} placeholder={t('itsm.handover.selectToUser')} multiple={false} allowClear
            value={toUser ? [toUser] : []} onChange={([username = '']) => setToUser(username)} />
        </div>
      </div>
      <div className="flex flex-col gap-2">
        <label htmlFor={opinionId}>{t('itsm.handover.opinion')}{opinionRequired && <span className="text-[var(--color-text-3)]">{t('itsm.handover.required')}</span>}</label>
        <Input.TextArea id={opinionId} aria-label={t('itsm.handover.opinion')} required={opinionRequired}
          placeholder={t(opinionRequired ? 'itsm.handover.opinionRequired' : 'itsm.handover.opinionOptional')}
          value={opinion} maxLength={2000} rows={2} onChange={event => setOpinion(event.target.value)} />
      </div>
      {sameUser && <Alert type="warning" showIcon message={t('itsm.handover.differentUsers')} />}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>{t('itsm.handover.selectedCount', undefined, { count: selectedIds.length })}</span>
        <Input.Search className="w-64 max-w-full" aria-label={t('itsm.handover.searchCandidates')} placeholder={t('itsm.handover.searchCandidateFields')} allowClear
          disabled={!fromUser} value={search} onChange={event => setSearch(event.target.value)}
          onSearch={value => setQuery({ keyword: value.trim(), page: 1 })} />
      </div>
      {overLimit && <Alert type="warning" showIcon message={t('itsm.handover.overLimit', undefined, { count: MAX_TICKETS })} />}
      {page?.failed && <Alert type="error" showIcon message={t('itsm.handover.candidatesLoadFailed')}
        action={<Button size="small" onClick={() => setQuery({ ...query })}>{t('itsm.handover.reload')}</Button>} />}
      <Table<HandoverCandidate> rowKey="id" size="small" loading={loading} dataSource={page?.items || []}
        scroll={{ y: 300 }} pagination={false}
        locale={{ emptyText: itsmTableEmpty(fromUser ? (page?.failed ? t('itsm.handover.loadFailed') : t('itsm.handover.noCandidates')) : t('itsm.handover.selectSourceFirst')) }}
        rowSelection={{
          selectedRowKeys: selectedIds,
          preserveSelectedRowKeys: true,
          onChange: (keys, rows) => {
            const requirements = new Map(rows.map(item => [item.id, item.requires_opinion]));
            setSelected(previous => new Map(keys.map(key => {
              const id = Number(key);
              return [id, requirements.get(id) ?? previous.get(id) ?? false];
            })));
          },
          getCheckboxProps: item => ({ title: t('itsm.handover.selectTicket', undefined, { sn: item.sn }), 'aria-label': t('itsm.handover.selectTicket', undefined, { sn: item.sn }) }),
        }}
        columns={[
          { title: t('itsm.ticket.sn'), dataIndex: 'sn', width: 176 },
          { title: t('itsm.ticket.title'), dataIndex: 'title', ellipsis: true },
        ]} />
      {page && page.count > PAGE_SIZE && <Pagination className="self-end" size="small" current={query.page}
        total={page.count} pageSize={PAGE_SIZE} showSizeChanger={false}
        onChange={next => setQuery({ ...query, page: next })} />}
    </div>
  </ItsmModal>;
}
