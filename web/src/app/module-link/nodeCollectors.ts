export function asCollectorStatusList(
  collectors: unknown
): Array<Record<string, unknown>> {
  return Array.isArray(collectors) ? collectors : [];
}

export function mergeNodeCollectorStatuses(
  collectors: unknown,
  collectorsInstall: unknown
): Array<Record<string, unknown>> {
  const running = asCollectorStatusList(collectors);
  const installed = asCollectorStatusList(collectorsInstall);
  const collectorIds = new Set(running.map((item) => item.collector_id));
  return [
    ...running,
    ...installed.filter((item) => !collectorIds.has(item.collector_id))
  ];
}

export function listNodeHostedCollectors(record?: {
  status?: { collectors?: unknown; collectors_install?: unknown };
  [key: string]: unknown;
} | null): Array<Record<string, unknown>> {
  return mergeNodeCollectorStatuses(
    record?.status?.collectors,
    record?.status?.collectors_install
  );
}
