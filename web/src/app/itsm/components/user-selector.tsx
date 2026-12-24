'use client';

import { Select } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { useItsmApi } from '../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';
import { formatUserName } from '@/utils/userDisplay';
import { useItsmRuntimeSettings } from '../settings/runtime-settings';

interface UserOption {
  label: string;
  value: string;
}

interface UserSelectorProps {
  id?: string;
  value?: string[];
  onChange?: (value: string[]) => void;
  multiple?: boolean;
  placeholder?: string;
  disabled?: boolean;
  ariaLabel?: string;
  status?: '' | 'error' | 'warning';
  allowClear?: boolean;
  className?: string;
  transfer?: { ticketId: number; taskId: number };
}

const PAGE_SIZE = 10;

export function UserSelector({ id, value = [], onChange, multiple = true, placeholder, disabled, ariaLabel, status, allowClear = false, className, transfer }: UserSelectorProps) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const { settings } = useItsmRuntimeSettings();
  const [opened, setOpened] = useState(false);
  const [options, setOptions] = useState<UserOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const pageRef = useRef(1);
  const totalRef = useRef(0);
  const keywordRef = useRef('');
  const loadingRef = useRef(false);
  const requestRef = useRef(0);

  const load = (page: number, keyword: string, append: boolean) => {
    if (!api.ready || loadingRef.current) {
      return;
    }
    const requestId = requestRef.current + 1;
    requestRef.current = requestId;
    loadingRef.current = true;
    setLoading(true);
    setFailed(false);
    if (transfer && !append) setOptions([]);
    const request = transfer
      ? api.searchTransferCandidates(transfer.ticketId, transfer.taskId, keyword, page)
      : api.searchUsers(keyword, page);
    void request.then((data) => {
      if (requestId !== requestRef.current) {
        return;
      }
      const payload = data as { items?: Array<{ username: string; display_name: string }>; count?: number };
      const rows = (payload.items || []).map((item) => ({
        label: formatUserName({ id: item.username, username: item.username, display_name: item.display_name }),
        value: item.username,
      }));
      totalRef.current = payload.count || 0;
      pageRef.current = page;
      keywordRef.current = keyword;
      setOptions((current) => {
        const merged = append ? [...current, ...rows.filter((row) => !current.some((item) => item.value === row.value))] : rows;
        const selected = value
          .filter((item) => !merged.some((row) => row.value === item))
          .map((item) => ({ label: item, value: item }));
        return [...selected, ...merged];
      });
    }).catch(() => {
      if (requestId === requestRef.current) setFailed(true);
    }).finally(() => {
      if (requestId === requestRef.current) {
        loadingRef.current = false;
        setLoading(false);
      }
    });
  };

  useEffect(() => {
    if (!api.ready || !opened || disabled) {
      return;
    }
    load(1, '', false);
  }, [api.ready, api.searchUsers, api.searchTransferCandidates, opened, disabled]);

  const emptyText = transfer
    ? (failed ? t('itsm.userSelector.transferLoadFailed') : t('itsm.userSelector.noTransferCandidates'))
    : t('itsm.admin.noUsers');

  return (
    <Select
      id={id}
      aria-label={ariaLabel}
      status={status}
      allowClear={allowClear}
      mode={multiple ? 'multiple' : undefined}
      showSearch
      className={['w-full', className].filter(Boolean).join(' ')}
      placeholder={placeholder || t('itsm.admin.searchUser')}
      disabled={disabled}
      value={multiple ? value : value[0]}
      options={settings.user_display === 'username' ? options.map(option => ({ ...option, label: option.value })) : options}
      loading={loading}
      filterOption={false}
      onOpenChange={open => { if (transfer || open) setOpened(open); }}
      onSearch={(text) => {
        loadingRef.current = false;
        load(1, text.trim(), false);
      }}
      onPopupScroll={(event) => {
        const target = event.target as HTMLElement;
        if (loadingRef.current || pageRef.current * PAGE_SIZE >= totalRef.current) {
          return;
        }
        if (target.scrollTop + target.clientHeight < target.scrollHeight - 8) {
          return;
        }
        load(pageRef.current + 1, keywordRef.current, true);
      }}
      onChange={(next) => {
        const picked = Array.isArray(next) ? next : next ? [String(next)] : [];
        onChange?.(picked.slice(0, multiple ? picked.length : 1));
      }}
      notFoundContent={loading ? t('itsm.admin.loadingUsers') : emptyText}
    />
  );
}

export { PAGE_SIZE };
