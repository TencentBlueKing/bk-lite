'use client';

import { useEffect, useState } from 'react';
import { Select, Spin } from 'antd';
import { useItsmApi } from '../api/useItsmApi';
import { useTranslation } from '@/utils/i18n';

export function TicketTagSelector({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useTranslation();
  const api = useItsmApi();
  const [keyword, setKeyword] = useState('');
  const [options, setOptions] = useState<{ value: string; label: string }[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    if (!api.ready) return;
    let active = true;
    setLoading(true); setError(false);
    const timer = window.setTimeout(() => {
      void api.searchTicketTags(keyword).then(result => {
        if (active) setOptions((result as { items: { name: string }[] }).items.map(item => ({ value: item.name, label: item.name })));
      }).catch(() => { if (active) { setOptions([]); setError(true); } }).finally(() => { if (active) setLoading(false); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [api.ready, api.searchTicketTags, keyword, refresh]);
  return <Select aria-label={t('itsm.ticketSocial.filterTags')} className="w-full" showSearch allowClear filterOption={false} placeholder={t('itsm.ticketSocial.searchTags')}
    value={value || undefined} options={options} loading={loading} onSearch={setKeyword} onChange={next => onChange(next || '')}
    onOpenChange={open => { if (open) setRefresh(current => current + 1); }}
    notFoundContent={loading ? <Spin size="small" /> : error ? t('itsm.ticketSocial.loadTagsFailed') : t('itsm.ticketSocial.noAvailableTags')} />;
}
