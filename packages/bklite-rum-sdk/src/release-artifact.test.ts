import { access, readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const packageRoot = resolve(import.meta.dirname, '..');
const repoRoot = resolve(packageRoot, '../..');

describe('bklite-rum-sdk release artifact', () => {
  it('matches BKLITE_RUM_SDK_VERSION and publishes that tarball', async () => {
    const packageJson = JSON.parse(await readFile(resolve(packageRoot, 'package.json'), 'utf8')) as {
      name: string;
      version: string;
    };
    const constants = await readFile(resolve(repoRoot, 'server/apps/rum/constants.py'), 'utf8');
    const pinned = constants.match(/^BKLITE_RUM_SDK_VERSION = "([^"]+)"$/m)?.[1];
    const endpoints = await readFile(resolve(repoRoot, 'web/src/app/rum/lib/public-endpoints.ts'), 'utf8');
    const snippetVersion = endpoints.match(/^const SDK_PACKAGE_VERSION = '([^']+)';$/m)?.[1];

    expect(packageJson.name).toBe('bklite-rum-sdk');
    expect(packageJson.version).toBe(pinned);
    expect(snippetVersion).toBe(pinned);
    await expect(
      access(resolve(repoRoot, 'web/public/rum', `bklite-rum-sdk-${packageJson.version}.tgz`)),
    ).resolves.toBeUndefined();
  });
});
