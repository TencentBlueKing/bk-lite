'use client';

import { useSession } from 'next-auth/react';
import { useEffect } from 'react';

import { readRumBootstrapConfig } from '@/utils/rumBootstrap';

interface RumFaro {
  api: {
    setUser: (user: { id: string }) => void;
  };
}

declare global {
  interface Window {
    initCoreRum?: (config: {
      app: { name: string; environment?: string };
      endpoint: string;
      apiKey: string;
      replay?: false | { samplingRate?: number };
      tracing?: { propagateTraceHeaderCorsUrls?: string[] };
    }) => RumFaro;
    __bkliteRum?: RumFaro;
  }
}

let starting: Promise<RumFaro | undefined> | null = null;

const ensureRum = () => {
  if (starting) {
    return starting;
  }
  const config = readRumBootstrapConfig();
  if (!config || typeof window === 'undefined') {
    return Promise.resolve(undefined);
  }
  starting = new Promise((resolve) => {
    const start = () => {
      if (!window.initCoreRum || window.__bkliteRum) {
        resolve(window.__bkliteRum);
        return;
      }
      window.__bkliteRum = window.initCoreRum({
        app: { name: config.app, environment: config.environment },
        endpoint: config.endpoint,
        apiKey: config.apiKey,
        replay: config.replay ? { samplingRate: config.replaySamplingRate } : false,
        ...(config.tracing ? { tracing: {} } : {}),
      });
      resolve(window.__bkliteRum);
    };
    const load = (src: string) =>
      new Promise<void>((done, fail) => {
        const script = document.createElement('script');
        script.src = src;
        script.async = true;
        script.onload = () => done();
        script.onerror = () => fail();
        document.head.appendChild(script);
      });
    if (window.initCoreRum) {
      start();
      return;
    }
    const assets = [
      ...(config.replay ? ['/rum/bklite-rum-replay.js'] : []),
      '/rum/bklite-rum-sdk.js',
      ...(config.tracing ? ['/rum/bklite-rum-tracing.js'] : []),
    ];
    void assets
      .reduce((chain, src) => chain.then(() => load(src)), Promise.resolve())
      .then(start)
      .catch(() => resolve(undefined));
  });
  return starting;
};

const RumBootstrap = () => {
  const { data: session } = useSession();

  useEffect(() => {
    void ensureRum();
  }, []);

  useEffect(() => {
    const userId = session?.user?.username || session?.user?.id;
    if (!userId) {
      return;
    }
    void ensureRum().then((faro) => {
      faro?.api.setUser({ id: userId });
    });
  }, [session]);

  return null;
};

export default RumBootstrap;
