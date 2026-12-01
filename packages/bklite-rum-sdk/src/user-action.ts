/** Names a click without Faro's own user-action instrumentation. */

export const FARO_USER_ACTION_INSTRUMENTATION = '@grafana/faro-web-sdk:instrumentation-user-action';

const ACTION_ATTRIBUTE = 'data-faro-user-action-name';
const ACTION_NAME_LIMIT = 128;
const EMAIL = /[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}/gi;
const SECRET = /(authorization|cookie|password|token|secret)\s*[:=]\s*[^\s,;]+/gi;
const JWT = /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b/g;

export interface NamedClickApi {
  api: {
    startUserAction: (
      name: string,
      attributes?: Record<string, string>,
      options?: { triggerName?: string },
    ) => unknown;
  };
}

export function withoutFaroUserAction<T extends { name: string }>(items: readonly T[]): T[] {
  return items.filter((item) => item.name !== FARO_USER_ACTION_INSTRUMENTATION);
}

/** Ancestor `data-faro-user-action-name`, otherwise visible text of a button or link. */
export function clickActionName(target: EventTarget | null): string {
  const start = target instanceof Element ? target : null;
  if (!start) return '';
  const named = start.closest(`[${ACTION_ATTRIBUTE}]`);
  const fromAttribute = named?.getAttribute(ACTION_ATTRIBUTE)?.replace(/\s+/g, ' ').trim() || '';
  return redactActionName(fromAttribute || controlText(start));
}

export function redactActionName(raw: string): string {
  const value = raw.replace(/\s+/g, ' ').trim();
  if (!value) return '';
  const redacted = value.replace(EMAIL, '[redacted]').replace(SECRET, '$1=[redacted]').replace(JWT, '[redacted]');
  const chars = Array.from(redacted);
  return chars.length > ACTION_NAME_LIMIT ? chars.slice(0, ACTION_NAME_LIMIT).join('') : redacted;
}

export function installNamedClicks(faro: NamedClickApi): () => void {
  const onEvent = (event: Event) => {
    if (event.type === 'keydown') {
      const key = (event as KeyboardEvent).key;
      if (key !== 'Enter' && key !== ' ') return;
    }
    const name = clickActionName(event.target);
    if (!name) return;
    // Faro's own user-action instrumentation is disabled, so nothing else
    // observes this action. The public type hides end(), but the runtime
    // object only emits faro.user.action from end(); until then it buffers
    // later events and never publishes the name.
    const started = faro.api.startUserAction(name, {}, { triggerName: event.type }) as
      | { end?: () => void }
      | undefined;
    started?.end?.();
  };
  window.addEventListener('pointerdown', onEvent, true);
  window.addEventListener('keydown', onEvent, true);
  return () => {
    window.removeEventListener('pointerdown', onEvent, true);
    window.removeEventListener('keydown', onEvent, true);
  };
}

function controlText(start: Element): string {
  const control = start.closest('button, a, [role="button"]');
  if (!control) return '';
  const visible = control instanceof HTMLElement ? control.innerText : '';
  return (visible || control.textContent || '').replace(/\s+/g, ' ').trim();
}
