import type { Key } from 'react';
import type { TimeValuesProps } from '@/app/monitor/types';
import type { SearchParams } from '@/app/monitor/types/search';
import { calculateQueryStep } from '@/app/monitor/utils/queryStep';
import { buildSearchParams } from '../../../shared/utils/search-params';
import { freezeTimeValues } from '../../../shared/utils/time';
import { nginxCollectionIntervalSeconds } from '../rate-window';

/** 一次刷新共用的绝对窗口。相对时间只在航班开始时解析一次。 */
export interface NginxFlightWindow {
  timeValues: TimeValuesProps;
  startMs: number;
  endMs: number;
  stepSeconds: number;
}

export const freezeNginxFlightWindow = (
  timeValues: TimeValuesProps,
  intervalSeconds?: number
): NginxFlightWindow => {
  const frozen = freezeTimeValues(timeValues);
  const startMs = Number(frozen.timeRange[0]);
  const endMs = Number(frozen.timeRange[1]);
  const stepSeconds = calculateQueryStep(startMs, endMs, nginxCollectionIntervalSeconds(intervalSeconds));
  return { timeValues: frozen, startMs, endMs, stepSeconds };
};

/** 本航班每条查询都套同一份 start/end/step，不再各自现算时间范围。 */
export const nginxQueryParamsForFlight = (
  query: string,
  flightWindow: NginxFlightWindow,
  context: { monitorObjectId: Key; instanceId: Key },
  intervalSeconds?: number
): SearchParams => {
  const interval = nginxCollectionIntervalSeconds(intervalSeconds);
  const params = buildSearchParams(
    query,
    'none',
    [],
    [],
    flightWindow.timeValues,
    undefined,
    false,
    interval,
    context,
    interval
  );
  return {
    ...params,
    start: flightWindow.startMs,
    end: flightWindow.endMs,
    time: flightWindow.endMs,
    step: flightWindow.stepSeconds
  };
};
