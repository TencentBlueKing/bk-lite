/**
 * Cross-module jump targets that do not need monitor dashboard resolution.
 * Hosts that must not import monitor business code use these fallbacks.
 * The monitor widget replaces them with a professional dashboard URL once
 * the instance and collect_type resolve.
 */

export function monitorInstanceDetailHref(monitorId: string): string {
  const id = monitorId.trim();
  if (!id) return '';
  return `/monitor/view/detail?${new URLSearchParams({ instance_id: id }).toString()}`;
}

/** Monitor-center alert list. Never the alarm-center ticket list. */
export function monitorAlertListHref(
  monitorId: string,
  monitorObjectId?: string,
): string {
  const id = monitorId.trim();
  if (!id) return '';
  const params = new URLSearchParams({ instanceId: id });
  const objId = monitorObjectId?.trim() || '';
  if (objId) params.set('objId', objId);
  return `/monitor/event/alert?${params.toString()}`;
}
