export function applyProcessHostAlertScope<T extends Record<string, unknown>>(
  params: T,
  processHostId?: string,
): T {
  const hostId = String(processHostId || '').trim();
  if (!hostId) return params;
  const next: Record<string, unknown> = { ...params, process_host_id: hostId };
  delete next.monitor_instance_id;
  delete next.monitor_object_id;
  return next as T;
}

export function processNameFromAlertRow(row: object): string {
  const values = (row as { instance_id_values?: unknown }).instance_id_values;
  if (!Array.isArray(values) || values.length < 2) return '';
  return String(values[1] ?? '').trim();
}
