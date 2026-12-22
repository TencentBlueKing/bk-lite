'use client';

import React, { useMemo } from 'react';
import dayjs from 'dayjs';
import OperateModal from './components/operateModal';
import RuleList from '../components/ruleList';
import UserAvatar from '@/components/user-avatar';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { STATUS_TEXT } from '@/app/alarm/constants/colors';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { AlertAssignListItem } from '@/app/alarm/types/settings';
import { useSettingApi } from '@/app/alarm/api/settings';
import { Tag, Tooltip } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { weekMap } from '@/app/alarm/constants/settings';
import { suppressionPeriodLabel, suppressionWeekdayLabel } from '@/app/alarm/utils/shieldDisplay';
import { useOperableGroupTree } from '@/hooks/useOperableGroupTree';
import {
  getNotificationTargetFormValue,
  getOrganizationTargetLabels,
} from './components/notificationTarget';

const AlertAssign: React.FC = () => {
  const { t } = useTranslation();
  const groupTree = useOperableGroupTree();
  const { getAssignmentList, deleteAssignment, patchAssignment } = useSettingApi();
  const { convertToLocalizedTime } = useLocalizedTime();

  const columns = useMemo(() => [
    {
      title: t('settings.assignName'),
      dataIndex: 'name',
      key: 'name',
      width: 150,
    },
    {
      title: t('settings.assignPersonnel'),
      dataIndex: 'personnel',
      key: 'personnel',
      width: 180,
      shouldCellUpdate: (
        prev: AlertAssignListItem,
        next: AlertAssignListItem
      ) =>
        prev?.personnel?.join(',') !== next?.personnel?.join(',') ||
        JSON.stringify(prev.config?.notification_target) !==
          JSON.stringify(next.config?.notification_target),
      render: (_: unknown, row: AlertAssignListItem) => {
        const target = getNotificationTargetFormValue(
          row.config?.notification_target,
          row.personnel,
        );
        if (target.target_type === 'user') {
          return target.personnel.length > 0 ? (
            <UserAvatar userName={target.personnel.join(',')} />
          ) : '--';
        }
        const labels = getOrganizationTargetLabels(
          groupTree,
          target.organization_ids,
          (id) =>
            t('settings.assignStrategy.invalidOrganization', undefined, {
              id: String(id),
            }),
        );
        return (
          <div className="flex flex-wrap gap-1">
            {labels.map((label) => (
              <Tag key={label}>
                <EllipsisWithTooltip
                  text={label}
                  className="max-w-[140px] overflow-hidden text-ellipsis whitespace-nowrap"
                />
              </Tag>
            ))}
            {target.include_children ? (
              <Tag>
                {t('settings.assignStrategy.includesChildren')}
              </Tag>
            ) : null}
          </div>
        );
      },
    },
    {
      title: t('settings.assignTime'),
      key: 'assignTime',
      width: 220,
      render: (_: unknown, row: AlertAssignListItem) => {
        const config = row.config as Record<string, unknown>;
        const type = config.type as string;
        const start_time = config.start_time as string;
        const end_time = config.end_time as string;
        const week_month = config.week_month as number[] | undefined;
        let label = suppressionPeriodLabel(type, t);

        const fmt = (time: string, pattern = 'HH:mm:ss') =>
          dayjs(time, pattern).format(pattern);

        if (type === 'one') {
          return `${fmt(start_time, 'YYYY-MM-DD HH:mm:ss')}-${fmt(end_time, 'YYYY-MM-DD HH:mm:ss')}`;
        } else if (type === 'week') {
          label += ` ${(week_month || []).map((d: number) => (
            suppressionWeekdayLabel(d, t, weekMap[d] || '')
          )).join(',')}`;
        } else if (type === 'month') {
          label += ` ${(week_month || []).map((d: number) => `${d}日`).join(',')}`;
        }
        return `${label} ${fmt(start_time)} - ${fmt(end_time)}`;
      },
    },
    {
      title: t('settings.assignStatus'),
      dataIndex: 'assignStatus',
      key: 'assignStatus',
      width: 100,
      render: (_: unknown, row: AlertAssignListItem) => {
        const { is_active } = row;
        return is_active ? (
          <span style={{ color: STATUS_TEXT.ACTIVE_GREEN }}>{t('settings.effective')}</span>
        ) : (
          <span style={{ color: STATUS_TEXT.INACTIVE_RED }}>
            {t('settings.ineffective')}
          </span>
        );
      },
    },
    {
      title: (
        <span className="inline-flex items-center gap-1">
          {t('settings.assignPriority')}
          <Tooltip title={t('settings.assignStrategy.priorityHelp')}>
            <QuestionCircleOutlined />
          </Tooltip>
        </span>
      ),
      dataIndex: 'priority',
      key: 'priority',
      width: 100,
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
  ], [t, groupTree, convertToLocalizedTime]);

  return (
    <RuleList<AlertAssignListItem>
      title={t('settings.alertAssign')}
      content={t('settings.assignStrategyMessage')}
      columns={columns}
      editor={OperateModal}
      fetchList={getAssignmentList}
      deleteItem={deleteAssignment}
      patchItem={patchAssignment}
    />
  );
};

export default AlertAssign;
