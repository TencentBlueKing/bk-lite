'use client';

import React, { useMemo } from 'react';
import OperateModal from './components/operateModal';
import RuleList from '../components/ruleList';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { EnrichmentRuleListItem } from '@/app/alarm/types/settings';
import { useSettingApi } from '@/app/alarm/api/settings';
import { STATUS_TEXT } from '@/app/alarm/constants/colors';
import { useTranslation } from '@/utils/i18n';

const AlertEnrichment: React.FC = () => {
  const { t } = useTranslation();
  const { getEnrichmentList, deleteEnrichment, patchEnrichment } = useSettingApi();
  const { convertToLocalizedTime } = useLocalizedTime();

  const columns = useMemo(
    () => [
      {
        title: t('settings.enrichmentName'),
        dataIndex: 'name',
        key: 'name',
        width: 200,
      },
      {
        title: t('settings.enrichmentProvider'),
        dataIndex: 'provider_type',
        key: 'provider_type',
        width: 120,
      },
      {
        title: t('settings.enrichmentNamespace'),
        dataIndex: 'namespace',
        key: 'namespace',
        width: 140,
        render: (val: string, row: EnrichmentRuleListItem) =>
          val || row.provider_type,
      },
      {
        title: t('settings.assignStatus'),
        key: 'assignStatus',
        width: 100,
        render: (_: unknown, row: EnrichmentRuleListItem) =>
          row.is_active ? (
            <span style={{ color: STATUS_TEXT.ACTIVE_GREEN }}>
              {t('settings.effective')}
            </span>
          ) : (
            <span style={{ color: STATUS_TEXT.INACTIVE_RED }}>
              {t('settings.ineffective')}
            </span>
          ),
      },
      {
        title: t('settings.assignCreateTime'),
        dataIndex: 'created_at',
        key: 'created_at',
        width: 180,
        render: (val: string) =>
          convertToLocalizedTime(val, 'YYYY-MM-DD HH:mm:ss'),
      },
    ],
    [t, convertToLocalizedTime]
  );

  return (
    <RuleList<EnrichmentRuleListItem>
      title={t('settings.enrichmentTitle')}
      content={t('settings.enrichmentMessage')}
      columns={columns}
      editor={OperateModal}
      fetchList={getEnrichmentList}
      deleteItem={deleteEnrichment}
      patchItem={patchEnrichment}
    />
  );
};

export default AlertEnrichment;
