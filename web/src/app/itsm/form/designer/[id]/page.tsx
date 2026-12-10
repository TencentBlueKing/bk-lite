'use client';

import { ItsmDrawer as Drawer, usePageLeave } from '@/app/itsm/components/interaction-surfaces';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { Button, Empty, Tag, message } from 'antd';
import { EditableDesignerName } from '../../../components/editable-designer-name';
import { DesignerLoadStatus, useDesignerLoad } from '../../../components/designer-load';
import { ItsmBackButton } from '@/app/itsm/components/back-button';
import { useParams } from 'next/navigation';
import { useCallback, useState } from 'react';
import { useItsmApi } from '../../../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import { FormDesigner } from '../../../components/form-designer';
import { FormRenderer } from '../../../components/form-renderer';
import type { FormFieldSchema, FormSchema } from '../../../types';

interface FormDetail {
  name: string;
  can_edit: boolean;
  can_publish: boolean;
  schema: FormSchema;
  versions: Array<{ id: number; version_no: number; is_published: boolean }>;
}

export default function FormDesignerPage() {
  const params = useParams<{ id: string }>();
  return <FormEditor key={params.id} formId={Number(params.id)} />;
}

function FormEditor({ formId }: { formId: number }) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [detail, setDetail] = useState<FormDetail | null>(null);
  const [fields, setFields] = useState<FormFieldSchema[]>([]);
  const [preview, setPreview] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  usePageLeave(!!detail && JSON.stringify(fields)!==JSON.stringify(detail.schema?.fields || []));

  const read = useCallback(() => api.getForm(formId) as Promise<FormDetail>, [api.getForm, formId]);
  const apply = useCallback((data: FormDetail) => {
    setDetail(data);
    setFields(data.schema?.fields || []);
  }, []);
  const { ready, error, load } = useDesignerLoad(api.ready && Boolean(formId), read, apply);

  const schema: FormSchema = { ...detail?.schema, version: detail?.schema?.version ?? 1, fields };
  const latest = detail?.versions?.reduce<(typeof detail.versions)[number] | undefined>((best, item) => (
    !best || item.version_no > best.version_no ? item : best
  ), undefined);

  const save = async () => {
    setBusy(true);
    try {
      const saved = await api.saveForm(formId, schema) as { version_no: number };
      message.success(t('itsm.design.draftSaved', undefined, { version: String(saved.version_no) }));
      await load();
    } catch (error) {
      showItsmError(error, t('itsm.design.saveFailed'), message.error);
    } finally {
      setBusy(false);
    }
  };

  const publish = async () => {
    setBusy(true);
    try {
      const published = await api.publishForm(formId, schema) as { version_no: number };
      message.success(t('itsm.design.versionPublished', undefined, { version: String(published.version_no) }));
      await load();
      setHistoryOpen(true);
    } catch (error) {
      showItsmError(error, t('itsm.design.publishFailed'), message.error);
    } finally {
      setBusy(false);
    }
  };

  const frame = 'h-[var(--custom-height,calc(100vh-90px))] w-full';
  if (!ready) return <DesignerLoadStatus className={frame} error={error} retry={load} href="/itsp/form" label={t('itsm.design.formDesignerPage.backToForms')} />;

  return (
    <div className={`flex min-h-0 flex-col overflow-hidden rounded-lg bg-[var(--color-bg)] ${frame}`}>
      <div className="sticky top-0 z-30 flex shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2">
        <div className="flex items-center gap-2">
          <ItsmBackButton href="/itsp/form" label={t('itsm.design.formDesignerPage.backToForms')} />
          <div className="flex items-center gap-2.5">
            {detail?.can_edit ? (
              <EditableDesignerName name={detail.name} label={t('itsm.admin.formName')} fallback={t('itsm.design.formDesigner')} disabled={busy}
                onSave={async next => {
                  await api.renameForm(formId, next);
                  setDetail(current => current && { ...current, name: next });
                }} />
            ) : (
              <span className="text-sm font-medium text-[var(--color-text-1)]">{detail?.name || t('itsm.design.formDesigner')}</span>
            )}
            {latest ? <>
              <span className="rounded bg-[var(--color-fill-1)] px-2 py-0.5 text-xs font-medium text-[var(--color-text-2)]">V{latest.version_no}</span>
              <span className={`rounded px-2 py-0.5 text-xs font-medium ${latest.is_published ? 'bg-[var(--color-primary-bg-active)] text-[var(--color-primary)]' : 'bg-[var(--color-fill-1)] text-[var(--color-text-3)]'}`}>
                {latest.is_published ? t('itsm.design.publishedTag') : t('itsm.design.draft')}
              </span>
            </> : null}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="link" className="px-0 mr-1" onClick={() => setHistoryOpen(true)}>{t('itsm.design.history')}</Button>
          <Button onClick={() => setPreview((current) => !current)}>{preview ? t('itsm.design.backEdit') : t('itsm.design.previewForm')}</Button>
          <div className="mx-1 h-4 w-px bg-[var(--color-border)]" />
          <Button loading={busy} onClick={() => { void save(); }}>{t('itsm.design.saveDraft')}</Button>
          {detail?.can_publish && <Button type="primary" loading={busy} onClick={() => { void publish(); }}>{t('itsm.design.publishVersion')}</Button>}
        </div>
      </div>
      {preview ? (
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
          <FormRenderer schema={schema} fetchContext={{ preview: true, schema }} onSubmit={() => message.success(t('itsm.design.previewSubmitted'))} />
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[var(--color-bg)] px-3 pt-2">
          <div className="h-full min-h-0 overflow-hidden">
            <FormDesigner fields={fields} onChange={setFields} />
          </div>
        </div>
      )}
      <Drawer title={t('itsm.design.history')} open={historyOpen} onCancel={() => setHistoryOpen(false)}>
        {(detail?.versions || []).length ? (
          <div className="flex flex-col gap-2">
            {(detail?.versions || []).map((item) => (
              <div
                key={item.id}
                className="flex items-center justify-between rounded border border-[var(--color-border)] bg-[var(--color-fill-1)] px-3 py-2"
              >
                <span className="text-sm text-[var(--color-text-1)]">{t('itsm.design.versionLabel', undefined, { version: String(item.version_no) })}</span>
                <Tag color={item.is_published ? 'processing' : 'default'}>
                  {item.is_published ? t('itsm.design.publishedTag') : t('itsm.design.draft')}
                </Tag>
              </div>
            ))}
          </div>
        ) : (
          <Empty description={t('itsm.design.emptyHistory')} />
        )}
      </Drawer>
    </div>
  );
}
