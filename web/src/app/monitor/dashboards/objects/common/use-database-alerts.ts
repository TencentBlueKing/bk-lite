'use client';

import { useCallback, useEffect, useMemo, useRef, useState, type Key } from 'react';
import useMonitorApi from '@/app/monitor/api';
import type { TimeValuesProps } from '@/app/monitor/types';
import { selectProChartWindow } from '../../shared/utils/pro-chart-window';
import { hostAlertRailEvents, type HostAlertRailEvent } from '../host/layered/events-rail';
import { overviewHostAlertParams, readAlertCount } from '../host/layered/host-alert-list';

interface DatabaseAlertsOptions {
  instanceId: Key;
  tab: string;
  timeValues: TimeValuesProps;
  queryTimeRange: { startMs: number; endMs: number } | null;
  clearSelectionOnInstanceChange?: boolean;
}

export function useDatabaseAlerts({
  instanceId,
  tab,
  timeValues,
  queryTimeRange,
  clearSelectionOnInstanceChange
}: DatabaseAlertsOptions) {
  const { getMonitorAlert } = useMonitorApi();
  const instanceKey = String(instanceId || '');
  const [alertCount, setAlertCount] = useState<number | null>(null);
  const [alertEvents, setAlertEvents] = useState<HostAlertRailEvent[]>([]);
  const [eventsLoading, setEventsLoading] = useState(true);
  const [open, setOpen] = useState(false);
  const drawerOpen = useRef(open);
  drawerOpen.current = open;
  const [refreshKey, setRefreshKey] = useState(0);
  const [focusAlertId, setFocusAlertId] = useState('');
  const [seenInstance, setSeenInstance] = useState(instanceKey);
  if (instanceKey !== seenInstance) {
    setSeenInstance(instanceKey);
    setAlertCount(null);
    if (clearSelectionOnInstanceChange) {
      setAlertEvents([]);
      setFocusAlertId('');
    }
  }

  const onFocusAlert = useCallback((id: string) => {
    setFocusAlertId(id);
    setOpen(true);
    setRefreshKey((key) => key + 1);
  }, []);
  const onOpenAlerts = useCallback(() => onFocusAlert(''), [onFocusAlert]);

  // 同一时长滚动刷新时保留事件条。实例或时长变化时清空旧事件。
  const range = useMemo(
    () => selectProChartWindow(timeValues, queryTimeRange),
    [queryTimeRange, timeValues]
  );
  const windowKey = range ? `${range.startSec}|${range.endSec}` : '';
  const scope = `${instanceKey}|${range ? Math.round(range.endSec - range.startSec) : ''}`;
  const previousScope = useRef(scope);
  useEffect(() => {
    if (previousScope.current === scope) return;
    previousScope.current = scope;
    setAlertEvents([]);
    setEventsLoading(true);
  }, [scope]);

  useEffect(() => {
    if (tab !== 'overview') return;
    if (!instanceKey) {
      setAlertCount(null);
      setAlertEvents([]);
      setEventsLoading(false);
      return;
    }
    let active = true;
    getMonitorAlert(overviewHostAlertParams(instanceKey))
      .then((data) => {
        if (!active) return;
        setAlertEvents(hostAlertRailEvents(data?.results));
        setEventsLoading(false);
        // 打开抽屉后，概览的迟到响应不能覆盖抽屉计数。
        if (!drawerOpen.current) setAlertCount(readAlertCount(data, 0));
      })
      .catch(() => {
        if (!active) return;
        setAlertEvents([]);
        setEventsLoading(false);
        if (!drawerOpen.current) setAlertCount(null);
      });
    return () => {
      active = false;
    };
  }, [windowKey, getMonitorAlert, instanceKey, tab]);

  return {
    overview: { alertCount, alertsOpen: open, alertEvents, onOpenAlerts, onFocusAlert },
    eventsLoading,
    drawer: {
      open,
      refreshKey,
      instanceId: instanceKey,
      focusAlertId,
      onClose: () => setOpen(false),
      onCount: setAlertCount
    }
  };
}
