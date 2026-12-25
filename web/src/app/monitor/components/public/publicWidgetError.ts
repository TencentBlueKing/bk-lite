import { HandledRequestError } from '@/utils/request';

export interface PublicWidgetFailure {
  message: string;
  retryable: boolean;
}

export function publicWidgetFailure(
  error: unknown,
  t: (id: string) => string,
  notFoundKey: string,
): PublicWidgetFailure {
  if (error instanceof Error && error.message === 'not_found') {
    return { message: t(notFoundKey), retryable: false };
  }
  const status =
    error instanceof HandledRequestError ? error.status : undefined;
  if (status === 403) return { message: t('common.noAuth'), retryable: true };
  if (status === 404) return { message: t(notFoundKey), retryable: true };
  return { message: t('common.loadFailed'), retryable: true };
}
