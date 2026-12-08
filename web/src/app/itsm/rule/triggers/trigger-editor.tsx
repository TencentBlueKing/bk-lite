'use client';

import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, PlusOutlined, QuestionCircleOutlined } from '@ant-design/icons';
import { Alert, Button, ConfigProvider, Input, Radio, Select, Tooltip } from 'antd';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { FieldRow } from '@/app/itsm/components/field-row';
import { ItsmDrawer } from '@/app/itsm/components/interaction-surfaces';
import { ItsmInputError } from '@/app/itsm/components/error-feedback';
import { useTranslation } from '@/utils/i18n';
import { ConditionFields } from './condition-fields';
import { conditionFieldCatalog, type ConditionFieldCatalog } from './trigger-condition-fields';
import { TriggerNotification } from './trigger-notification';
import { mergeTriggerPages, savedTriggerChoices, type TriggerOptionsQuery } from './trigger-option-pages';
import {
  buildTriggerPayload, newCondition, newConditionGroup, newTriggerAction, newTriggerNotice, readTriggerDraft,
  TRIGGER_ACTIONS, TRIGGER_EVENTS, TRIGGER_SCOPES,
  type ConditionGroupDraft, type ScopeMode, type TriggerDraft, type TriggerItem, type TriggerOptions,
} from './trigger-config';

type Payload = ReturnType<typeof buildTriggerPayload>;
interface SectionProps { title: string; tip?: string; extra?: ReactNode; children?: ReactNode }
const parameterLabels = { tag: 'triggerTagName', status: 'triggerTargetStatus' } as const;
const fieldLabel = 'text-sm leading-5 text-[var(--color-text-2)]';

function HintTip({ tip }: { tip: string }) {
  return <Tooltip title={<span className="whitespace-pre-line">{tip}</span>}>
    <button type="button" aria-label={tip} className="ms-1 inline-flex cursor-help border-0 bg-transparent p-0 text-sm leading-none text-[var(--color-text-3)]" onClick={event => event.preventDefault()}>
      <QuestionCircleOutlined />
    </button>
  </Tooltip>;
}

function Section({ title, tip, extra, children }: SectionProps) {
  return <section className="flex flex-col gap-3">
    <div className="flex min-h-8 items-center justify-between gap-3">
      <h3 className="m-0 inline-flex items-center text-sm font-medium leading-5 text-[var(--color-text-1)]">
        {title}
        {tip ? <HintTip tip={tip} /> : null}
      </h3>
      {extra}
    </div>
    {children}
  </section>;
}

interface GroupProps {
  group: ConditionGroupDraft;
  change: (group: ConditionGroupDraft) => void;
  catalog: ConditionFieldCatalog;
  depth?: number;
  position?: string;
  onRemove?: () => void;
}

function ConditionGroup({ group, change, catalog, depth = 0, position = '', onRemove }: GroupProps) {
  const { t } = useTranslation();
  const hasRows = group.items.length > 0;
  const surface = depth % 2 === 0
    ? 'rounded-lg bg-[var(--color-fill-1)] p-3'
    : 'rounded-md bg-[var(--color-bg)] p-3';
  return <div className={`flex min-w-0 flex-col gap-3 ${surface}`}>
    <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
      {hasRows && <Radio.Group aria-label={t('itsm.rule.triggerMatchMode')} value={group.logic}
        options={[{ value: 'and', label: t('itsm.rule.triggerMatchAll') }, { value: 'or', label: t('itsm.rule.triggerMatchAny') }]}
        onChange={event => change({ ...group, logic: event.target.value })} />}
      <div className="ml-auto flex shrink-0 items-center gap-1">
        <Button type="text" size="small" className="px-1" icon={<PlusOutlined />} aria-label={t('itsm.rule.triggerAddCondition')}
          onClick={() => change({ ...group, items: [...group.items, newCondition()] })}>
          {t('itsm.rule.triggerAddCondition')}
        </Button>
        {depth < 2 && hasRows && <Button type="text" size="small" className="px-1" icon={<PlusOutlined />} aria-label={t('itsm.rule.triggerAddConditionGroup')}
          onClick={() => change({ ...group, items: [...group.items, newConditionGroup([newCondition()])] })}>
          {t('itsm.rule.triggerAddConditionGroup')}
        </Button>}
        {onRemove && <Button type="text" size="small" icon={<DeleteOutlined />} aria-label={t('itsm.rule.triggerRemoveCondition', undefined, { position })}
          onClick={onRemove} />}
      </div>
    </div>
    {hasRows && <ul className="m-0 flex list-none flex-col gap-3 p-0">
      {group.items.map((row, index) => {
        const rowPosition = position ? `${position}.${index + 1}` : String(index + 1);
        const update = (next: ConditionGroupDraft['items'][number]) => change({
          ...group, items: group.items.map(item => item.id === row.id ? next : item),
        });
        const remove = () => change({ ...group, items: group.items.filter(item => item.id !== row.id) });
        if (row.kind === 'group') {
          return <li key={row.id}>
            <ConditionGroup group={row} change={update} catalog={catalog} depth={depth + 1} position={rowPosition} onRemove={remove} />
          </li>;
        }
        return <li className="flex items-end gap-2" key={row.id}>
          <ConditionFields row={row} change={update} position={rowPosition} catalog={catalog} />
          <Button type="text" icon={<DeleteOutlined />} aria-label={t('itsm.rule.triggerRemoveCondition', undefined, { position: rowPosition })}
            onClick={remove} />
        </li>;
      })}
    </ul>}
  </div>;
}

interface TriggerEditorProps {
  item?: TriggerItem;
  getOptions: (query: TriggerOptionsQuery) => Promise<TriggerOptions>;
  onCancel: () => void;
  onSave?: (payload: Payload) => Promise<void>;
}

export function TriggerEditor({ item, getOptions, onCancel, onSave }: TriggerEditorProps) {
  const { t } = useTranslation();
  const readOnly = !onSave;
  const [draft, setDraft] = useState(() => readTriggerDraft(item));
  const [nameError, setNameError] = useState('');
  const [choices, setChoices] = useState<TriggerOptions | null>(null);
  const [choicesError, setChoicesError] = useState(false);
  const [loadingChoices, setLoadingChoices] = useState(true);
  const [page, setPage] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [selected] = useState(() => savedTriggerChoices(draft, item));
  const optionsRequest = useRef<{ page: number; attempt: number; load: typeof getOptions; promise: Promise<TriggerOptions> } | null>(null);

  useEffect(() => {
    let active = true;
    const cached = optionsRequest.current;
    if (!cached || cached.attempt !== attempt || cached.page !== page || cached.load !== getOptions) {
      optionsRequest.current = { page, attempt, load: getOptions, promise: getOptions({ page, ...(page === 1 && { selected }) }) };
    }
    void optionsRequest.current?.promise.then(result => {
      if (active) setChoices(previous => page === 1 || !previous ? result : mergeTriggerPages(previous, result));
    }).catch(() => {
      if (active) setChoicesError(true);
    }).finally(() => {
      if (active) setLoadingChoices(false);
    });
    return () => { active = false; };
  }, [getOptions, attempt, page, selected]);

  const catalog = useMemo(() => conditionFieldCatalog(choices, draft.scope), [choices, draft.scope]);
  const patch = (changes: Partial<TriggerDraft>) => setDraft(current => ({ ...current, ...changes }));

  const save = async () => {
    if (!draft.name.trim()) {
      setNameError(t('itsm.rule.triggerNameRequired'));
      return;
    }
    setNameError('');
    const payload = (() => {
      try {
        return buildTriggerPayload(draft);
      } catch (error) {
        throw new ItsmInputError(t(error instanceof Error ? error.message : 'itsm.rule.triggerValidationFailed'));
      }
    })();
    if (payload.config.actions.some(action => action.type === 'status' && !choices?.statuses.some(status => status.key === action.value))) {
      throw new ItsmInputError(t('itsm.rule.triggerStatusRequired'));
    }
    await onSave?.(payload);
  };

  const scopedFieldHint = draft.when.items.length > 0 && draft.scope.mode === 'include' && !catalog.formFields.length && choices
    ? t(TRIGGER_SCOPES.some(({ key }) => draft.scope[key]?.length) ? 'itsm.rule.triggerNoScopedFields' : 'itsm.rule.triggerFieldScopeHint')
    : '';
  const conditionTip = [t('itsm.rule.triggerConditionHint'), draft.when.items.length ? t('itsm.rule.triggerFieldCatalogHint') : '', scopedFieldHint].filter(Boolean).join('\n');
  const title = item ? (readOnly ? t('itsm.rule.viewTrigger') : t('itsm.rule.editTrigger')) : t('itsm.rule.newTrigger');
  const addCondition = () => patch({ when: { ...draft.when, items: [...draft.when.items, newCondition()] } });
  const form = (
    <div className="flex flex-col gap-6 text-sm">
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
        <FieldRow label={t('itsm.portal.name')} required error={nameError || undefined}>
          <Input aria-label={t('itsm.portal.name')} status={nameError ? 'error' : undefined} value={draft.name} maxLength={128}
            onChange={event => { setNameError(''); patch({ name: event.target.value }); }} />
        </FieldRow>
        <FieldRow label={t('itsm.rule.event')} tip={draft.event === 'ticket_end' ? t('itsm.rule.triggerEndHint') : undefined}>
          <Select className="w-full" aria-label={t('itsm.rule.event')} value={draft.event}
            options={TRIGGER_EVENTS.map(value => ({ value, label: t(`itsm.rule.${value}`) }))}
            onChange={event => patch({ event })} />
        </FieldRow>
      </div>
      {choicesError && <Alert type="error" showIcon message={t('itsm.rule.triggerOptionsFailed')}
        action={<Button size="small" disabled={false} onClick={() => {
          setChoicesError(false);
          setLoadingChoices(true);
          setAttempt(current => current + 1);
        }}>
          {t('common.retry')}
        </Button>} />}
      {choices?.has_more && !choicesError && <Button size="small" disabled={loadingChoices} loading={loadingChoices}
        onClick={() => { setLoadingChoices(true); setPage(current => current + 1); }}>
        {t('itsm.rule.triggerLoadMoreOptions')}
      </Button>}
      <Section title={t('itsm.rule.triggerScope')} tip={draft.scope.mode === 'all' ? undefined : t('itsm.rule.triggerScopeHint')}>
        <Radio.Group aria-label={t('itsm.rule.triggerScope')} value={draft.scope.mode}
          options={(['all', 'include', 'exclude'] satisfies ScopeMode[]).map(value => ({
            value, label: t(`itsm.rule.triggerScope_${value}`),
          }))}
          onChange={event => patch({ scope: { ...draft.scope, mode: event.target.value } })} />
        {draft.scope.mode !== 'all' && <div className="grid grid-cols-1 gap-6 rounded-lg bg-[var(--color-fill-1)] p-3 sm:grid-cols-3">
          {TRIGGER_SCOPES.map(({ key, options, labelKey }) => <div className="flex min-w-0 flex-col gap-2" key={key}>
            <span className={fieldLabel}>{t(`itsm.rule.${labelKey}`)}</span>
            <Select mode="multiple" maxTagCount="responsive" className="w-full" aria-label={t(`itsm.rule.${labelKey}`)}
              showSearch optionFilterProp="label" placeholder={t('itsm.rule.triggerScopePlaceholder')}
              value={draft.scope[key] ?? []} loading={!choices && !choicesError} disabled={readOnly || !choices}
              options={choices?.[options].map(choice => ({ value: choice.id, label: choice.name }))}
              onChange={ids => patch({ scope: { ...draft.scope, [key]: ids } })} />
          </div>)}
        </div>}
      </Section>
      <Section title={t('itsm.rule.when')} tip={conditionTip} extra={draft.when.items.length === 0 && <Button type="text" size="small" className="px-1" icon={<PlusOutlined />}
        aria-label={t('itsm.rule.triggerAddCondition')} onClick={addCondition}>{t('itsm.rule.triggerAddCondition')}</Button>}>
        {draft.when.items.length > 0 && <ConditionGroup group={draft.when} change={when => patch({ when })} catalog={catalog} />}
      </Section>
      <Section title={t('itsm.rule.response')} tip={t('itsm.rule.triggerActionHint')} extra={<Button type="text" size="small" className="px-1" icon={<PlusOutlined />}
        aria-label={t('itsm.rule.triggerAddAction')} onClick={() => patch({ actions: [...draft.actions, newTriggerAction()] })}>
        {t('itsm.rule.triggerAddAction')}
      </Button>}>
        <ol className="m-0 flex list-none flex-col gap-4 p-0">
          {draft.actions.map((action, index) => {
            const position = index + 1;
            const parameterLabel = parameterLabels[action.type as keyof typeof parameterLabels];
            const parameter = t(parameterLabel ? `itsm.rule.${parameterLabel}` : 'itsm.rule.value');
            const update = (patch: Partial<typeof action>) => setDraft(current => ({
              ...current, actions: current.actions.map(row => row.id === action.id ? { ...row, ...patch } : row),
            }));
            const move = (offset: number) => setDraft(current => {
              const actions = [...current.actions];
              const from = actions.findIndex(row => row.id === action.id);
              const to = from + offset;
              if (to < 0 || to >= actions.length) return current;
              [actions[from], actions[to]] = [actions[to], actions[from]];
              return { ...current, actions };
            });
            return <li key={action.id} className="flex flex-col gap-3">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                <div className="flex w-full min-w-0 flex-col gap-2 sm:w-52 sm:shrink-0">
                  <span className={fieldLabel}>{t('itsm.rule.triggerAction')} {position}</span>
                  <Select className="w-full" aria-label={`${t('itsm.rule.triggerAction')} ${position}`} value={action.type}
                    options={TRIGGER_ACTIONS.map(option => ({ value: option.value, label: t(`itsm.rule.${option.labelKey}`) }))}
                    onChange={type => update({ type, value: '', notice: type === 'notice' ? newTriggerNotice() : undefined })} />
                </div>
                {action.type !== 'notice' && <div className="flex min-w-0 flex-1 flex-col gap-2">
                  <span className={fieldLabel}>{parameter}</span>
                  {action.type === 'status'
                    ? <Select className="w-full" aria-label={`${parameter} ${position}`} value={action.value || undefined}
                      showSearch optionFilterProp="label" loading={!choices && !choicesError} disabled={readOnly || !choices}
                      options={choices?.statuses.map(status => ({ label: status.name, value: status.key }))}
                      onChange={value => update({ value })} />
                    : <Input aria-label={`${parameter} ${position}`} maxLength={64}
                      value={action.value} onChange={event => update({ value: event.target.value })} />}
                </div>}
                <div className={`flex shrink-0 gap-1 ${action.type === 'notice' ? 'sm:ml-auto' : ''}`}>
                  <Button type="text" icon={<ArrowUpOutlined />} disabled={readOnly || index === 0}
                    aria-label={t('itsm.rule.triggerMoveUp', undefined, { position })} onClick={() => move(-1)} />
                  <Button type="text" icon={<ArrowDownOutlined />} disabled={readOnly || position === draft.actions.length}
                    aria-label={t('itsm.rule.triggerMoveDown', undefined, { position })} onClick={() => move(1)} />
                  <Button type="text" icon={<DeleteOutlined />} disabled={readOnly || draft.actions.length === 1}
                    aria-label={t('itsm.rule.triggerRemoveAction', undefined, { position })}
                    onClick={() => patch({ actions: draft.actions.filter(row => row.id !== action.id) })} />
                </div>
              </div>
              {action.type === 'notice' && <div className="rounded-lg bg-[var(--color-fill-1)] p-3">
                <TriggerNotification action={action} position={position}
                  catalog={choices?.notice} scope={draft.scope} readOnly={readOnly} update={update} />
              </div>}
            </li>;
          })}
        </ol>
      </Section>
    </div>
  );

  return <ItsmDrawer open destroyOnHidden width="min(860px, 100vw)" title={title}
    formValue={draft} onCancel={onCancel} onOk={readOnly ? undefined : save}>
    <ConfigProvider componentDisabled={readOnly || undefined}>{form}</ConfigProvider>
  </ItsmDrawer>;
}
