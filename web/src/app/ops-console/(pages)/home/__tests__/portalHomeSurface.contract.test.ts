import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const source = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), '../page.tsx'),
  'utf8',
);

describe('ops-console portal home surface', () => {
  it('restores the portal background and keeps the container filling the viewport', () => {
    expect(source).toContain("mode === 'dark' ? 'bg-[url(/app/console_bg_dark.jpg)]' : 'bg-[url(/app/console_bg.jpg)]'");
    expect(source).toContain('min-h-[calc(100vh-58px)]');
    expect(source).toContain('bg-cover bg-top bg-no-repeat');
    expect(source).toContain('pb-12');
    expect(source).toContain('shrink-0');
    expect(source).not.toContain('pb-14');
    expect(source).not.toContain('system-bg.jpg');
  });

  it('keeps the welcome title at the 3000 size and reveals enter on hover or focus', () => {
    expect(source).toContain('mb-10 mt-6');
    expect(source).toContain('text-3xl font-bold mb-4');
    expect(source).not.toContain('text-[32px]');
    expect(source).toContain('gap-5');
    expect(source).toContain('opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100');
  });
});
