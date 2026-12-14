import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Faro, Instrumentation } from '@grafana/faro-web-sdk';
import { getWebInstrumentations, initializeFaro } from '@grafana/faro-web-sdk';

import { initCoreRum, type InitCoreRumConfig } from './cdn';

vi.mock('@grafana/faro-web-sdk', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@grafana/faro-web-sdk')>();
  return {
    ...actual,
    getWebInstrumentations: vi.fn(() => [{ name: 'errors' }]),
    initializeFaro: vi.fn(),
  };
});

vi.mock('./transport', () => ({ CoreRumTransport: vi.fn() }));

const config: InitCoreRumConfig = {
  app: { name: 'cdn-init-test' },
  endpoint: 'https://rum.example.test/rum/v1',
  apiKey: 'synthetic-key',
};

function makeFaro() {
  const setView = vi.fn();
  const startUserAction = vi.fn(() => ({ end: vi.fn() }));
  const addMetaListener = vi.fn();
  const faro = {
    api: { setView, startUserAction },
    metas: { addListener: addMetaListener },
  } as unknown as Faro;
  return { faro, setView, startUserAction, addMetaListener };
}

describe('initCoreRum initialization boundary', () => {
  let originalPushState: History['pushState'];
  let originalReplaceState: History['replaceState'];
  let registrations: ReturnType<typeof vi.spyOn>;

  const registrationCount = (type: string) =>
    registrations.mock.calls.filter(([registeredType]) => registeredType === type).length;

  beforeEach(() => {
    originalPushState = history.pushState;
    originalReplaceState = history.replaceState;
    history.replaceState(null, '', '/cdn-init-test');
    document.body.replaceChildren();
    window.__coreRumReplay = undefined;
    window.__coreRumTracing = undefined;
    vi.clearAllMocks();
    registrations = vi.spyOn(window, 'addEventListener');
    vi.mocked(getWebInstrumentations).mockReturnValue([{ name: 'errors' } as Instrumentation]);
  });

  afterEach(() => {
    for (const [type, listener, options] of registrations.mock.calls as unknown as [
      string,
      EventListenerOrEventListenerObject,
      boolean | AddEventListenerOptions | undefined,
    ][]) {
      if (type === 'pointerdown' || type === 'keydown' || type === 'popstate') {
        window.removeEventListener(type, listener, options);
      }
    }
    registrations.mockRestore();
    history.pushState = originalPushState;
    history.replaceState = originalReplaceState;
    window.__coreRumReplay = undefined;
    window.__coreRumTracing = undefined;
  });

  it('returns the first Faro instance and keeps named clicks and route views working', () => {
    const { faro, setView, startUserAction } = makeFaro();
    vi.mocked(initializeFaro).mockReturnValue(faro);
    document.body.innerHTML = '<button data-faro-user-action-name="save draft">Save</button>';
    const button = document.querySelector('button')!;

    expect(initCoreRum(config)).toBe(faro);
    expect(setView).toHaveBeenCalledWith({ name: '/cdn-init-test' });

    button.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    button.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: 'Enter' }));
    button.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: ' ' }));
    button.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: 'a' }));

    expect(startUserAction).toHaveBeenCalledTimes(3);
    expect(startUserAction).toHaveBeenNthCalledWith(1, 'save draft', {}, { triggerName: 'pointerdown' });
    expect(startUserAction).toHaveBeenNthCalledWith(2, 'save draft', {}, { triggerName: 'keydown' });
    expect(startUserAction).toHaveBeenNthCalledWith(3, 'save draft', {}, { triggerName: 'keydown' });

    history.pushState({}, '', '/route-next');
    expect(setView).toHaveBeenLastCalledWith({ name: '/route-next' });
    history.replaceState({}, '', '/route-replaced');
    expect(setView).toHaveBeenLastCalledWith({ name: '/route-replaced' });
    window.dispatchEvent(new PopStateEvent('popstate'));
    expect(setView).toHaveBeenLastCalledWith({ name: '/route-replaced' });
  });

  it('does not add facade listeners after repeated Faro initialization failures', () => {
    const { faro, setView, startUserAction } = makeFaro();
    vi.mocked(initializeFaro).mockReturnValueOnce(faro).mockReturnValue(undefined as unknown as Faro);
    document.body.innerHTML = '<button data-faro-user-action-name="still active">Click</button>';

    expect(initCoreRum(config)).toBe(faro);
    const warmed = {
      pointerdown: registrationCount('pointerdown'),
      keydown: registrationCount('keydown'),
      popstate: registrationCount('popstate'),
      pushState: history.pushState,
      replaceState: history.replaceState,
      viewCalls: setView.mock.calls.length,
    };

    for (let attempt = 0; attempt < 3; attempt += 1) {
      expect(() => initCoreRum(config)).toThrow(TypeError);
      expect(registrationCount('pointerdown')).toBe(warmed.pointerdown);
      expect(registrationCount('keydown')).toBe(warmed.keydown);
      expect(registrationCount('popstate')).toBe(warmed.popstate);
      expect(history.pushState).toBe(warmed.pushState);
      expect(history.replaceState).toBe(warmed.replaceState);
      expect(setView).toHaveBeenCalledTimes(warmed.viewCalls);
    }

    document.querySelector('button')!.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    expect(startUserAction).toHaveBeenCalledTimes(1);
    expect(startUserAction).toHaveBeenCalledWith('still active', {}, { triggerName: 'pointerdown' });
  });

  it('throws synchronously when Faro returns undefined without installing facade listeners', () => {
    vi.mocked(initializeFaro).mockReturnValue(undefined as unknown as Faro);
    const before = {
      pointerdown: registrationCount('pointerdown'),
      keydown: registrationCount('keydown'),
      popstate: registrationCount('popstate'),
      pushState: history.pushState,
      replaceState: history.replaceState,
    };

    expect(() => initCoreRum(config)).toThrow(TypeError);
    expect(registrationCount('pointerdown')).toBe(before.pointerdown);
    expect(registrationCount('keydown')).toBe(before.keydown);
    expect(registrationCount('popstate')).toBe(before.popstate);
    expect(history.pushState).toBe(before.pushState);
    expect(history.replaceState).toBe(before.replaceState);
  });

  it('preserves an exception thrown by the underlying Faro initializer', () => {
    const error = new Error('initializer failed');
    vi.mocked(initializeFaro).mockImplementation(() => {
      throw error;
    });
    const before = {
      pointerdown: registrationCount('pointerdown'),
      keydown: registrationCount('keydown'),
      popstate: registrationCount('popstate'),
      pushState: history.pushState,
      replaceState: history.replaceState,
    };
    let received: unknown;
    try {
      initCoreRum(config);
    } catch (caught) {
      received = caught;
    }

    expect(received).toBe(error);
    expect(registrationCount('pointerdown')).toBe(before.pointerdown);
    expect(registrationCount('keydown')).toBe(before.keydown);
    expect(registrationCount('popstate')).toBe(before.popstate);
    expect(history.pushState).toBe(before.pushState);
    expect(history.replaceState).toBe(before.replaceState);
  });

  it('keeps replay and tracing configuration on the successful path', () => {
    const { faro, addMetaListener } = makeFaro();
    const tracing = { name: 'synthetic-tracing' } as Instrumentation;
    const createTracing = vi.fn(() => tracing);
    const ReplayInstrumentation = vi.fn();
    const takeFullSnapshot = vi.fn();
    window.__coreRumTracing = { createCoreRumTracing: createTracing };
    window.__coreRumReplay = { ReplayInstrumentation, takeFullSnapshot };
    vi.mocked(initializeFaro).mockReturnValue(faro);

    initCoreRum({
      ...config,
      sessionTracking: { samplingRate: 0.65 },
      replay: { samplingRate: 0.2 },
      tracing: { propagateTraceHeaderCorsUrls: ['https://api.example.test'] },
    });

    expect(createTracing).toHaveBeenCalledWith({
      propagateTraceHeaderCorsUrls: ['https://api.example.test'],
    });
    expect(ReplayInstrumentation).toHaveBeenCalledWith(
      expect.objectContaining({
        samplingRate: 0.2,
        maskAllInputs: true,
        maskTextSelector: expect.stringContaining('[contenteditable]'),
        blockSelector: expect.stringContaining("input[type='password']"),
        recordCanvas: false,
        collectFonts: false,
        inlineStylesheet: true,
        inlineImages: false,
        recordCrossOriginIframes: false,
      }),
    );
    const options = vi.mocked(initializeFaro).mock.calls[0][0];
    expect(options.sessionTracking).toEqual({ enabled: true, samplingRate: 0.65 });
    expect(options.trackResources).toBe(false);
    expect(options.instrumentations).toContain(tracing);
    expect(addMetaListener).toHaveBeenCalledTimes(1);

    const onMeta = addMetaListener.mock.calls[0][0] as unknown as (meta: {
      session?: { id?: string };
      user?: { id?: string };
    }) => void;
    onMeta({ session: { id: 'session-a' }, user: { id: 'user-a' } });
    onMeta({ session: { id: 'session-a' }, user: { id: 'user-a' } });
    onMeta({ session: { id: 'session-b' }, user: { id: 'user-a' } });
    expect(takeFullSnapshot).toHaveBeenCalledTimes(2);
    expect(takeFullSnapshot).toHaveBeenCalledWith(true);
  });

  it('stops before facade listeners when replay and tracing setup receives no Faro instance', () => {
    const tracing = { name: 'synthetic-tracing' } as Instrumentation;
    const createTracing = vi.fn(() => tracing);
    const ReplayInstrumentation = vi.fn();
    window.__coreRumTracing = { createCoreRumTracing: createTracing };
    window.__coreRumReplay = { ReplayInstrumentation, takeFullSnapshot: vi.fn() };
    vi.mocked(initializeFaro).mockReturnValue(undefined as unknown as Faro);
    const before = {
      pointerdown: registrationCount('pointerdown'),
      keydown: registrationCount('keydown'),
      popstate: registrationCount('popstate'),
      pushState: history.pushState,
      replaceState: history.replaceState,
    };

    expect(() =>
      initCoreRum({
        ...config,
        replay: { samplingRate: 0.2 },
        tracing: { propagateTraceHeaderCorsUrls: ['https://api.example.test'] },
      }),
    ).toThrow(TypeError);
    expect(createTracing).toHaveBeenCalledOnce();
    expect(ReplayInstrumentation).toHaveBeenCalledOnce();
    expect(registrationCount('pointerdown')).toBe(before.pointerdown);
    expect(registrationCount('keydown')).toBe(before.keydown);
    expect(registrationCount('popstate')).toBe(before.popstate);
    expect(history.pushState).toBe(before.pushState);
    expect(history.replaceState).toBe(before.replaceState);
  });
});
