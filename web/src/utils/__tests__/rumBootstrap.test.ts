import { describe, expect, it } from 'vitest';

import { readRumBootstrapConfig } from '../rumBootstrap';

describe('readRumBootstrapConfig', () => {
  it('stays off until the application, endpoint, and browser key are all set', () => {
    expect(readRumBootstrapConfig({})).toBeNull();
    expect(readRumBootstrapConfig({ NEXT_PUBLIC_RUM_APP: 'bklite-web' })).toBeNull();
  });

  it('reads a local collector endpoint', () => {
    expect(
      readRumBootstrapConfig({
        NEXT_PUBLIC_RUM_APP: 'bklite-web',
        NEXT_PUBLIC_RUM_ENDPOINT: 'http://127.0.0.1:4319/rum/v1/',
        NEXT_PUBLIC_RUM_API_KEY: 'browser-key-value',
      }),
    ).toEqual({
      app: 'bklite-web',
      endpoint: 'http://127.0.0.1:4319/rum/v1',
      apiKey: 'browser-key-value',
      environment: 'development',
      replay: false,
      replaySamplingRate: 0,
      tracing: false,
    });
  });

  it('turns tracing on only when the flag is set', () => {
    expect(
      readRumBootstrapConfig({
        NEXT_PUBLIC_RUM_APP: 'bklite-web',
        NEXT_PUBLIC_RUM_ENDPOINT: 'http://127.0.0.1:4319/rum/v1',
        NEXT_PUBLIC_RUM_API_KEY: 'browser-key-value',
        NEXT_PUBLIC_RUM_TRACING: '1',
      })?.tracing,
    ).toBe(true);
    expect(
      readRumBootstrapConfig({
        NEXT_PUBLIC_RUM_APP: 'bklite-web',
        NEXT_PUBLIC_RUM_ENDPOINT: 'http://127.0.0.1:4319/rum/v1',
        NEXT_PUBLIC_RUM_API_KEY: 'browser-key-value',
      })?.tracing,
    ).toBe(false);
  });

  it('keeps sampling at 0.1 when replay is on without a rate', () => {
    expect(
      readRumBootstrapConfig({
        NEXT_PUBLIC_RUM_APP: 'bklite-web',
        NEXT_PUBLIC_RUM_ENDPOINT: 'http://127.0.0.1:4319/rum/v1',
        NEXT_PUBLIC_RUM_API_KEY: 'browser-key-value',
        NEXT_PUBLIC_RUM_REPLAY: '1',
      })?.replaySamplingRate,
    ).toBe(0.1);
  });

  it('turns replay on only when the flag is set', () => {
    expect(
      readRumBootstrapConfig({
        NEXT_PUBLIC_RUM_APP: 'bklite-web',
        NEXT_PUBLIC_RUM_ENDPOINT: 'http://127.0.0.1:4319/rum/v1',
        NEXT_PUBLIC_RUM_API_KEY: 'browser-key-value',
        NEXT_PUBLIC_RUM_REPLAY: '1',
        NEXT_PUBLIC_RUM_REPLAY_SAMPLING_RATE: '1',
      })?.replaySamplingRate,
    ).toBe(1);
  });
});
