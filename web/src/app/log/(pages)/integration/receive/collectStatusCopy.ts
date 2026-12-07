export interface CollectInstanceStatus {
  config_publish: {
    state: 'published' | 'unpublished' | 'not_applicable';
    published_at?: string | null;
  };
  collector_process: {
    state: 'reported' | 'node_removed' | 'not_applicable' | 'unknown';
    status?: number | string | null;
    report_stale?: boolean;
    removed_node_name?: string | null;
  };
  last_log: {
    state: 'found' | 'empty' | 'unsupported' | 'unavailable';
    ingested_at?: string | null;
  };
}

export interface CollectStatusLine {
  label: string;
  value: string;
}

type Translate = (
  key: string,
  defaultMessage?: string,
  values?: Record<string, string | number>
) => string;

const PROCESS_STATUS_KEYS: Record<string, string> = {
  '0': 'log.integration.collectStatus.normal',
  '1': 'log.integration.collectStatus.unknown',
  '2': 'log.integration.collectStatus.error',
  '3': 'log.integration.collectStatus.stopped',
  '4': 'log.integration.collectStatus.notStarted',
  '10': 'log.integration.collectStatus.installing',
  '11': 'log.integration.collectStatus.notStarted',
  '12': 'log.integration.collectStatus.installFailed'
};

export function formatCollectStatusLines(
  status: CollectInstanceStatus,
  t: Translate,
  formatTime: (value: string) => string = (value) => value
): CollectStatusLine[] {
  return [
    {
      label: t('log.integration.collectStatus.configPublishTime'),
      value: formatConfigPublish(status, t, formatTime)
    },
    {
      label: t('log.integration.collectStatus.collectorProcess'),
      value: formatCollectorProcess(status, t)
    },
    {
      label: t('log.integration.collectStatus.lastIngestedTime'),
      value: formatLastLog(status, t, formatTime)
    }
  ];
}

function formatConfigPublish(
  status: CollectInstanceStatus,
  t: Translate,
  formatTime: (value: string) => string
) {
  const publish = status.config_publish;
  if (publish.state === 'unpublished') {
    return t('log.integration.collectStatus.unpublished');
  }
  if (publish.state === 'not_applicable') {
    return t('log.integration.collectStatus.notApplicable');
  }
  return publish.published_at ? formatTime(publish.published_at) : '';
}

function formatCollectorProcess(status: CollectInstanceStatus, t: Translate) {
  const process = status.collector_process;
  if (process.state === 'not_applicable') {
    return t('log.integration.collectStatus.notApplicable');
  }
  if (process.state === 'node_removed') {
    const name = (process.removed_node_name || '').trim();
    return name
      ? t('log.integration.collectStatus.nodeRemoved', undefined, { name })
      : t('log.integration.collectStatus.nodeRemovedNameless');
  }
  if (process.state === 'unknown') {
    return t('log.integration.collectStatus.unknown');
  }
  const statusKey = PROCESS_STATUS_KEYS[String(process.status ?? '')];
  const statusText = t(
    statusKey || 'log.integration.collectStatus.unknown'
  );
  if (!process.report_stale) {
    return statusText;
  }
  return t('log.integration.collectStatus.reportedWithStale', undefined, {
    status: statusText,
    stale: t('log.integration.collectStatus.reportStale')
  });
}

function formatLastLog(
  status: CollectInstanceStatus,
  t: Translate,
  formatTime: (value: string) => string
) {
  const lastLog = status.last_log;
  if (lastLog.state === 'empty') {
    return t('log.integration.collectStatus.noLogs');
  }
  if (lastLog.state === 'unsupported') {
    return t('log.integration.collectStatus.cannotSeeLastLog');
  }
  if (lastLog.state === 'unavailable') {
    return t('log.integration.collectStatus.temporarilyUnavailable');
  }
  return lastLog.ingested_at ? formatTime(lastLog.ingested_at) : '';
}
