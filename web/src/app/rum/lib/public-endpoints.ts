const COLLECT_PATH = '/rum/v1/collect';
const REPLAY_PATH = '/rum/v1/replay';
const SDK_PATH = '/rum/bklite-rum-sdk.js';
/** Must match server/apps/rum/constants.py BKLITE_RUM_SDK_VERSION (packages/bklite-rum-sdk/src/release-artifact.test.ts). */
const SDK_PACKAGE_VERSION = '0.2.0';
const SDK_PACKAGE_PATH = `/rum/bklite-rum-sdk-${SDK_PACKAGE_VERSION}.tgz`;

export interface RumBrowserEndpoints {
  collectUrl: string;
  replayUrl: string;
  sdkCdnUrl: string;
  sdkPackageUrl: string;
};

function normalizeOrigin(value: string | undefined): string {
  const trimmed = (value || '').trim();
  if (!trimmed) return '';
  try {
    const url = new URL(trimmed);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return '';
    if (url.username || url.password || url.search || url.hash) return '';
    if (url.pathname !== '/' && url.pathname !== '') return '';
    return url.origin;
  } catch {
    return '';
  }
}

/**
 * Collect, replay, and the CDN script use the console origin.
 * RUM_PUBLIC_ORIGIN overrides that prefix. The NPM tarball stays on the
 * console origin: developers download it at build time, not from the ingest host.
 */
export function rumBrowserEndpoints(
  consoleOrigin: string,
  publicOrigin?: string,
): RumBrowserEndpoints {
  const origin = normalizeOrigin(publicOrigin) || normalizeOrigin(consoleOrigin);
  const packageOrigin = normalizeOrigin(consoleOrigin);
  return {
    collectUrl: origin ? `${origin}${COLLECT_PATH}` : '',
    replayUrl: origin ? `${origin}${REPLAY_PATH}` : '',
    sdkCdnUrl: origin ? `${origin}${SDK_PATH}` : '',
    sdkPackageUrl: packageOrigin ? `${packageOrigin}${SDK_PACKAGE_PATH}` : '',
  };
}
