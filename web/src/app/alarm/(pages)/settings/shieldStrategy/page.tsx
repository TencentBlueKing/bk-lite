'use client';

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
import { formatSuppressionTime, shieldRuntimeColor, shieldRuntimeLabelKey } from '@/app/alarm/utils/shieldDisplay';

const ShieldStrategy: React.FC = () => {
  const { t } = useTranslation();
  const { userList } = useCommon();
  const { getShieldList, deleteShield, patchShield } = useSettingApi();
  const { convertToLocalizedTime } = useLocalizedTime();
  const creators = userList as UserDisplayItem[];

  const columns = useMemo(() => [
    {
      title: t('settings.assignName'),
      dataIndex: 'name',
      key: 'name',
      width: 150,
    },
    {
      title: t('settings.assignTime'),
      key: 'suppression_time',
      width: 280,
      render: (_: unknown, row: AlertShieldListItem) => formatSuppressionTime(row.suppression_time, t),
    },
    {
      title: t('settings.shieldDisplay.runtimeStatus'),
      dataIndex: 'runtime_status',
      key: 'runtime_status',
      width: 110,
      render: (val: string) => {
        const labelKey = shieldRuntimeLabelKey(val);
        return (
          <span style={{ color: shieldRuntimeColor(val) }}>
            {labelKey ? t(labelKey) : '--'}
          </span>
        );
      },
    },
    {
      title: t('settings.shieldDisplay.enableStatus'),
      dataIndex: 'enableStatus',
      key: 'enableStatus',
      width: 100,
      render: (_: unknown, row: AlertShieldListItem) => (
        row.is_active ? (
          <span style={{ color: STATUS_TEXT.ACTIVE_GREEN }}>{t('settings.shieldDisplay.enabled')}</span>
        ) : (
          <span style={{ color: STATUS_TEXT.INACTIVE_RED }}>{t('settings.shieldDisplay.disabled')}</span>
        )
      ),
    },
    {
      title: t('settings.shieldDisplay.creator'),
      dataIndex: 'created_by',
      key: 'created_by',
      width: 160,
      render: (val: string) => formatUserDisplayName(val, creators),
    },
    {
      title: t('settings.assignCreateTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 180,
      render: (val: string) => {
        return convertToLocalizedTime(val, 'YYYY-MM-DD HH:mm:ss');
      },
    },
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
