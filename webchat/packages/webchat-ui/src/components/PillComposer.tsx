'use client';

import React from 'react';
import { WC } from '../chrome';
import { useImeEnterGuard } from '../useImeEnterGuard';
import { useTranslator } from '../useTranslator';

export interface PillComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
  placeholder?: string;
  loading?: boolean;
  onCancel?: () => void;
  imageSlot?: React.ReactNode;
  leftExtra?: React.ReactNode;
  onPaste?: React.ClipboardEventHandler<HTMLInputElement>;
  userTextLimit?: number;
}

const COMPOSER_HEIGHT = 44;
const SIDE_CONTROL = 28;
const SIDE_GAP = 6;

export const PillComposer = React.memo(function PillComposer({
  value,
  onChange,
  onSubmit,
  placeholder,
  loading = false,
  onCancel,
  imageSlot,
  leftExtra,
  onPaste,
  userTextLimit,
}: PillComposerProps) {
  const t = useTranslator();
  const imeEnterGuard = useImeEnterGuard();
  const overUserTextLimit = userTextLimit != null && Array.from(value).length > userTextLimit;

  const submit = () => {
    const text = value.trim();
    if (!text || loading || overUserTextLimit) return;
    onSubmit(text);
  };

  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        height: COMPOSER_HEIGHT,
        width: '100%',
        paddingLeft: 10,
        paddingRight: 6,
        gap: SIDE_GAP,
        borderRadius: 9999,
        border: `1px solid ${WC.dockEdge}`,
        background: WC.white,
        boxSizing: 'border-box',
      }}
    >
      <div
        style={{
          flexShrink: 0,
          width: SIDE_CONTROL,
          height: SIDE_CONTROL,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: WC.muted,
          lineHeight: 0,
        }}
      >
        {imageSlot ?? (
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            style={{ display: 'block' }}
          >
            <rect x="3" y="3" width="18" height="18" rx="2" />
            <circle cx="8.5" cy="8.5" r="1.5" />
            <path d="M21 15l-5-5L5 21" />
          </svg>
        )}
      </div>
      {leftExtra ? (
        <div
          style={{
            flexShrink: 0,
            display: 'flex',
            alignItems: 'center',
            minWidth: 0,
          }}
        >
          {leftExtra}
        </div>
      ) : null}

      <input
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onPaste={onPaste}
        onCompositionStart={imeEnterGuard.onCompositionStart}
        onCompositionEnd={imeEnterGuard.onCompositionEnd}
        placeholder={placeholder ?? t('chat.inputPlaceholder', '请输入消息...')}
        disabled={loading}
        style={{
          display: 'block',
          boxSizing: 'border-box',
          flex: 1,
          minWidth: 0,
          height: '100%',
          margin: 0,
          padding: 0,
          border: 'none',
          outline: 'none',
          background: 'transparent',
          color: WC.botText,
          fontSize: 14,
          lineHeight: `${COMPOSER_HEIGHT}px`,
        }}
        onKeyDown={(event) => {
          if (!imeEnterGuard.handleEnterKey(event)) {
            return;
          }
          event.preventDefault();
          submit();
        }}
      />

      <button
        type="button"
        title={loading ? t('chat.stop', '停止') : t('chat.send', '发送')}
        disabled={!loading && overUserTextLimit}
        onClick={loading ? onCancel : submit}
        style={{
          flexShrink: 0,
          width: SIDE_CONTROL,
          height: SIDE_CONTROL,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          border: 'none',
          borderRadius: 9999,
          background: WC.indigo,
          color: WC.onPrimary,
          padding: 0,
          cursor: 'pointer',
          lineHeight: 0,
        }}
      >
        {loading ? (
          <span
            style={{
              display: 'block',
              width: 10,
              height: 10,
              borderRadius: 2,
              background: WC.onPrimary,
            }}
          />
        ) : (
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{ display: 'block' }}
          >
            <path d="M12 19V5M5 12l7-7 7 7" />
          </svg>
        )}
      </button>
    </div>
  );
});
