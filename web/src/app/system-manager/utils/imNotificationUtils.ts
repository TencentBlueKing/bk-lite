import type {
  AvailableInstance,
  IMNotificationChannel,
} from '@/app/system-manager/types/im-notification';

export function coerceImNotificationTeamIds(team: unknown): number[] {
  if (!Array.isArray(team)) return [];
  return team.map(Number).filter((id) => Number.isInteger(id) && id > 0);
}

export function getImNotificationUnavailableEditingInstance(
  availableInstances: AvailableInstance[],
  editingChannel: Pick<IMNotificationChannel, 'integration_instance' | 'integration_instance_name' | 'provider_key'> | null,
): AvailableInstance | null {
  if (!editingChannel || availableInstances.some((item) => item.id === editingChannel.integration_instance)) {
    return null;
  }

  return {
    id: editingChannel.integration_instance,
    name: editingChannel.integration_instance_name,
    provider_key: editingChannel.provider_key || '',
    provider_name: '',
  };
}

export function buildSchedulePayload(
  scheduleEnabled: boolean,
  syncTime: string | undefined
): { enabled: boolean; sync_time: string } {
  return { enabled: scheduleEnabled, sync_time: syncTime ?? '' };
}

export function parseScheduleConfig(
  scheduleConfig: { enabled?: boolean; sync_time?: string } | null | undefined
): { scheduleEnabled: boolean; syncTime: string } {
  if (!scheduleConfig) {
    return { scheduleEnabled: false, syncTime: '' };
  }
  return {
    scheduleEnabled: scheduleConfig.enabled ?? false,
    syncTime: scheduleConfig.sync_time ?? '',
  };
}

export function resolveImNotificationFieldPatches(input: {
  editing: boolean;
  currentMatch?: string;
  currentReceive?: string;
  template: {
    matchable_fields?: string[];
    receivable_fields?: string[];
    default_external_match_field?: string;
    default_external_receive_field?: string;
  } | null;
}): {
  external_match_field?: string;
  external_receive_field?: string;
} {
  const { editing, currentMatch, currentReceive, template } = input;

  if (!template) {
    return {};
  }

  const nextValues: {
    external_match_field?: string;
    external_receive_field?: string;
  } = {};

  const matchableFields = template.matchable_fields || [];
  const receivableFields = template.receivable_fields || [];

  if (currentMatch && !matchableFields.includes(currentMatch)) {
    nextValues.external_match_field = undefined;
  }
  if (currentReceive && !receivableFields.includes(currentReceive)) {
    nextValues.external_receive_field = undefined;
  }

  if (!editing) {
    const nextMatch = Object.prototype.hasOwnProperty.call(nextValues, 'external_match_field')
      ? nextValues.external_match_field
      : currentMatch;
    const nextReceive = Object.prototype.hasOwnProperty.call(nextValues, 'external_receive_field')
      ? nextValues.external_receive_field
      : currentReceive;

    if (!nextMatch && template.default_external_match_field) {
      nextValues.external_match_field = template.default_external_match_field;
    }
    if (!nextReceive && template.default_external_receive_field) {
      nextValues.external_receive_field = template.default_external_receive_field;
    }
  }

  return nextValues;
}

export function resolveExternalFieldOptionLabel(
  field: string,
  labels?: Record<string, string> | null,
): string {
  const packLabel = labels?.[field]?.trim();
  return packLabel || field;
}

export function isChannelSendReady(displayStatus: string): boolean {
  return displayStatus === 'ready';
}

export function isChannelSyncRunning(latestSyncStatus: string): boolean {
  return latestSyncStatus === 'running';
}

export function getDisplayStatusText(
  status: string,
  t: (key: string, fallback?: string) => string,
): string {
  return t(`system.channel.imNotificationPage.displayStatus.${status}`);
}

export function getSyncRunStatusText(
  status: string,
  t: (key: string, fallback?: string) => string,
): string {
  return t(`system.channel.imNotificationPage.syncRunStatus.${status || 'never_synced'}`);
}

export function getSyncTriggerModeText(
  triggerMode: string,
  t: (key: string, fallback?: string) => string,
): string {
  return t(`system.channel.imNotificationPage.triggerMode.${triggerMode}`);
}
