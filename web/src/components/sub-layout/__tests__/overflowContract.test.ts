import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../');
const subLayoutSource = readFileSync(resolve(root, 'index.tsx'), 'utf8');
const layoutSubLayoutSource = readFileSync(
  resolve(root, '../layout/sub-layout/index.tsx'),
  'utf8',
);
const subLayoutSideMenuSource = readFileSync(resolve(root, 'side-menu.tsx'), 'utf8');
const layoutSideMenuSource = readFileSync(
  resolve(root, '../layout/sub-layout/side-menu.tsx'),
  'utf8',
);
const layoutSideMenuShellSource = readFileSync(
  resolve(root, '../layout/sub-layout/sideMenuShell.tsx'),
  'utf8',
);

describe('WithSideMenuLayout overflow contract', () => {
  it.each([
    ['components/sub-layout', subLayoutSource],
    ['components/layout/sub-layout', layoutSubLayoutSource],
  ])('%s keeps main pane shrinkable so wide tables can scroll', (_label, source) => {
    expect(source).toMatch(/min-h-0 min-w-0 flex-1 flex-col overflow-hidden/);
    expect(source).toMatch(
      /flex-1 min-h-0 min-w-0 overflow-auto rounded-lg p-4/,
    );
    expect(source).toMatch(
      /flex h-full min-h-0 min-w-0 w-full grow flex-1 overflow-hidden/,
    );
    // 分段内容区必须是 column：默认 row 会把 Introduction 和表格排成左右两栏
    expect(source).toMatch(
      /flex min-h-0 min-w-0 w-full max-w-full flex-1 flex-col overflow-auto rounded-lg \[&>\*\]:w-full \[&>\*\]:max-w-full \[&>\*\]:min-w-0/,
    );
    expect(source).not.toMatch(
      /flex min-h-0 min-w-0 flex-1 overflow-auto rounded-lg/,
    );
    expect(source).not.toMatch(
      /className="min-h-0 min-w-0 w-full max-w-full flex-1 overflow-auto rounded-lg/,
    );
  });

  it.each([
    ['components/sub-layout/side-menu', subLayoutSideMenuSource],
    ['components/layout/sub-layout/side-menu', layoutSideMenuSource],
    ['components/layout/sub-layout/sideMenuShell', layoutSideMenuShellSource],
  ])('%s defaults module side menus away from flush', (_label, source) => {
    expect(source).toMatch(/flush = false/);
    expect(source).not.toMatch(/flush = true/);
  });

  it.each([
    ['components/sub-layout/side-menu', subLayoutSideMenuSource],
    ['components/layout/sub-layout/sideMenuShell', layoutSideMenuShellSource],
  ])('%s keeps pr-3 when the side menu is not flush', (_label, source) => {
    expect(source).toMatch(/pr-3/);
  });
});
