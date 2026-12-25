import { existsSync } from 'node:fs';
import path from 'node:path';
import { defineConfig } from 'vitest/config';
import { compilerOptions } from './tsconfig.json';

const monitorNavigation = compilerOptions.paths['@bk-lite/monitor-navigation']
  .map((file) => path.resolve(__dirname, file)).find((file) => existsSync(file));

export default defineConfig({
  resolve: {
    alias: {
      '@bk-lite/monitor-navigation': monitorNavigation,
      '@': path.resolve(__dirname, 'src'),
      '@bk-lite/chat-content': path.resolve(__dirname, 'packages/chat-content/src'),
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
  },
});
