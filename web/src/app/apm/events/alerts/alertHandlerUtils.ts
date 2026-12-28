import {
  canClaimOrAssignAlert as canClaimOrAssign,
  canReassignAlert as canReassign,
} from '@/components/alert-handler-actions/handlers';

export { hasAlertHandlers, canCloseAlert, isCurrentAlertHandler } from '@/components/alert-handler-actions/handlers';

export const canClaimOrAssignAlert = (status: unknown, handlers: unknown, activeStatus = 'active') =>
  canClaimOrAssign(status, handlers, activeStatus);

export const canReassignAlert = (
  status: unknown,
  handlers: unknown,
  actor: { id?: unknown; username?: unknown },
  activeStatus = 'active'
) => canReassign(status, handlers, actor, activeStatus);

export const isHandlerLifecycleEvent = (action?: string | null): boolean =>
  action === 'claimed' || action === 'assigned' || action === 'reassigned';

export const formatAlertHandlers = (
  handlers: unknown,
  handlersDisplay: unknown
): string => {
  if (Array.isArray(handlersDisplay) && handlersDisplay.length) {
    return handlersDisplay.filter(Boolean).join(', ') || '--';
  }
  if (!Array.isArray(handlers) || !handlers.length) {
    return '--';
  }
  return handlers.map((item) => String(item)).join(', ') || '--';
};
