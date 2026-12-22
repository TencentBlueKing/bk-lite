import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import webpack from 'webpack';
import config from '../.storybook/main';

const previewSource = readFileSync('.storybook/preview.tsx', 'utf8');

assert.match(
  previewSource,
  /import AuthProvider from ['"]\.\/mocks\/auth['"];?/,
  'Storybook must mount its mock AuthProvider directly so production session recovery cannot run',
);
assert.doesNotMatch(
  previewSource,
  /import AuthProvider from ['"]@\/context\/auth['"];?/,
  'Storybook preview must not rely on webpack aliases to isolate the root AuthProvider',
);
async function checkStoryResolution() {
  assert.ok(config.webpackFinal);
  const context = { configType: 'DEVELOPMENT' } as Parameters<typeof config.webpackFinal>[1];
  const options = await config.webpackFinal({ mode: 'none', resolve: {} }, context);
  const mock = resolve('.storybook/mocks/auth.tsx');
  const aliases = options.resolve?.alias;
  assert.ok(aliases && !Array.isArray(aliases));
  assert.equal(aliases['@/context/auth$'], mock);

  const compiler = webpack(options);
  try {
    const factory = compiler.createNormalModuleFactory();
    const resolveRequest = async (request: string) => {
      const data = { request, context: resolve('src/stories') };
      await factory.hooks.beforeResolve.promise(data as Parameters<typeof factory.hooks.beforeResolve.promise>[0]);
      return data.request;
    };
    for (const request of ['@/context/auth', '@/context/auth.tsx', resolve('src/context/auth.tsx')]) {
      assert.equal(await resolveRequest(request), mock, request);
    }
    assert.equal(await resolveRequest('@/context/author'), '@/context/author');
  } finally {
    await new Promise<void>((done, fail) => compiler.close((error) => error ? fail(error) : done()));
  }
}

checkStoryResolution().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
