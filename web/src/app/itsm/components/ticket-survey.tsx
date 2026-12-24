'use client';

import { Button, Empty, Form, Input, Rate, message } from 'antd';
import { useState } from 'react';
import { showItsmError } from './error-feedback';
import type { SurveyResult, SurveySubmission, SurveyTemplateSnapshot } from '../types';
import { useTranslation } from '@/utils/i18n';

export function TicketSurveyPanel({ result, template, canSurvey, onSubmit }: {
  result?: SurveyResult | null;
  template?: SurveyTemplateSnapshot | null;
  canSurvey: boolean;
  onSubmit: (answers: SurveySubmission) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [submitting, setSubmitting] = useState(false);

  if (result) {
    return <div className="flex flex-col gap-3 py-3">
      <Rate disabled value={result.score} aria-label={t('itsm.ticketSurvey.score')} />
      <p className="break-words whitespace-pre-wrap">{result.comment || t('itsm.ticketSurvey.submitted')}</p>
      {!!result.answers?.length && <dl className="flex flex-col gap-3">
        {result.answers.map(answer => <div key={answer.id}>
          <dt className="text-xs text-[var(--color-text-3)]">{answer.title}</dt>
          <dd className="mt-1 break-words whitespace-pre-wrap">{answer.value}</dd>
        </div>)}
      </dl>}
    </div>;
  }

  if (!canSurvey) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('itsm.ticketSurvey.requesterOnlyAfterCompletion')} />;
  }

  const submit = async (submission: SurveySubmission) => {
    setSubmitting(true);
    try {
      await onSubmit(submission);
    } catch (reason) {
      showItsmError(reason, t('itsm.ticketSurvey.submitFailed'), message.error);
    } finally {
      setSubmitting(false);
    }
  };

  return <Form<SurveySubmission> layout="vertical" disabled={submitting} initialValues={{ score: 5, comment: '' }}
    onFinish={submit} className="max-w-xl py-3">
    {template?.name && <h3 className="mb-4 text-sm font-medium">{template.name}</h3>}
    <Form.Item name="score" label={t('itsm.ticketSurvey.score')} rules={[{ required: true, message: t('itsm.ticketSurvey.chooseScore') }]}>
      <Rate allowClear={false} aria-label={t('itsm.ticketSurvey.score')} />
    </Form.Item>
    {template?.questions.map(question => <Form.Item key={question.id} name={['answers', question.id]} label={question.title}
      rules={question.required ? [{ required: true, whitespace: true, message: t('itsm.ticketSurvey.answerRequired') }] : []}>
      <Input.TextArea maxLength={1000} rows={2} />
    </Form.Item>)}
    <Form.Item name="comment" label={t('itsm.ticketSurvey.comment')}>
      <Input.TextArea placeholder={t('itsm.ticketSurvey.commentPlaceholder')} maxLength={500} rows={3} />
    </Form.Item>
    <Button type="primary" htmlType="submit" loading={submitting}>{t('itsm.ticketSurvey.submit')}</Button>
  </Form>;
}
