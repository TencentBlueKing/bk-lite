'use client';

import React, {useCallback, useEffect, useId, useMemo, useRef, useState} from 'react';
import {Input, message as antMessage, Select} from 'antd';
import {ClockCircleOutlined, RightOutlined} from '@ant-design/icons';
import {useTranslation} from './host';
import {ChatMarkdown} from './Markdown';
import {UserChoiceOption, UserChoiceRequest} from './types';
import {isUserChoiceRequestClosed, normalizeUserChoiceOptions} from './userChoiceOptions';
import { useImeEnterGuard } from './imeKeyboard';

interface UserChoiceCardProps {
  request: UserChoiceRequest;
  token: string;
  onSubmit?: (choiceId: string, status: 'pending' | 'submitted' | 'timeout', selected: string[]) => void;
  onSendMessage?: (
    text: string,
    choice?: { choiceId: string; optionKey: string; selectedKeys?: string[] },
  ) => void | boolean | Promise<void | boolean>;
  readOnly?: boolean;
  locked?: boolean;
}

const UserChoiceCard: React.FC<UserChoiceCardProps> = ({ request, onSubmit, onSendMessage, readOnly = false, locked = false }) => {
  const { t } = useTranslation();
  const imeEnterGuard = useImeEnterGuard();
  const a2uiComponent = request.a2ui?.component || 'user-choice';
  const a2uiVersion = request.a2ui?.version || 'legacy';
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [dropdownValue, setDropdownValue] = useState('');
  const [textInput, setTextInput] = useState('');
  const [targetsExpanded, setTargetsExpanded] = useState(false);
  const targetsId = useId();
  const jobTargets = request.purpose === 'job_confirmation' ? request.job_targets : undefined;
  const title = jobTargets?.length
    ? request.title.replace(`\n已选目标：${jobTargets.join('、')}\n`, '\n')
    : request.title;
  const [submitting, setSubmitting] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const submittingRef = useRef(false);
  const confirmedRef = useRef(false);
  const [remainingSeconds, setRemainingSeconds] = useState(() => {
    if (!request.timeout_seconds) return 0;
    const elapsed = (Date.now() - request.received_at) / 1000;
    return Math.max(0, Math.floor(request.timeout_seconds - elapsed));
  });

  const choiceOptions = useMemo(
    () => normalizeUserChoiceOptions(request.options),
    [request.options],
  );

  const displayMode = useMemo(() => {
    if (request.display_hint === 'text') return 'text';
    if (choiceOptions.length === 0) return 'text';
    if (request.multiple) return 'checkbox';
    if (request.display_hint !== 'auto') return request.display_hint;
    return choiceOptions.length <= 8 ? 'buttons' : 'dropdown';
  }, [choiceOptions.length, request.display_hint, request.multiple]);

  useEffect(() => {
    if (request.status !== 'pending' || !request.timeout_seconds) return;
    const timer = setInterval(() => {
      const elapsed = (Date.now() - request.received_at) / 1000;
      const remaining = Math.max(0, Math.floor(request.timeout_seconds - elapsed));
      setRemainingSeconds(remaining);
      if (remaining <= 0) clearInterval(timer);
    }, 1000);
    return () => clearInterval(timer);
  }, [request.received_at, request.timeout_seconds, request.status]);

  const handleSubmit = useCallback(async (keys: string[], freeText = false) => {
    if (readOnly || locked || confirmedRef.current || submittingRef.current) return;
    if (keys.length < request.min_select) {
      antMessage.warning(t('chat.choiceMinSelect', undefined, { min: request.min_select }));
      return;
    }
    if (request.status !== 'pending' || (request.timeout_seconds > 0 && remainingSeconds <= 0)) return;
    confirmedRef.current = true;
    submittingRef.current = true;
    setConfirmed(true);
    setSubmitting(true);
    const labels = keys.map((key) => choiceOptions.find((option) => option.key === key)?.label || key);
    onSubmit?.(request.choice_id, 'submitted', keys);
    let started = true;
    try {
      const accepted = await (freeText
        ? onSendMessage?.(keys[0])
        : onSendMessage?.(labels.join(', '), {
          choiceId: request.choice_id,
          optionKey: keys[0] || '',
          ...(keys.length > 1 ? { selectedKeys: keys } : {}),
        }));
      if (accepted === false) started = false;
    } catch {
      started = true;
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
      if (!started) {
        confirmedRef.current = false;
        setConfirmed(false);
      }
    }
  }, [choiceOptions, request, onSubmit, onSendMessage, t, readOnly, locked, remainingSeconds]);

  const handleButtonClick = useCallback((key: string) => {
    handleSubmit([key]);
  }, [handleSubmit]);

  const handleConfirm = useCallback(() => {
    handleSubmit(selectedKeys);
  }, [handleSubmit, selectedKeys]);

  const handleCheckboxChange = useCallback((key: string) => {
    setSelectedKeys(prev => {
      if (prev.includes(key)) return prev.filter(k => k !== key);
      if (request.max_select > 0 && prev.length >= request.max_select) {
        antMessage.warning(t('chat.choiceMaxSelect', undefined, { max: request.max_select }));
        return prev;
      }
      return [...prev, key];
    });
  }, [request.max_select, t]);

  const handleDropdownChange = useCallback((value: string) => {
    setDropdownValue(value);
  }, []);

  const handleTextSubmit = useCallback(() => {
    const typed = textInput.trim();
    if (typed) {
      handleSubmit([typed], true);
      return;
    }
    if (dropdownValue) handleSubmit([dropdownValue]);
  }, [dropdownValue, handleSubmit, textInput]);

  const isPending = request.status === 'pending' && (!request.timeout_seconds || remainingSeconds > 0);
  const isCompleted = isUserChoiceRequestClosed(request.status);
  const selectedKeysOnCard = request.selected || [];
  const isStandaloneAction = (option: UserChoiceOption) => request.purpose === 'job_target' &&
    (option.key === '取消' || option.key === '指定其他主机');

  const renderOptionCard = (option: UserChoiceOption, isSelected: boolean, onClick: () => void) => (
    <button
      key={option.key}
      type="button"
      aria-pressed={request.multiple && !isStandaloneAction(option) ? isSelected : undefined}
      disabled={option.disabled || submitting || readOnly || locked || confirmed || isCompleted}
      onClick={onClick}
      className={[
        'flex w-full items-center gap-2 rounded-lg px-3.5 py-2 text-left text-[13px] text-[var(--color-text-1)] transition-all duration-150',
        isSelected
          ? 'border-[1.5px] border-[var(--color-primary)] bg-[var(--color-primary-light-1)]'
          : 'border border-[var(--color-border-1)] bg-[var(--color-bg-1)] hover:border-[var(--color-primary)] hover:bg-[var(--color-primary-light-1)]',
        option.disabled || submitting || readOnly || locked || confirmed || isCompleted ? 'cursor-not-allowed opacity-50' : 'cursor-pointer',
      ].join(' ')}
    >
      {request.multiple && !isStandaloneAction(option) && (
        <span className={[
          'flex h-4 w-4 shrink-0 items-center justify-center rounded transition-all duration-150',
          isSelected
            ? 'border-[1.5px] border-[var(--color-primary)] bg-[var(--color-primary)]'
            : 'border-[1.5px] border-[var(--color-border-2)] bg-transparent',
        ].join(' ')}>
          {isSelected && (
            <svg width="10" height="8" viewBox="0 0 10 8" fill="none">
              <path d="M1 4L3.5 6.5L9 1" stroke="white" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/>
            </svg>
          )}
        </span>
      )}
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 font-medium">
          {option.icon && <span>{option.icon}</span>}
          <span>{option.label}</span>
          {option.recommended && (
            <span className="rounded px-1.5 py-px text-[11px] font-medium text-[var(--color-primary)] bg-[var(--color-primary-light-1)]">{t('chat.choiceRecommend', '推荐')}</span>
          )}
        </div>
        {option.description && (
          <div className="mt-0.5 text-xs text-[var(--color-text-3)]">
            {option.description}
          </div>
        )}
      </div>
    </button>
  );

  const renderButtons = () => (
    <div className="flex flex-col gap-1.5">
      {choiceOptions.map(option =>
        renderOptionCard(option, false, () => handleButtonClick(option.key))
      )}
    </div>
  );

  const renderCheckboxes = () => {
    const canConfirm = selectedKeys.length >= request.min_select;
    const confirmDisabled = !canConfirm || submitting || locked || confirmed;
    return (
      <div className="flex flex-col gap-1.5">
        {choiceOptions.filter(option => !isStandaloneAction(option)).map(option =>
          renderOptionCard(
            option,
            selectedKeys.includes(option.key),
            () => handleCheckboxChange(option.key)
          )
        )}
        <button
          type="button"
          disabled={confirmDisabled}
          onClick={handleConfirm}
          className={[
            'mt-1 self-start rounded-md px-5 py-[7px] text-[13px] font-medium transition-all duration-150',
            confirmDisabled
              ? 'cursor-not-allowed border-none bg-[var(--color-fill-3)] text-[var(--color-text-3)]'
              : 'cursor-pointer border-none bg-[var(--color-primary)] text-white',
          ].join(' ')}
        >
          {submitting ? (
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden="true" className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent motion-reduce:animate-none" />
              {t('chat.choiceSubmitting', '正在提交选择...')}
            </span>
          ) : (
            t('chat.choiceConfirm')
          )}
        </button>
        {choiceOptions.filter(isStandaloneAction).map(option =>
          renderOptionCard(option, false, () => handleButtonClick(option.key))
        )}
      </div>
    );
  };

  const renderTextInput = () => {
    const canSubmit = !!textInput.trim() || !!dropdownValue;
    const confirmDisabled = !canSubmit || submitting || locked || confirmed;
    return (
      <div className="flex gap-2">
        <Input
          value={textInput}
          onChange={e => setTextInput(e.target.value)}
          onCompositionStart={imeEnterGuard.onCompositionStart}
          onCompositionEnd={imeEnterGuard.onCompositionEnd}
          onPressEnter={(e) => {
            if (!imeEnterGuard.shouldSubmitOnEnter(e)) {
              return;
            }
            handleTextSubmit();
          }}
          placeholder={t('chat.choiceTextPlaceholder', '输入你的回答...')}
          disabled={submitting || locked || confirmed}
          className="flex-1 rounded-lg"
        />
        <button
          type="button"
          disabled={confirmDisabled}
          onClick={handleTextSubmit}
          className={[
            'rounded-lg px-4 py-1 text-[13px] font-medium transition-all duration-150',
            confirmDisabled
              ? 'cursor-not-allowed border-none bg-[var(--color-fill-3)] text-[var(--color-text-3)]'
              : 'cursor-pointer border-none bg-[var(--color-primary)] text-white',
          ].join(' ')}
        >
          {submitting ? (
            <span aria-hidden="true" className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent motion-reduce:animate-none" />
          ) : t('chat.choiceConfirm', '确认')}
        </button>
      </div>
    );
  };

  const renderDropdown = () => (
    <Select
      size="middle"
      showSearch
      optionFilterProp="label"
      placeholder={t('chat.choicePlaceholder')}
      className="w-full"
      disabled={submitting || locked || confirmed}
      value={dropdownValue || undefined}
      onChange={handleDropdownChange}
      options={choiceOptions.map(option => ({
        value: option.key,
        label: option.label,
        disabled: option.disabled,
        title: option.description,
      }))}
      getPopupContainer={() => document.body}
      listHeight={320}
      popupMatchSelectWidth={false}
      styles={{ popup: { root: { zIndex: 11000 } } }}
    />
  );

  return (
    <div
      data-a2ui-component={a2uiComponent}
      data-a2ui-version={a2uiVersion}
      data-a2ui-event={request.a2ui?.event_name || 'user_choice_request'}
      className={[
        'relative my-2 max-w-[380px] rounded-xl border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-4 py-3.5',
        submitting ? 'pointer-events-none opacity-[0.72]' : 'opacity-100',
      ].join(' ')}
    >
      {submitting && (
        <div className="absolute inset-0 z-[1] flex items-center justify-center rounded-xl bg-[color-mix(in_srgb,var(--color-bg-1)_55%,transparent)]">
          <span
            role="status"
            aria-label={t('chat.choiceSubmitting', '正在提交选择...')}
            className="h-7 w-7 animate-spin rounded-full border-2 border-[var(--color-fill-3)] border-t-[var(--color-text-3)] motion-reduce:animate-none"
          />
        </div>
      )}

      {/* Title */}
      {/^ {0,3}(?:`{3,}|~{3,})/m.test(title) ? (
        <div className="mb-2.5 [&_pre]:max-h-48">
          <ChatMarkdown content={title} />
        </div>
      ) : (
        <div className="mb-2.5 whitespace-pre-wrap break-words text-[13px] font-semibold text-[var(--color-text-1)]">
          {title}
        </div>
      )}

      {!!jobTargets?.length && (
        <div className="mb-2.5 text-xs text-[var(--color-text-2)]">
          <button
            type="button"
            aria-controls={targetsId}
            aria-expanded={targetsExpanded}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded border-0 bg-transparent px-0 py-1 text-xs font-medium text-[var(--color-text-2)] hover:text-[var(--color-text-1)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)]"
            onClick={() => setTargetsExpanded((expanded) => !expanded)}
          >
            <RightOutlined aria-hidden="true" className={targetsExpanded ? 'rotate-90 text-[9px]' : 'text-[9px]'} />
            {t('chat.choiceJobTargets', undefined, { count: jobTargets.length })}
          </button>
          <ol id={targetsId} hidden={!targetsExpanded} tabIndex={0} className="my-1 max-h-40 list-decimal space-y-1 overflow-y-auto pl-6 pr-2">
            {jobTargets.map((target, index) => <li key={index} className="break-words">{target}</li>)}
          </ol>
        </div>
      )}

      {/* Description */}
      {request.description && (
        <div className="mb-2.5 whitespace-pre-wrap break-words text-xs text-[var(--color-text-3)]">
          {request.description}
        </div>
      )}

      {isCompleted && displayMode === 'dropdown' && (
        <Select
          size="middle"
          className="w-full"
          disabled
          open={false}
          value={selectedKeysOnCard[0]}
          options={choiceOptions.map(option => ({
            value: option.key,
            label: option.label,
          }))}
        />
      )}
      {isCompleted && (displayMode === 'buttons' || displayMode === 'checkbox') && choiceOptions.length > 0 && (
        <div className="flex flex-col gap-1.5">
          {choiceOptions.map((option) => renderOptionCard(
            option,
            selectedKeysOnCard.includes(option.key),
            () => undefined,
          ))}
        </div>
      )}
      {isCompleted && displayMode === 'text' && selectedKeysOnCard.length > 0 && (
        <div className="text-[13px] text-[var(--color-text-2)]">{selectedKeysOnCard.join('、')}</div>
      )}

      {/* Options */}
      {isPending && !readOnly && (
        <>
          {displayMode === 'buttons' && renderButtons()}
          {displayMode === 'dropdown' && renderDropdown()}
          {displayMode === 'checkbox' && renderCheckboxes()}
          {displayMode !== 'checkbox' && (
            <div className={choiceOptions.length > 0 && displayMode !== 'text' ? 'mt-2.5' : 'mt-0'}>
              {choiceOptions.length > 0 && displayMode !== 'text' && (
                <div className="mb-1.5 text-[11px] text-[var(--color-text-4)]">
                  {t('chat.choiceOrType', '或者自行输入')}
                </div>
              )}
              {renderTextInput()}
            </div>
          )}
        </>
      )}
      {isPending && readOnly && choiceOptions.length > 0 && (
        <div className="flex flex-col gap-1 text-[13px] text-[var(--color-text-2)]">
          {choiceOptions.map((option) => (
            <div key={option.key}>{option.label}</div>
          ))}
        </div>
      )}

      {isPending && !readOnly && request.timeout_seconds > 0 && remainingSeconds > 0 && (
        <div className={[
          'mt-2.5 flex items-center gap-1 text-[11px]',
          remainingSeconds <= 10 ? 'text-[var(--color-fail)]' : 'text-[var(--color-text-4)]',
        ].join(' ')}>
          <ClockCircleOutlined className="text-[11px]" />
          <span>{remainingSeconds}s</span>
        </div>
      )}
    </div>
  );
};

export default UserChoiceCard;
