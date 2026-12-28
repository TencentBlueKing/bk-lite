'use client';

import React, { useRef } from 'react';
import { Input } from 'antd';
import type { InputProps, InputRef } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';

export type KeywordSearchSource = 'input' | 'clear';

export interface KeywordSearchProps extends Omit<InputProps, 'suffix' | 'prefix'> {
  onSearch?: (value: string, source?: KeywordSearchSource) => void;
  live?: boolean;
}

const isImeComposing = (
  event: React.KeyboardEvent<HTMLInputElement>,
  composing: boolean,
) => composing || event.nativeEvent.isComposing || event.keyCode === 229;

const KeywordSearch = React.forwardRef<InputRef, KeywordSearchProps>(({
  onSearch,
  onPressEnter,
  onClear,
  onCompositionStart,
  onCompositionEnd,
  allowClear = true,
  className = '',
  value,
  defaultValue,
  disabled,
  live = false,
  'aria-label': ariaLabel,
  placeholder,
  ...rest
}, ref) => {
  const { t } = useTranslation();
  const resolvedAriaLabel = ariaLabel
    || (typeof placeholder === 'string' ? placeholder : undefined);
  const composingRef = useRef(false);
  const innerRef = useRef<InputRef>(null);

  const setRefs = (node: InputRef | null) => {
    innerRef.current = node;
    if (typeof ref === 'function') {
      ref(node);
      return;
    }
    if (ref) {
      ref.current = node;
    }
  };

  const readValue = () => {
    if (typeof value === 'string' || typeof value === 'number') {
      return String(value);
    }
    return innerRef.current?.input?.value ?? String(defaultValue ?? '');
  };

  const submit = (next: string, source: KeywordSearchSource = 'input') => {
    if (disabled) {
      return;
    }
    onSearch?.(next, source);
  };

  return (
    <Input
      {...rest}
      ref={setRefs}
      value={value}
      defaultValue={defaultValue}
      disabled={disabled}
      allowClear={allowClear}
      className={className}
      placeholder={placeholder}
      aria-label={resolvedAriaLabel}
      onCompositionStart={(event) => {
        composingRef.current = true;
        onCompositionStart?.(event);
      }}
      onCompositionEnd={(event) => {
        composingRef.current = false;
        onCompositionEnd?.(event);
      }}
      onPressEnter={(event) => {
        onPressEnter?.(event);
        if (live || disabled || isImeComposing(event, composingRef.current)) {
          return;
        }
        submit((event.target as HTMLInputElement).value);
      }}
      onClear={() => {
        onClear?.();
        if (!live) {
          submit('', 'clear');
        }
      }}
      prefix={live ? <SearchOutlined aria-hidden="true" className="text-[var(--color-text-3)]" /> : undefined}
      suffix={live ? undefined : (
        <button
          type="button"
          aria-label={t('common.search', '搜索')}
          disabled={disabled}
          className="inline-flex cursor-pointer items-center border-0 bg-transparent p-0 text-[var(--color-text-3)] hover:text-[var(--color-primary)] disabled:cursor-not-allowed disabled:opacity-60"
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => submit(readValue())}
        >
          <SearchOutlined aria-hidden="true" />
        </button>
      )}
    />
  );
});

KeywordSearch.displayName = 'KeywordSearch';

export default KeywordSearch;
