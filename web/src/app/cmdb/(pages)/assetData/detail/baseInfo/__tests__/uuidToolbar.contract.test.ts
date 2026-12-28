import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const source = readFileSync(
  resolve(dirname(fileURLToPath(import.meta.url)), '../list.tsx'),
  'utf8',
);

describe('asset detail UUID toolbar', () => {
  it('places the instance UUID on the left and keeps actions on the right', () => {
    expect(source).toContain('mb-3 flex flex-wrap items-center gap-x-4 gap-y-2');
    expect(source).toContain('ml-auto flex flex-wrap items-center gap-2');
    expect(source).not.toContain('mb-3 flex flex-wrap items-center justify-end gap-2');
  });
});
