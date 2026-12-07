import { readFile, stat } from 'node:fs/promises';
import { gzipSync } from 'node:zlib';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

// zlib.gzipSync of web/public/rum/bklite-rum-sdk.js at 0.1.0, before the tracing global.
const CDN_GZIP_BASELINE = 63_463;
const CDN_GZIP_BUDGET = 2_048;

describe('bklite-rum-sdk distribution', () => {
  it('keeps the core CDN script within 2KB gzip of the pre-tracing bundle', async () => {
    const source = await readFile(resolve(import.meta.dirname, '../dist/bklite-rum-sdk.cdn.js'));
    expect(gzipSync(source).length).toBeLessThanOrEqual(CDN_GZIP_BASELINE + CDN_GZIP_BUDGET);
  });

  it('keeps the optional tracing script under its size cap', async () => {
    const source = await readFile(resolve(import.meta.dirname, '../dist/bklite-rum-tracing.js'));
    const info = await stat(resolve(import.meta.dirname, '../dist/bklite-rum-tracing.js'));
    expect(info.size).toBeLessThan(520_000);
    expect(gzipSync(source).length).toBeLessThan(90_000);
    expect(source.toString('utf8')).not.toContain('getNoopAPI');
  });

  it('keeps the optional Replay recorder out of the transport bundle', async () => {
    const output = resolve(import.meta.dirname, '../dist/index.js');
    const [source, info] = await Promise.all([
      readFile(output, 'utf8'),
      stat(output),
    ]);
    expect(source).toContain('faro.session_recording.event');
    expect(source).not.toContain('recordDOM');
    expect(source).not.toContain('stylesheetManager');
    expect(info.size).toBeLessThan(100_000);
  });
});
