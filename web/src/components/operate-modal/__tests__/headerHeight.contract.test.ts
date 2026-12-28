import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const modalStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');

describe('OperateModal header height', () => {
  it('keeps the single-line header at 48px with 20px side inset', () => {
    expect(modalStyle).toMatch(/min-height:\s*48px/);
    expect(modalStyle).not.toMatch(/min-height:\s*60px/);
    expect(modalStyle).toMatch(/padding:\s*0 52px 0 20px/);
    expect(modalStyle).toMatch(/top:\s*8px/);
    expect(modalStyle).toMatch(/inset-inline-end:\s*20px/);
  });
});
