'use client';

import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useMemo } from 'react';
import OperateModal from './components/operateModal';
import RuleList from '../components/ruleList';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { AlertShieldListItem } from '@/app/alarm/types/settings';
import { useSettingApi } from '@/app/alarm/api/settings';
import { STATUS_TEXT } from '@/app/alarm/constants/colors';
import { useTranslation } from '@/utils/i18n';
import { useCommon } from '@/app/alarm/context/common';
import { formatUserDisplayName, UserDisplayItem } from '@/utils/userDisplay';
import { shieldRuntimeColor, shieldRuntimeLabelKey } from '@/app/alarm/utils/shieldDisplay';
import SuppressionTimeCell from './components/suppressionTimeCell';

const ShieldStrategy: React.FC = () => {
  const { t } = useTranslation();
  const { userList } = useCommon();
  const { getShieldList, deleteShield, patchShield } = useSettingApi();
  const { convertToLocalizedTime } = useLocalizedTime();
  const creators = userList as UserDisplayItem[];

  const columns = useMemo(() => [
    tableColumn('name', t('settings.assignName'), {
      width: 150,
    }),
    {
      title: t('settings.assignTime'),
      key: 'suppression_time',
      width: 280,
      render: (_: unknown, row: AlertShieldListItem) => <SuppressionTimeCell value={row.suppression_time} />,
    },
    tableColumn('runtime_status', t('settings.shieldDisplay.runtimeStatus'), {
      width: 110,
      render: (val: string) => {
        const labelKey = shieldRuntimeLabelKey(val);
        return (
          <span style={{ color: shieldRuntimeColor(val) }}>
            {labelKey ? t(labelKey) : '--'}
          </span>
        );
      },
    }),
    tableColumn('enableStatus', t('settings.shieldDisplay.enableStatus'), {
      width: 100,
      render: (_: unknown, row: AlertShieldListItem) => (
        row.is_active ? (
          <span style={{ color: STATUS_TEXT.ACTIVE_GREEN }}>{t('settings.shieldDisplay.enabled')}</span>
        ) : (
          <span style={{ color: STATUS_TEXT.INACTIVE_RED }}>{t('settings.shieldDisplay.disabled')}</span>
        )
      ),
    }),
    tableColumn('created_by', t('settings.shieldDisplay.creator'), {
      width: 160,
      render: (val: string) => formatUserDisplayName(val, creators),
    }),
    tableColumn('created_at', t('settings.assignCreateTime'), {
      width: 180,
      render: (val: string) => {
        return convertToLocalizedTime(val, 'YYYY-MM-DD HH:mm:ss');
      },
    }),
  ], [t, creators, convertToLocalizedTime]);

  return (
    <RuleList<AlertShieldListItem>
      title={t('settings.shieldStrategy')}
      content={t('settings.shieldStrategyMessage')}
      columns={columns}
      editor={OperateModal}
      fetchList={getShieldList}
      deleteItem={deleteShield}
      patchItem={patchShield}
    />
  );
};

export default ShieldStrategy;
