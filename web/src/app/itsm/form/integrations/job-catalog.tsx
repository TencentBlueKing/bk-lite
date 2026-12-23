'use client';

import { useEffect, useState } from 'react';
import { Alert, Button, Table, Tag } from 'antd';
import { ItsmModal } from '../../components/interaction-surfaces';
import { useItsmApi, type JobParameter, type WorkflowJobOptions } from '../../api/useItsmApi';
import ItsmListTable from '../../components/itsm-list-table';
import { getItsmInlineError, useItsmErrorText } from '../../components/error-feedback';
import { useTranslation } from '@/utils/i18n';

type Script = WorkflowJobOptions['scripts'][number];

export function JobCatalog({ keyword }: { keyword: string }) {
  const t = useItsmErrorText();
  const { t: translate } = useTranslation();
  const loadFailed = t('itsm.integration.jobCatalogLoadFailed', '读取作业目录失败');
  const { ready, integrationJobCatalog } = useItsmApi();
  const [catalog, setCatalog] = useState<WorkflowJobOptions & { can_execute: boolean }>();
  const [detail, setDetail] = useState<Script>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!ready) return;
    let active = true;
    integrationJobCatalog().then(data => {
      if (active) setCatalog(data);
    }).catch(reason => {
      if (active) setError(getItsmInlineError(reason, loadFailed) || '');
    });
    return () => { active = false; };
  }, [ready, integrationJobCatalog, attempt, loadFailed]);

  if (error) return <Alert type="error" showIcon message={error} action={
    <Button size="small" onClick={() => { setError(''); setAttempt(value => value + 1); }}>{translate('itsm.integration.jobCatalog.retry')}</Button>
  } />;
  const query = keyword.trim().toLowerCase();
  return <>
    {catalog && <div className="mb-3 flex flex-wrap items-center gap-2">
      <span className="text-sm text-[var(--color-text-2)]">{translate('itsm.integration.jobCatalog.availableTargets', undefined, { count: catalog.targets.length })}</span>
      {catalog.targets.map(target => <Tag key={target.id} className="m-0">{target.name}</Tag>)}
    </div>}
    <ItsmListTable<Script> rowKey="id" loading={!catalog} queryKey={query}
      dataSource={catalog?.scripts.filter(script => `${script.name} ${script.id}`.toLowerCase().includes(query)) || []}
      columns={[
        { title: translate('itsm.integration.jobCatalog.scriptName'), dataIndex: 'name', key: 'name' },
        { title: translate('itsm.integration.jobCatalog.scriptId'), dataIndex: 'id', key: 'id', width: 110 },
        { title: translate('itsm.integration.jobCatalog.purpose'), dataIndex: 'description', key: 'description', render: text => text || '—' },
        { title: translate('itsm.integration.jobCatalog.inputParameters'), key: 'params', render: (_, script) => script.params.length
          ? <Button type="link" size="small" onClick={() => setDetail(script)}>{translate('itsm.integration.jobCatalog.viewParameters', undefined, { count: script.params.length })}</Button>
          : translate('itsm.integration.jobCatalog.noParameters') },
        ...(catalog?.can_execute ? [{
          title: translate('itsm.integration.jobCatalog.operation'), key: 'action', width: 120, render: (_: unknown, script: Script) => (
            <Button type="link" size="small" href={`/job/execution/quick-exec?script_id=${script.id}&mode=test`} target="_blank" rel="noopener noreferrer">{translate('itsm.integration.jobCatalog.testJob')}</Button>
          ),
        }] : []),
      ]} />
    <ItsmModal title={translate('itsm.integration.jobCatalog.parameterTitle', undefined, { name: detail?.name || '' })} open={!!detail} width={900} footer={null} onCancel={() => setDetail(undefined)}>
      <Table<JobParameter> rowKey="name" size="small" pagination={false} scroll={{ x: 700 }} dataSource={detail?.params} columns={[
        { title: translate('itsm.integration.jobCatalog.name'), key: 'label', render: (_, p) => p.label || p.name },
        { title: translate('itsm.integration.jobCatalog.key'), dataIndex: 'name', key: 'name', render: name => <code>{name}</code> },
        { title: translate('itsm.integration.jobCatalog.purposeDetail'), dataIndex: 'description', key: 'description', render: text => text || '—' },
        { title: translate('itsm.integration.jobCatalog.type'), dataIndex: 'type', key: 'type', render: type => type === 'enum' ? translate('itsm.integration.jobCatalog.enum') : translate('itsm.integration.jobCatalog.text') },
        { title: translate('itsm.integration.jobCatalog.required'), dataIndex: 'is_required', key: 'required', render: required => required ? translate('itsm.integration.jobCatalog.yes') : translate('itsm.integration.jobCatalog.no') },
        { title: translate('itsm.integration.jobCatalog.enumOptions'), key: 'options', render: (_, p) => p.type === 'enum' ? p.options?.join(', ') || '—' : '—' },
      ]} />
    </ItsmModal>
  </>;
}
