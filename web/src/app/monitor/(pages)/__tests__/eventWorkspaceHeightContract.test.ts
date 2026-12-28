import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');

describe('monitor event workspace height contract', () => {
  it('passes remaining pane height through the monitor layout', () => {
    const source = readFileSync(resolve(root, 'layout.tsx'), 'utf8');
    expect(source).toMatch(/flex h-full min-h-0 w-full flex-1 flex-col/);
  });

  it('lets the strategy tree and table fill remaining height instead of hugging empty rows', () => {
    const source = readFileSync(
      resolve(root, 'event/strategy/page.tsx'),
      'utf8',
    );
    const styles = readFileSync(resolve(root, 'event/strategy/index.module.scss'), 'utf8');
    for (const name of ['asset', 'assetTree', 'table']) {
      expect(source).toContain(`className={assetStyle.${name}}`);
      const rule = styles.split(`.${name} {`)[1]?.split('}')[0];
      expect(rule).toMatch(/display:\s*flex;/);
      expect(rule).toMatch(/^\s*height:\s*100%;/m);
      expect(rule).toMatch(/min-height:\s*0;/);
    }
    expect(source).toMatch(/className="min-h-0 min-w-0 flex-1">\s*<CustomTable/);
    expect(source).not.toMatch(/calc\(100vh/);
  });
});
