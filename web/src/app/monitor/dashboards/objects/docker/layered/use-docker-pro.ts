'use client';

import { useCallback, useEffect, useRef, useState, type Key } from 'react';
import useViewApi from '@/app/monitor/api/view';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import type { TimeValuesProps } from '@/app/monitor/types';
import { calculateQueryStep } from '@/app/monitor/utils/queryStep';
import { buildSearchParams, runWithConcurrency } from '../../../shared/utils';
import { selectProChartWindow } from '../../../shared/utils/pro-chart-window';
import { DOCKER_PRO_QUERY, type DockerProQueryKey } from './queries';
import { freshWindowSec, type Probe } from './reading';
import { readInstantSamples, readNamedSeries, readPoints, statusSeriesFromInstant, type NamedPoint, type NamedSeries } from './samples';
import {
  buildDockerProView,
  pinDockerQueryWindow,
  emptyPoints,
  emptyProbe,
  emptySeries,
  emptyStatus,
  type DockerProView,
  type PointsProbe,
  type SeriesProbe,
  type StatusSeriesProbe
} from './view';

interface DockerProArgs {
  instanceId: Key;
  monitorObjectId: Key;
  idValues: string[];
  instanceIdKeys: string[];
  timeValues: TimeValuesProps;
  queryTimeRange?: { startMs: number; endMs: number } | null;
  intervalSec?: number;
  reloadKey: number;
}

export type DockerProState =
  | { phase: 'loading'; view: null; retry: () => void }
  | { phase: 'ready'; view: DockerProView; retry: () => void };

const INSTANT_KEYS = [
  'runningValue', 'runningTime', 'runningCapability',
  'stoppedValue', 'stoppedTime', 'stoppedCapability',
  'totalValue', 'totalTime', 'totalCapability',
  'cpuValue', 'cpuTime', 'cpuCapability',
  'memPercentValue', 'memPercentTime', 'memPercentCapability',
  'memBytesValue', 'memBytesTime', 'memBytesCapability',
  'restartValue', 'restartTime',
  'netRxValue', 'netTxValue', 'diskReadValue', 'diskWriteValue'
] as const satisfies readonly DockerProQueryKey[];

const NAMED_RANGE_KEYS = [
  'cpuChart', 'memPercentChart', 'memBytesChart', 'restartChart',
  'netRxSeries', 'netTxSeries', 'diskReadSeries', 'diskWriteSeries'
] as const;
const POINT_RANGE_KEYS = ['runningChart', 'stoppedChart', 'netRxChart', 'netTxChart'] as const;

const unitOf = (key: string): string => {
  if (key.includes('Time') || key.includes('Capability') || key.endsWith('Chart') || key === 'statusSeries') return 'none';
  if (key.startsWith('memBytes')) return 'bytes';
  if (key.startsWith('cpu') || key.startsWith('memPercent')) return 'percent';
  if (key.startsWith('net') || key.startsWith('disk')) return 'byteps';
  return 'counts';
};

export function useDockerPro(args: DockerProArgs): DockerProState {
  const { getInstanceQuery, getInstanceInstantQuery } = useViewApi();
  const { convertToLocalizedTime } = useLocalizedTime();
  const clockRef = useRef(convertToLocalizedTime);
  clockRef.current = convertToLocalizedTime;
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  const scope = [
    String(args.instanceId || ''),
    String(args.monitorObjectId || ''),
    args.idValues.join('\u0001'),
    args.instanceIdKeys.join('\u0001'),
    String(args.intervalSec ?? ''),
    String(args.reloadKey),
    String(attempt),
    String(args.timeValues.originValue ?? ''),
    (args.timeValues.timeRange || []).join(','),
    String(args.queryTimeRange?.startMs ?? ''),
    String(args.queryTimeRange?.endMs ?? '')
  ].join('|');
  const argsRef = useRef(args);
  argsRef.current = args;
  const [state, setState] = useState<{ phase: 'loading' | 'ready'; view: DockerProView | null; scope: string }>({
    phase: 'loading',
    view: null,
    scope
  });
  if (state.scope !== scope) {
    setState({ phase: 'loading', view: null, scope });
  }

  useEffect(() => {
    const current = argsRef.current;
    const hasInstance = Boolean(current.instanceId) && current.idValues.length > 0 && Boolean(current.monitorObjectId);
    const timeValues = pinDockerQueryWindow(current.timeValues);
    const chart = selectProChartWindow(timeValues, current.queryTimeRange);
    const stepSeconds = chart
      ? calculateQueryStep(chart.startSec * 1000, chart.endSec * 1000, current.intervalSec)
      : 0;
    if (!hasInstance) {
      setState({
        phase: 'ready',
        scope,
        view: buildDockerProView({
          hasInstance: false,
          freshSec: freshWindowSec(undefined),
          windowStart: chart?.startSec ?? null,
          windowEnd: chart?.endSec ?? null,
          stepSeconds,
          clockNowSec: Date.now() / 1000,
          formatClock: (iso, pattern) => clockRef.current(iso, pattern),
          runningValue: emptyProbe(),
          runningTime: emptyProbe(),
          runningCapability: emptyProbe(),
          stoppedValue: emptyProbe(),
          stoppedTime: emptyProbe(),
          stoppedCapability: emptyProbe(),
          totalValue: emptyProbe(),
          totalTime: emptyProbe(),
          totalCapability: emptyProbe(),
          cpuValue: emptyProbe(),
          cpuTime: emptyProbe(),
          cpuCapability: emptyProbe(),
          cpuChart: emptySeries(),
          memPercentValue: emptyProbe(),
          memPercentTime: emptyProbe(),
          memPercentCapability: emptyProbe(),
          memPercentChart: emptySeries(),
          memBytesValue: emptyProbe(),
          memBytesTime: emptyProbe(),
          memBytesCapability: emptyProbe(),
          memBytesChart: emptySeries(),
          restartValue: emptyProbe(),
          restartTime: emptyProbe(),
          restartChart: emptySeries(),
          runningChart: emptyPoints(),
          stoppedChart: emptyPoints(),
          netRxChart: emptyPoints(),
          netTxChart: emptyPoints(),
          netRxValue: emptyProbe(),
          netTxValue: emptyProbe(),
          netRxSeries: emptySeries(),
          netTxSeries: emptySeries(),
          diskReadValue: emptyProbe(),
          diskWriteValue: emptyProbe(),
          diskReadSeries: emptySeries(),
          diskWriteSeries: emptySeries(),
          statusSeries: emptyStatus()
        })
      });
      return undefined;
    }
    let active = true;
    const context = {
      monitorObjectId: String(current.monitorObjectId),
      instanceId: String(current.instanceId)
    };
    const loadInstant = async (key: typeof INSTANT_KEYS[number]): Promise<{ key: typeof INSTANT_KEYS[number]; probe: Probe }> => {
      try {
        const result = await getInstanceInstantQuery(buildSearchParams(
          DOCKER_PRO_QUERY[key],
          unitOf(key),
          current.idValues,
          current.instanceIdKeys,
          timeValues,
          undefined,
          false,
          current.intervalSec,
          context
        ));
        return { key, probe: { kind: 'ok', samples: readInstantSamples(result) } };
      } catch {
        return { key, probe: { kind: 'error', samples: [] } };
      }
    };
    const loadNamed = async (key: typeof NAMED_RANGE_KEYS[number]): Promise<{ key: typeof NAMED_RANGE_KEYS[number]; probe: SeriesProbe }> => {
      try {
        const result = await getInstanceQuery(buildSearchParams(
          DOCKER_PRO_QUERY[key],
          unitOf(key),
          current.idValues,
          current.instanceIdKeys,
          timeValues,
          undefined,
          false,
          current.intervalSec,
          context
        ));
        return { key, probe: { kind: 'ok', series: readNamedSeries(result, 'container_name') } };
      } catch {
        return { key, probe: { kind: 'error', series: [] } };
      }
    };
    const loadStatus = async (): Promise<StatusSeriesProbe> => {
      try {
        const result = await getInstanceInstantQuery(buildSearchParams(
          DOCKER_PRO_QUERY.statusSeries,
          unitOf('statusSeries'),
          current.idValues,
          current.instanceIdKeys,
          timeValues,
          undefined,
          false,
          current.intervalSec,
          context
        ));
        return { kind: 'ok', series: statusSeriesFromInstant(readInstantSamples(result)) };
      } catch {
        return { kind: 'error', series: [] };
      }
    };
    const loadPoints = async (key: typeof POINT_RANGE_KEYS[number]): Promise<{ key: typeof POINT_RANGE_KEYS[number]; probe: PointsProbe }> => {
      try {
        const result = await getInstanceQuery(buildSearchParams(
          DOCKER_PRO_QUERY[key],
          unitOf(key),
          current.idValues,
          current.instanceIdKeys,
          timeValues,
          undefined,
          false,
          current.intervalSec,
          context
        ));
        return { key, probe: { kind: 'ok', points: readPoints(result) } };
      } catch {
        return { key, probe: { kind: 'error', points: [] } };
      }
    };
    Promise.all([
      runWithConcurrency([...INSTANT_KEYS], 4, loadInstant),
      runWithConcurrency([...NAMED_RANGE_KEYS], 4, loadNamed),
      runWithConcurrency([...POINT_RANGE_KEYS], 4, loadPoints),
      loadStatus()
    ]).then(([instantRows, namedRows, pointRows, statusSeries]) => {
      if (!active) return;
      const probeOf = (key: typeof INSTANT_KEYS[number]): Probe => (
        instantRows.find((row) => row.key === key)?.probe ?? { kind: 'error', samples: [] }
      );
      const namedOf = (key: typeof NAMED_RANGE_KEYS[number]): SeriesProbe => (
        namedRows.find((row) => row.key === key)?.probe ?? { kind: 'error', series: [] }
      );
      const pointsOf = (key: typeof POINT_RANGE_KEYS[number]): PointsProbe => (
        pointRows.find((row) => row.key === key)?.probe ?? { kind: 'error', points: [] }
      );
      setState({
        phase: 'ready',
        scope,
        view: buildDockerProView({
          hasInstance: true,
          freshSec: freshWindowSec(current.intervalSec),
          windowStart: chart?.startSec ?? null,
          windowEnd: chart?.endSec ?? null,
          stepSeconds,
          clockNowSec: Date.now() / 1000,
          formatClock: (iso, pattern) => clockRef.current(iso, pattern),
          runningValue: probeOf('runningValue'),
          runningTime: probeOf('runningTime'),
          runningCapability: probeOf('runningCapability'),
          stoppedValue: probeOf('stoppedValue'),
          stoppedTime: probeOf('stoppedTime'),
          stoppedCapability: probeOf('stoppedCapability'),
          totalValue: probeOf('totalValue'),
          totalTime: probeOf('totalTime'),
          totalCapability: probeOf('totalCapability'),
          cpuValue: probeOf('cpuValue'),
          cpuTime: probeOf('cpuTime'),
          cpuCapability: probeOf('cpuCapability'),
          cpuChart: namedOf('cpuChart'),
          memPercentValue: probeOf('memPercentValue'),
          memPercentTime: probeOf('memPercentTime'),
          memPercentCapability: probeOf('memPercentCapability'),
          memPercentChart: namedOf('memPercentChart'),
          memBytesValue: probeOf('memBytesValue'),
          memBytesTime: probeOf('memBytesTime'),
          memBytesCapability: probeOf('memBytesCapability'),
          memBytesChart: namedOf('memBytesChart'),
          restartValue: probeOf('restartValue'),
          restartTime: probeOf('restartTime'),
          restartChart: namedOf('restartChart'),
          runningChart: pointsOf('runningChart'),
          stoppedChart: pointsOf('stoppedChart'),
          netRxChart: pointsOf('netRxChart'),
          netTxChart: pointsOf('netTxChart'),
          netRxValue: probeOf('netRxValue'),
          netTxValue: probeOf('netTxValue'),
          netRxSeries: namedOf('netRxSeries'),
          netTxSeries: namedOf('netTxSeries'),
          diskReadValue: probeOf('diskReadValue'),
          diskWriteValue: probeOf('diskWriteValue'),
          diskReadSeries: namedOf('diskReadSeries'),
          diskWriteSeries: namedOf('diskWriteSeries'),
          statusSeries
        })
      });
    });
    return () => {
      active = false;
    };
  }, [getInstanceInstantQuery, getInstanceQuery, scope]);

  return state.phase === 'ready' && state.view
    ? { phase: 'ready', view: state.view, retry }
    : { phase: 'loading', view: null, retry };
}

export type { NamedPoint, NamedSeries };
