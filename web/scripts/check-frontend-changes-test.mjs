import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('./check-frontend-changes.sh', import.meta.url));
const related = fileURLToPath(new URL('./check-frontend-changes-related.mjs', import.meta.url));

function fixture(t) {
  const cwd = mkdtempSync(path.join(tmpdir(), 'frontend-checks-'));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const git = (...args) => execFileSync('git', args, { cwd, encoding: 'utf8' }).trim();
  git('init', '-q');
  const log = path.join(cwd, 'calls');
  writeFileSync(path.join(cwd, 'pnpm'), `#!/bin/sh
printf '%s\\n' "$@" >> "$LOG"
[ "$1" != "$FAIL" ]
`, { mode: 0o755 });
  return {
    stage(file) {
      mkdirSync(path.dirname(path.join(cwd, file)), { recursive: true });
      writeFileSync(path.join(cwd, file), '');
      git('add', '--', file);
    },
    git,
    run(project, diff = ['--cached'], fail = '') {
      writeFileSync(log, '');
      execFileSync('bash', [script, project, ...diff], {
        cwd,
        env: { ...process.env, PATH: cwd + path.delimiter + process.env.PATH, LOG: log, FAIL: fail },
        stdio: 'pipe',
      });
      return readFileSync(log, 'utf8').split('\n').filter(Boolean);
    },
  };
}

test('local pages lint literal names and propagate ESLint failures without a project check', (t) => {
  const { stage, run } = fixture(t);
  const file = "src/app/alarm/(pages)/[id]/告警 Joe's.tsx";
  stage(`web/${file}`);
  stage('web/scripts/example.ts');
  stage('web/src/components/__tests__/example.test.tsx');
  assert.deepEqual(run('web'), ['eslint', '--', file, 'src/components/__tests__/example.test.tsx']);
  assert.throws(() => run('web', ['--cached'], 'eslint'));
});

test('shared changes and removed contracts check types once, lint only surviving files', (t) => {
  const { stage, run, git } = fixture(t);
  stage('web/src/types/shared.ts');
  stage('web/src/locales/zh.json');
  const before = git('write-tree');
  git('rm', '-q', '-f', 'web/src/types/shared.ts', 'web/src/locales/zh.json');
  stage('web/src/app/cmdb/new.ts');
  const after = git('write-tree');
  assert.deepEqual(run('web', [before, after]), ['eslint', '--', 'src/app/cmdb/new.ts', 'type-check', 'test:ops-analysis-i18n']);
  stage('web/tsconfig.json');
  stage('web/src/app/(core)/layout.tsx');
  assert.throws(() => run('web', ['--cached'], 'type-check'));
});

test('mobile keeps i18n for local features and checks shared types for auth changes', (t) => {
  const { stage, run } = fixture(t);
  stage('mobile/src/features/todo/feed.ts');
  assert.deepEqual(run('mobile'), ['eslint', '--', 'src/features/todo/feed.ts', 'test:i18n']);
  stage('mobile/src/auth/session.ts');
  assert.deepEqual(run('mobile'), ['eslint', '--', 'src/auth/session.ts', 'src/features/todo/feed.ts', 'type-check', 'test:i18n']);
});

test('PR runs only related Web tests, never an empty Vitest selection', (t) => {
  const { stage, run } = fixture(t);
  stage('web/src/app/alarm/package.json');
  assert.deepEqual(run('web', ['--related', '--cached']), ['type-check']);
  const file = 'src/app/alarm/utils/alertActionAccess.ts';
  stage('web/' + file);
  assert.deepEqual(run('web', ['--related', '--cached']), [
    'eslint', '--', file, 'type-check',
    'exec', 'node', 'scripts/check-frontend-changes-related.mjs', file,
  ]);
  assert.throws(() => run('web', ['--related', '--cached'], 'exec'));
});

test('a clean PR checkout prepares the dashboard registry without global type generation', (t) => {
  const { stage, run } = fixture(t);
  const file = 'src/app/monitor/(pages)/view/page.tsx';
  stage('web/' + file);
  assert.deepEqual(run('web', ['--related', '--cached']), [
    'eslint', '--', file, 'prepare-enterprise', 'exec', 'node', 'scripts/check-frontend-changes-related.mjs', file,
  ]);
});

test('deleting a local dependency checks remaining callers, including after a cross-app move', (t) => {
  const { stage, run, git } = fixture(t);
  stage('web/package.json');
  stage('web/src/app/alarm/utils/alertActionAccess.ts');
  const before = git('write-tree');
  git('rm', '-q', '-f', 'web/src/app/alarm/utils/alertActionAccess.ts');
  assert.deepEqual(run('web', [before, git('write-tree')]), ['type-check']);
  stage('web/src/app/cmdb/utils/access.ts');
  assert.deepEqual(run('web', [before, git('write-tree')]), ['eslint', '--', 'src/app/cmdb/utils/access.ts', 'type-check']);
});

test('app contracts trigger a type check and an ESLint config change replaces per-file lint', (t) => {
  const { stage, run } = fixture(t);
  stage('web/src/app/alarm/types/alarms.ts');
  assert.deepEqual(run('web'), ['eslint', '--', 'src/app/alarm/types/alarms.ts', 'type-check']);
  stage('web/eslint.config.mjs');
  assert.deepEqual(run('web'), ['lint', 'type-check']);
  stage('mobile/scripts/mobile-todo-test.mjs');
  assert.deepEqual(run('mobile'), ['eslint', '--', 'scripts/mobile-todo-test.mjs']);
  stage('mobile/eslint.config.mjs');
  assert.deepEqual(run('mobile'), ['lint']);
});

test('chat-content changes cover both package tests and consumers', (t) => {
  const { stage, run } = fixture(t);
  const file = 'packages/chat-content/src/Markdown.tsx';
  stage('web/' + file);
  assert.deepEqual(run('web', ['--related', '--cached']), [
    'eslint', '--', file, 'type-check',
    'exec', 'vitest', 'run', 'packages/chat-content/__tests__',
    'exec', 'node', 'scripts/check-frontend-changes-related.mjs', file,
  ]);
});

test('mixed Node and Vitest dependencies propagate failures from either runner', (t) => {
  const cwd = mkdtempSync(path.join(tmpdir(), 'frontend-runners-'));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  symlinkSync(fileURLToPath(new URL('../node_modules', import.meta.url)), path.join(cwd, 'node_modules'), 'dir');
  mkdirSync(path.join(cwd, 'src'));
  writeFileSync(path.join(cwd, 'src/value.ts'), 'export const value = 1;');
  writeFileSync(path.join(cwd, 'src/unrelated.test.ts'), "throw new Error('unrelated');");
  writeFileSync(path.join(cwd, 'src/node.test.ts'), `
    import test from 'node:test';
    import assert from 'node:assert/strict';
    import { value } from './value';
    test('node sentinel', () => assert.equal(value, Number(process.env.NODE_EXPECTED)));
  `);
  writeFileSync(path.join(cwd, 'src/vitest.test.ts'), `
    import { expect, test } from 'vitest';
    import { value } from './value';
    test('vitest sentinel', () => expect(value).toBe(Number(process.env.VITEST_EXPECTED)));
  `);
  const env = { ...process.env };
  delete env.NODE_TEST_CONTEXT;
  const run = (node, vitest) => spawnSync(process.execPath, [related, 'src/value.ts'], {
    cwd, encoding: 'utf8', env: { ...env, NODE_EXPECTED: node, VITEST_EXPECTED: vitest },
  });
  const passing = run('1', '1');
  assert.equal(passing.status, 0, passing.stderr);
  const nodeFailure = run('2', '1');
  assert.equal(nodeFailure.status, 1);
  assert.match(nodeFailure.stdout, /node sentinel/);
  const vitestFailure = run('1', '2');
  assert.equal(vitestFailure.status, 1);
  assert.match(vitestFailure.stdout + vitestFailure.stderr, /vitest sentinel/);
});

test('shared styles alone do not trigger type generation', (t) => {
  const { stage, run } = fixture(t);
  stage('web/src/app/(core)/components/top-menu/index.module.scss');
  assert.deepEqual(run('web'), []);
});

test('mobile PR combines related suites once and propagates a failed suite', (t) => {
  const { stage, run } = fixture(t);
  stage('mobile/src/app/todo/page.tsx');
  stage('mobile/src/features/monitor/model.ts');
  const diff = ['--related', '--cached'];
  assert.deepEqual(run('mobile', diff), [
    'eslint', '--', 'src/app/todo/page.tsx', 'src/features/monitor/model.ts', 'test:i18n',
    'run', 'test:monitor-assets', 'run', 'test:platform-shell', 'run', 'test:todo',
  ]);
  assert.throws(() => run('mobile', diff, 'run'));
});

test('shared mobile changes expand to the Node suite and never invoke Vitest', (t) => {
  const { stage, run } = fixture(t);
  stage('mobile/src/app/login/page.tsx');
  const diff = ['--related', '--cached'];
  assert.deepEqual(run('mobile', diff).slice(-4), ['run', 'test:h5-auth', 'run', 'test:im-login']);
  stage('mobile/src/api/request.ts');
  assert.deepEqual(run('mobile', diff), [
    'eslint', '--', 'src/api/request.ts', 'src/app/login/page.tsx',
    'type-check', 'test:i18n', 'run', 'test:node:features',
  ]);
});
