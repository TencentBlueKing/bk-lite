// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';

import { clickActionName, installNamedClicks, redactActionName, withoutFaroUserAction } from './user-action';

describe('click action names', () => {
  it('prefers an ancestor data attribute over button text', () => {
    document.body.innerHTML = '<div data-faro-user-action-name="save-order"><button>保存</button></div>';
    const button = document.querySelector('button');
    expect(clickActionName(button)).toBe('save-order');
  });

  it('uses visible text of an unmarked button, link, or role=button', () => {
    document.body.innerHTML = '<div><span>忽略</span><button>保存 <b>草稿</b></button></div>';
    expect(clickActionName(document.querySelector('b'))).toBe('保存 草稿');
    expect(clickActionName(document.querySelector('span'))).toBe('');
  });

  it('redacts email, secrets, and JWTs, then truncates', () => {
    const jwt = 'eyJhbGciOiJI.eyJzdWIiOi.signature';
    expect(redactActionName(`Pay buyer@example.com token=abc ${jwt}`)).toBe(
      'Pay [redacted] token=[redacted] [redacted]',
    );
    expect(redactActionName('测'.repeat(200)).length).toBe(128);
  });

  it('drops Faro user-action instrumentation and records one named click', () => {
    const kept = withoutFaroUserAction([
      { name: '@grafana/faro-web-sdk:instrumentation-user-action' },
      { name: 'errors' },
    ]);
    expect(kept.map((item) => item.name)).toEqual(['errors']);

    document.body.innerHTML = '<button>保存</button>';
    const end = vi.fn();
    const startUserAction = vi.fn(() => ({ end }));
    const stop = installNamedClicks({ api: { startUserAction } });
    const click = () => new Event('pointerdown', { bubbles: true });
    document.querySelector('button')?.dispatchEvent(click());
    document.querySelector('button')?.dispatchEvent(click());
    expect(startUserAction).toHaveBeenCalledTimes(2);
    expect(startUserAction).toHaveBeenCalledWith('保存', {}, { triggerName: 'pointerdown' });
    expect(end).toHaveBeenCalledTimes(2);
    stop();
    document.querySelector('button')?.dispatchEvent(click());
    expect(startUserAction).toHaveBeenCalledTimes(2);
  });
});
