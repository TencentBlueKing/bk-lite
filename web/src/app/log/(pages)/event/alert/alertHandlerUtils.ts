export const isLogHitEvent = (item: {
  action?: string | null;
  [key: string]: unknown;
}): boolean => !item.action;
