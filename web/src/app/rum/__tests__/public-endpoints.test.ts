import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

import { rumBrowserEndpoints } from '@/app/rum/lib/public-endpoints';

function pinnedSdkVersion(): string {
  const constants = readFileSync(resolve(process.cwd(), '../server/apps/rum/constants.py'), 'utf8');
  const pinned = constants.match(/^BKLITE_RUM_SDK_VERSION = "([^"]+)"$/m)?.[1];
  if (!pinned) throw new Error('BKLITE_RUM_SDK_VERSION missing');
  return pinned;
}

function packageUrl(origin: string): string {
  return `${origin}/rum/bklite-rum-sdk-${pinnedSdkVersion()}.tgz`;
}

describe('rum browser endpoints', () => {
  it('uses the console origin and fixed paths', () => {
    expect(rumBrowserEndpoints('https://bklite.example.com')).toEqual({
      collectUrl: 'https://bklite.example.com/rum/v1/collect',
      replayUrl: 'https://bklite.example.com/rum/v1/replay',
      sdkCdnUrl: 'https://bklite.example.com/rum/bklite-rum-sdk.js',
      sdkPackageUrl: packageUrl('https://bklite.example.com'),
    });
  });

  it('keeps the install tarball on the console origin when ingest uses another host', () => {
    expect(
      rumBrowserEndpoints('http://127.0.0.1:3000', 'https://rum.example.com/'),
    ).toEqual({
      collectUrl: 'https://rum.example.com/rum/v1/collect',
      replayUrl: 'https://rum.example.com/rum/v1/replay',
      sdkCdnUrl: 'https://rum.example.com/rum/bklite-rum-sdk.js',
      sdkPackageUrl: packageUrl('http://127.0.0.1:3000'),
    });
  });

  it('ignores an override that is not an origin', () => {
    expect(
      rumBrowserEndpoints('https://bklite.example.com', 'https://evil.example/collect'),
    ).toEqual({
      collectUrl: 'https://bklite.example.com/rum/v1/collect',
      replayUrl: 'https://bklite.example.com/rum/v1/replay',
      sdkCdnUrl: 'https://bklite.example.com/rum/bklite-rum-sdk.js',
      sdkPackageUrl: packageUrl('https://bklite.example.com'),
    });
  });
});
