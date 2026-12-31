import fs from 'node:fs';
import { describe, expect, it } from 'vitest';

describe('screen AI write operate gate', () => {
  it('checks instance Operate before accepting a screen AI write', () => {
    const source = fs.readFileSync(
      'src/app/ops-analysis/(pages)/view/screen/index.tsx',
      'utf8',
    );
    const handlerStart = source.indexOf('registerToolResultHandler(SCREEN_APPLY_TOOL');
    const acceptStart = source.indexOf('acceptScreenAiWrite(', handlerStart);
    const gate = source.slice(handlerStart, acceptStart);
    expect(handlerStart).toBeGreaterThan(-1);
    expect(acceptStart).toBeGreaterThan(handlerStart);
    expect(gate).toContain('hasInstanceOperate(current.selectedScreenPermissions)');
  });
});
