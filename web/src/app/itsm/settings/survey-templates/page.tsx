'use client';

import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import { showItsmError } from '@/app/itsm/components/error-feedback';
import { Alert, App, Button, Checkbox, Input, Tag } from 'antd';
import { FieldTip } from '@/app/itsm/components/field-row';
import { useCallback, useEffect, useState } from 'react';
import { v4 as uuidv4 } from 'uuid';
import { useItsmApi } from '../../api/useItsmApi';
import { ItsmDrawer } from '../../components/interaction-surfaces';
import CustomTable from '../../components/itsm-list-table';
import { ItsmCreateButton, ItsmListToolbar, ItsmRowActions } from '../../components/list-controls';
import { ItsmListEntry } from '../../components/list-entry';
import type { SurveyQuestion, SurveyTemplateSnapshot } from '../../types';
import { useTranslation } from '@/utils/i18n';

interface Template extends SurveyTemplateSnapshot {
  id: number;
}

interface TemplateList {
  items: Template[];
  can_add?: boolean;
  can_edit?: boolean;
  can_delete?: boolean;
}

interface Editor extends SurveyTemplateSnapshot {
  id?: number;
}

export default function SurveyTemplatesPage() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const api = useItsmApi();
  const [data, setData] = useState<TemplateList>({ items: [] });
  const [keyword, setKeyword] = useState('');
  const [editor, setEditor] = useState<Editor | null>(null);
  const [nameError, setNameError] = useState('');
  const [questionErrors, setQuestionErrors] = useState<Record<string, string>>({});
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState('');

  const load = useCallback(async () => {
    setLoadError('');
    try {
      setData(await api.listResources('surveys') as unknown as TemplateList);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : t('itsm.settings.surveyTemplates.loadFailed'));
    } finally {
      setLoaded(true);
    }
  }, [api.listResources, t]);

  useEffect(() => {
    if (api.ready) void load();
  }, [api.ready, load]);

  const open = (template?: Template) => {
    setNameError('');
    setQuestionErrors({});
    if (!template) {
      setEditor({ name: '', questions: [] });
      return;
    }
    const questions = Array.isArray(template.questions) ? template.questions
      .filter(question => typeof question?.id === 'string' && typeof question.title === 'string')
      .map(({ id, title, required }) => ({ id, title, required: required === true })) : [];
    setEditor({ id: template.id, name: template.name, questions });
  };
  const readOnly = editor?.id !== undefined && !data.can_edit;
  const updateQuestion = (id: string, values: Partial<SurveyQuestion>) => {
    setEditor(current => current && { ...current, questions: current.questions.map(question => question.id === id ? { ...question, ...values } : question) });
  };
  const save = async () => {
    if (!editor || readOnly) return;
    const name = editor.name.trim();
    const questions = editor.questions.map(question => ({ ...question, title: question.title.trim() }));
    const nextNameError = name ? '' : t('itsm.settings.surveyTemplates.nameRequired');
    const nextQuestionErrors = Object.fromEntries(questions.filter(question => !question.title).map(question => [question.id, t('itsm.settings.surveyTemplates.questionRequired')]));
    setNameError(nextNameError);
    setQuestionErrors(nextQuestionErrors);
    if (nextNameError || Object.keys(nextQuestionErrors).length) return;
    const payload = { name, questions };
    if (editor.id === undefined) await api.createResource('surveys', payload);
    else await api.updateResource('surveys', editor.id, payload);
    setEditor(null);
    await load();
  };

  return <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-md bg-[var(--color-bg)] p-4">
    <ItsmListToolbar search={{ value: keyword, onChange: setKeyword, placeholder: t('itsm.settings.surveyTemplates.searchTemplates') }}
      filters={<FieldTip tip={t('itsm.settings.surveyTemplates.latestTemplateHint')} />}
      actions={data.can_add && <ItsmCreateButton onClick={() => open()} />} />
    {loadError && <Alert className="mb-3" type="error" showIcon message={loadError} action={<Button onClick={() => void load()}>{t('itsm.common.tryAgain')}</Button>} />}
    <CustomTable<Template> fill rowKey="id" queryKey={keyword} loading={!loaded}
      dataSource={data.items.filter(template => template.name.toLowerCase().includes(keyword.trim().toLowerCase()))}
      columns={[
        { title: t('itsm.settings.surveyTemplates.templateName'), key: 'name', render: (_, template) => <ItsmListEntry onClick={() => open(template)}>{template.name}</ItsmListEntry> },
        { title: t('itsm.settings.surveyTemplates.customQuestionCount'), key: 'count', render: (_, template) => Array.isArray(template.questions) ? template.questions.length : 0 },
        { title: t('itsm.settings.surveyTemplates.status'), key: 'active', render: (_, template) => template.id === data.items[0]?.id ? <Tag bordered={false} color="processing">{t('itsm.settings.surveyTemplates.currentTemplate')}</Tag> : '—' },
        { title: t('itsm.common.action'), key: 'actions', width: 160, fixed: 'right', render: (_, template) => <ItsmRowActions items={[
          { key: 'edit', label: t('itsm.common.edit'), kind: 'edit', hidden: !data.can_edit, onClick: () => open(template) },
          { key: 'delete', label: t('itsm.common.delete'), kind: 'delete', hidden: !data.can_delete, danger: true,
            confirm: { title: t('itsm.settings.surveyTemplates.deleteTitle'), content: template.name }, onClick: () => {
              void api.deleteResource('surveys', template.id).then(load)
                .catch(error => showItsmError(error, t('itsm.common.operationFailed'), message.error));
            } },
        ]} /> },
      ]} />
    <ItsmDrawer open={Boolean(editor)} width={640} formValue={editor} onCancel={() => setEditor(null)}
      onOk={readOnly ? undefined : save} title={readOnly ? t('itsm.settings.surveyTemplates.viewTitle') : editor?.id ? t('itsm.settings.surveyTemplates.editTitle') : t('itsm.settings.surveyTemplates.newTitle')}>
      {editor && <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <span className="leading-5 text-[var(--color-text-2)]">
            <span className="mr-1 text-[var(--color-fail)]" aria-hidden="true">*</span>
            {t('itsm.settings.surveyTemplates.templateName')}
          </span>
          <Input aria-label={t('itsm.settings.surveyTemplates.templateName')} value={editor.name} maxLength={128} disabled={readOnly} status={nameError ? 'error' : undefined}
            onChange={event => { setNameError(''); setEditor({ ...editor, name: event.target.value }); }} />
          {nameError && <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{nameError}</p>}
        </div>
        <div className="flex flex-col gap-3">
          <div className="flex min-h-8 items-center justify-between gap-3">
            <span className="leading-5 text-[var(--color-text-2)]">{t('itsm.settings.surveyTemplates.questions')}</span>
            {!readOnly && <Button type="text" size="small" className="shrink-0 px-1" icon={<PlusOutlined />} aria-label={t('itsm.settings.surveyTemplates.addQuestion')} disabled={editor.questions.length >= 20}
              onClick={() => setEditor({ ...editor, questions: [...editor.questions, { id: uuidv4(), title: '', required: false }] })}>{t('itsm.settings.surveyTemplates.addQuestion')}</Button>}
          </div>
          {editor.questions.map((question, index) => <div key={question.id}
            className="flex flex-wrap items-center gap-3 rounded-lg bg-[var(--color-fill-1)] p-3">
            <label className="flex min-w-48 flex-1 flex-col gap-2">
              <span>
                <span className="mr-1 text-[var(--color-fail)]" aria-hidden="true">*</span>
                {t('itsm.settings.surveyTemplates.questionNumber', undefined, { index: index + 1 })}
              </span>
              <Input aria-label={t('itsm.settings.surveyTemplates.questionNumber', undefined, { index: index + 1 })} value={question.title} maxLength={200} disabled={readOnly} status={questionErrors[question.id] ? 'error' : undefined}
                onChange={event => { setQuestionErrors(current => ({ ...current, [question.id]: '' })); updateQuestion(question.id, { title: event.target.value }); }} />
              {questionErrors[question.id] && <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{questionErrors[question.id]}</p>}
            </label>
            <Checkbox checked={question.required} disabled={readOnly} aria-label={t('itsm.settings.surveyTemplates.questionRequired', undefined, { index: index + 1 })}
              onChange={event => updateQuestion(question.id, { required: event.target.checked })}>{t('itsm.settings.surveyTemplates.required')}</Checkbox>
            {!readOnly && <Button type="text" danger icon={<DeleteOutlined />} aria-label={t('itsm.settings.surveyTemplates.deleteQuestion', undefined, { index: index + 1 })}
              onClick={() => setEditor({ ...editor, questions: editor.questions.filter(item => item.id !== question.id) })} />}
          </div>)}
        </div>
      </div>}
    </ItsmDrawer>
  </div>;
}
