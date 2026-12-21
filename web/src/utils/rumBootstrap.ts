export interface RumBootstrapConfig {
  app: string;
  endpoint: string;
  apiKey: string;
  environment: string;
  replay: boolean;
  replaySamplingRate: number;
  tracing: boolean;
}

const browserEnv = (): Record<string, string | undefined> => ({
  // Next only inlines a direct `process.env.NEXT_PUBLIC_*` access.
  NEXT_PUBLIC_RUM_APP: process.env.NEXT_PUBLIC_RUM_APP,
  NEXT_PUBLIC_RUM_ENDPOINT: process.env.NEXT_PUBLIC_RUM_ENDPOINT,
  NEXT_PUBLIC_RUM_API_KEY: process.env.NEXT_PUBLIC_RUM_API_KEY,
  NEXT_PUBLIC_RUM_ENVIRONMENT: process.env.NEXT_PUBLIC_RUM_ENVIRONMENT,
  NEXT_PUBLIC_RUM_REPLAY: process.env.NEXT_PUBLIC_RUM_REPLAY,
  NEXT_PUBLIC_RUM_REPLAY_SAMPLING_RATE: process.env.NEXT_PUBLIC_RUM_REPLAY_SAMPLING_RATE,
  NEXT_PUBLIC_RUM_TRACING: process.env.NEXT_PUBLIC_RUM_TRACING,
});

export const readRumBootstrapConfig = (
  env: Record<string, string | undefined> = browserEnv(),
): RumBootstrapConfig | null => {
  const app = env.NEXT_PUBLIC_RUM_APP?.trim() ?? '';
  const endpoint = (env.NEXT_PUBLIC_RUM_ENDPOINT?.trim() ?? '').replace(/\/+$/, '');
  const apiKey = env.NEXT_PUBLIC_RUM_API_KEY?.trim() ?? '';
  if (!app || !endpoint || !apiKey) {
    return null;
  }
  const replay = env.NEXT_PUBLIC_RUM_REPLAY === '1' || env.NEXT_PUBLIC_RUM_REPLAY === 'true';
  const rawRate = Number(env.NEXT_PUBLIC_RUM_REPLAY_SAMPLING_RATE);
  let replaySamplingRate = 0;
  if (replay) {
    replaySamplingRate = Number.isFinite(rawRate) && rawRate > 0 && rawRate <= 1 ? rawRate : 0.1;
  }
  const tracing = env.NEXT_PUBLIC_RUM_TRACING === '1' || env.NEXT_PUBLIC_RUM_TRACING === 'true';
  return {
    app,
    endpoint,
    apiKey,
    environment: env.NEXT_PUBLIC_RUM_ENVIRONMENT?.trim() || 'development',
    replay,
    replaySamplingRate,
    tracing,
  };
};
