'use client';

import React, { useEffect, useState } from 'react';
import { Button } from 'antd';
import useApiClient from '@/utils/request';
import { useTranslation } from '@/utils/i18n';
import { useScreenAwareRouter } from '@/console-layout';
import { DashboardSectionLabel } from '../common/dashboard-components';

interface ApSummary {
  mode: string;
  instance_id: string;
  ap_object_id: number | null;
  total: number;
  normal: number;
  fault: number;
  other: number;
  nodata: number;
  states_available: boolean;
}

const EMPTY: ApSummary = {
  mode: 'hidden',
  instance_id: '',
  ap_object_id: null,
  total: 0,
  normal: 0,
  fault: 0,
  other: 0,
  nodata: 0,
  states_available: false,
};

export default function WirelessApSummary({
  instanceId,
  styles,
}: {
  instanceId?: string;
  styles: Record<string, string>;
}) {
  const { get } = useApiClient();
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const [summary, setSummary] = useState<ApSummary>(EMPTY);

  useEffect(() => {
    if (!instanceId) {
      setSummary(EMPTY);
      return;
    }
    let alive = true;
    get('/monitor/api/monitor_instance/wireless_ap_summary/', {
      params: { parent_instance_id: instanceId },
      suppressErrorNotification: true,
    })
      .then((data: ApSummary) => {
        if (alive) setSummary(data || EMPTY);
      })
      .catch(() => {
        if (alive) setSummary(EMPTY);
      });
    return () => {
      alive = false;
    };
  }, [get, instanceId]);

  if (!summary || summary.mode === 'hidden') return null;

  const openList = () => {
    if (!summary.ap_object_id || !summary.instance_id) return;
    const params = new URLSearchParams({
      objId: String(summary.ap_object_id),
      'vm_params.instance_id': summary.instance_id,
    });
    router.push(`/monitor/view?${params.toString()}`);
  };

  const message =
    summary.mode === 'unsupported'
      ? t('monitor.views.wirelessApUnsupported', '该型号未采集逐 AP 数据')
      : summary.mode === 'ac_no_data'
        ? t('monitor.views.wirelessApAcNoData', 'AC 无数据，AP 显示为无数据')
        : summary.mode === 'empty'
          ? t(
            'monitor.views.wirelessApEmpty',
            '尚未发现 AP。升级前接入的 AC 需要重新下发采集配置'
          )
          : '';

  return (
    <>
      <DashboardSectionLabel styles={styles}>
        {t('monitor.views.wirelessApSection', '接入点')}
      </DashboardSectionLabel>
      {message ? (
        <p className="mb-3 text-sm opacity-70">{message}</p>
      ) : (
        <div className="mb-3 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
          <Count label={t('monitor.views.wirelessApTotal', '总数')} value={summary.total} />
          <Count
            label={t('monitor.views.wirelessApNormal', '正常')}
            value={summary.states_available ? summary.normal : '--'}
          />
          <Count
            label={t('monitor.views.wirelessApFault', '离线/故障')}
            value={summary.states_available ? summary.fault : '--'}
          />
          <Count
            label={t('monitor.views.wirelessApOther', '其他')}
            value={summary.states_available ? summary.other : '--'}
          />
          <Count
            label={t('monitor.views.wirelessApNoData', '无数据')}
            value={summary.states_available ? summary.nodata : '--'}
          />
          {summary.ap_object_id ? (
            <Button type="link" className="px-0" onClick={openList}>
              {t('monitor.views.wirelessApList', 'AP 列表')}
            </Button>
          ) : null}
        </div>
      )}
    </>
  );
}

function Count({ label, value }: { label: string; value: number | string }) {
  return (
    <span>
      <span className="opacity-70">{label}</span>
      <span className="ml-2 font-medium">{value}</span>
    </span>
  );
}
