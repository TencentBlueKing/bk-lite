'use client';

import { tableColumn } from '@/components/custom-table/tableColumn';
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
      tableColumn('name', t('settings.enrichmentName'), {
        width: 200,
      }),
      tableColumn('provider_type', t('settings.enrichmentProvider'), {
        width: 120,
      }),
      tableColumn('namespace', t('settings.enrichmentNamespace'), {
        width: 140,
        render: (val: string, row: EnrichmentRuleListItem) =>
          val || row.provider_type,
      }),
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
      tableColumn('created_at', t('settings.assignCreateTime'), {
        width: 180,
        render: (val: string) =>
          convertToLocalizedTime(val, 'YYYY-MM-DD HH:mm:ss'),
      }),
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
