'use client';

import { EditOutlined } from '@ant-design/icons';
import { showItsmError } from './error-feedback';
import { Input, message } from 'antd';
import { useRef, useState } from 'react';
import { useTranslation } from '@/utils/i18n';

interface Props {
  name: string;
  fallback: string;
  label: string;
  disabled?: boolean;
  maxLength?: number;
  prominent?: boolean;
  onSave: (name: string) => Promise<void>;
}

export function EditableDesignerName({ name, fallback, label, disabled, maxLength = 128, prominent, onSave }: Props) {
  const { t } = useTranslation();
  const [editName, setEditName] = useState<string | null>(null);
  const [renaming, setRenaming] = useState(false);
  const cancelRename = useRef(false);
  const rename = async () => {
    const next = editName?.trim();
    if (renaming) return;
    if (cancelRename.current || !next || next === name) {
      cancelRename.current = false;
      setEditName(null);
      return;
    }
    setRenaming(true);
    try {
      await onSave(next);
      setEditName(null);
    } catch (error) {
      showItsmError(error, t('itsm.designerName.renameFailed', undefined, { label }), message.error);
    } finally {
      setRenaming(false);
    }
  };
  return editName === null ? (
    <button type="button" aria-label={t('itsm.designerName.rename', undefined, { label })} title={name}
      className={`inline-flex max-w-[min(50vw,28rem)] cursor-pointer items-center gap-2 hover:text-[var(--color-primary)] disabled:cursor-not-allowed ${name ? 'text-[var(--color-text-1)]' : 'text-[var(--color-text-3)]'} ${prominent ? 'text-base font-semibold' : 'text-sm font-medium'}`}
      disabled={disabled} onClick={() => setEditName(name)}>
      <span className="truncate">{name || fallback}</span>
      <EditOutlined className={prominent ? 'text-sm' : undefined} />
    </button>
  ) : (
    <Input aria-label={label} autoFocus maxLength={maxLength} showCount value={editName} readOnly={renaming}
      style={{ width: 'min(50vw, 22rem)' }}
      onFocus={event => event.target.select()}
      onChange={event => setEditName(event.target.value)}
      onBlur={() => void rename()}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing || renaming) return;
        if (event.key === 'Enter' || event.key === 'Escape') {
          event.preventDefault();
          cancelRename.current = event.key === 'Escape';
          event.currentTarget.blur();
        }
      }} />
  );
}
