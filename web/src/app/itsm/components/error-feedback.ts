import axios from 'axios';
import { useCallback, useContext } from 'react';
import { IntlContext } from 'react-intl';
import { HandledRequestError } from '@/utils/request';
import { isTransportCanceled } from '@/utils/requestCancellation';

export class ItsmInputError extends Error {}

export function shouldShowItsmToast(error: unknown): boolean {
  if (isTransportCanceled(error)) return false;
  if (error instanceof HandledRequestError) return !error.status || error.status === 429;
  if (axios.isAxiosError(error) && [401, 460].includes(error.response?.status || 0)) return false;
  return true;
}

export function getItsmInlineError(error: unknown, fallback: string): string | undefined {
  if (isTransportCanceled(error)) return undefined;
  return error instanceof ItsmInputError ? error.message : fallback;
}

export function showItsmError(error: unknown, fallback: string, notify: (content: string) => unknown, requestNotificationSuppressed = false): void {
  if (error instanceof HandledRequestError && [401, 460].includes(error.status || 0)) return;
  if (axios.isAxiosError(error) && [401, 460].includes(error.response?.status || 0)) return;
  if (!isTransportCanceled(error) && (requestNotificationSuppressed || shouldShowItsmToast(error))) {
    notify(error instanceof ItsmInputError ? error.message : fallback);
  }
}

export function useItsmErrorText() {
  const intl = useContext(IntlContext);
  return useCallback((id: string, fallback: string) => intl?.formatMessage({ id, defaultMessage: fallback }) || fallback, [intl]);
}
