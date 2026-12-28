import { HandledRequestError } from '@/utils/request';

interface MonitorBindConflict {
  status?: string;
  occupiedLabel?: string;
}

const asRecord = (value: unknown): Record<string, unknown> | undefined =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;

const asTrimmedString = (value: unknown): string =>
  typeof value === 'string' ? value.trim() : '';

export const parseMonitorBindConflict = (error: unknown): MonitorBindConflict => {
  if (!(error instanceof HandledRequestError)) {
    return {};
  }
  const data = asRecord(asRecord(error.payload)?.data);
  const occupiedLabel =
    asTrimmedString(data?.occupied_inst_name) ||
    asTrimmedString(data?.occupied_inst_uuid) ||
    undefined;
  return {
    status: typeof data?.status === 'string' ? data.status : undefined,
    occupiedLabel,
  };
};
