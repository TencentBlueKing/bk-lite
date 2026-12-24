'use client';

import React from 'react';
import DetailListPanel from '@/app/alarm/components/detail-list-panel';
import MonitorObjectList from '@/app/alarm/components/monitor-object-list';
import MonitorSourceList from '@/app/alarm/components/monitor-source-list';
import type { MonitorObjectSnapshot } from '@/app/alarm/types/alarms';
import PersonFieldLabel from '@/app/alarm/components/person-field-label';
import { useTranslation } from '@/utils/i18n';

export interface AlarmBaseInfoDetail {
  content?: string | null;
  operator_user?: string | null;
  owners?: string[];
  notification_status?: string | null;
  notify_status?: string | null;
  resource_type?: string | null;
  resource_name?: string | null;
  monitor_objects?: MonitorObjectSnapshot[];
  push_source_ids?: string[];
  source_names?: string[];
  enrichment?: Record<string, unknown>;
}

export interface AlarmBaseInfoProps {
  detail: AlarmBaseInfoDetail;
}

const PLACEHOLDER = '--';

const AlarmBaseInfo: React.FC<AlarmBaseInfoProps> = ({ detail }) => {
  const { t } = useTranslation();
  const notifiedStateLabelMap = {
    not_notified: t('alarmCommon.notNotified'),
    success: t('alarmCommon.success'),
    failed: t('alarmCommon.failed'),
    partial_success: t('alarmCommon.partialSuccess'),
  };
  const notificationStatus =
    detail.notification_status || detail.notify_status || '';
  const hasMonitorObjects = Boolean(detail.monitor_objects?.length);
  const hasEnrichment = Boolean(
    detail.enrichment && Object.keys(detail.enrichment).length
  );

  const descriptionItems = [
    {
      key: 'content',
      label: t('alarms.content'),
      displayValue: (
        <div className="max-h-[100px] overflow-y-auto break-words">
          {detail.content || PLACEHOLDER}
        </div>
      ),
      copyable: false,
    },
    {
      key: 'operator',
      label: (
        <PersonFieldLabel
          label={t('alarmCommon.operator')}
          tip={t('alarms.operatorTip')}
        />
      ),
      value: detail.operator_user,
      copyable: false,
    },
    {
      key: 'owners',
      label: (
        <PersonFieldLabel
          label={t('alarms.owners')}
          tip={t('alarms.ownersTip')}
        />
      ),
      value: Array.isArray(detail.owners) && detail.owners.length ? detail.owners.join('、') : PLACEHOLDER,
      copyable: false,
    },
    {
      key: 'source_names',
      label: t('alarmCommon.ruleFields.source_names'),
      displayValue: <MonitorSourceList sources={detail.source_names} showCopy={false} />,
      copyValue: detail.source_names?.join('\n'),
    },
    {
      key: 'push_source_ids',
      label: t('alarmCommon.monitorSource'),
      displayValue: <MonitorSourceList sources={detail.push_source_ids} showCopy={false} />,
      copyValue: detail.push_source_ids?.join('\n'),
    },
    {
      key: 'notificationStatus',
      label: t('alarms.notificationStatus'),
      value:
        notifiedStateLabelMap[
          notificationStatus as keyof typeof notifiedStateLabelMap
        ] || PLACEHOLDER,
      copyable: false,
    },
    ...(hasMonitorObjects ? [] : [{
      key: 'objectType',
      label: t('alarms.objectType'),
      value: detail.resource_type,
      copyable: false,
    }]),
    {
      key: 'object',
      label: t('alarms.object'),
      value: detail.resource_name,
      displayValue: hasMonitorObjects ? (
        <MonitorObjectList objects={detail.monitor_objects || []} />
      ) : undefined,
      copyable: false,
    },
    ...(hasEnrichment ? [{
      key: 'enrichment',
      label: t('alarms.enrichment'),
      displayValue: (
        <pre className="max-h-[180px] overflow-auto whitespace-pre-wrap break-all text-xs">
          {JSON.stringify(detail.enrichment, null, 2)}
        </pre>
      ),
      copyable: false,
    }] : []),
  ];

  return (
    <DetailListPanel
      labelWidthClassName="w-36"
      placeholder={PLACEHOLDER}
      items={descriptionItems}
    />
  );
};

export default AlarmBaseInfo;
