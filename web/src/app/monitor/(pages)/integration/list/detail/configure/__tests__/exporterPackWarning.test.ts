import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  exporterPackUploadHref,
  shouldShowExporterPackWarning,
} from '../exporterPackWarning';

describe('shouldShowExporterPackWarning', () => {
  it('shows for missing and unknown when applicable', () => {
    expect(shouldShowExporterPackWarning('missing')).toBe(true);
    expect(shouldShowExporterPackWarning('unknown')).toBe(true);
    expect(shouldShowExporterPackWarning('missing', true)).toBe(true);
  });

  it('hides for ready, not_applicable, empty, unset, and inapplicable plugins', () => {
    expect(shouldShowExporterPackWarning('ready')).toBe(false);
    expect(shouldShowExporterPackWarning('not_applicable')).toBe(false);
    expect(shouldShowExporterPackWarning('')).toBe(false);
    expect(shouldShowExporterPackWarning(undefined)).toBe(false);
    expect(shouldShowExporterPackWarning(null)).toBe(false);
    expect(shouldShowExporterPackWarning('missing', false)).toBe(false);
    expect(shouldShowExporterPackWarning('unknown', false)).toBe(false);
  });
});

describe('exporterPackUploadHref', () => {
  it('returns collector upload path when node app is present', () => {
    expect(exporterPackUploadHref([{ name: 'monitor' }, { name: 'node' }])).toBe(
      '/node-manager/collector'
    );
  });

  it('returns null when node app is absent', () => {
    expect(exporterPackUploadHref([{ name: 'monitor' }])).toBeNull();
    expect(exporterPackUploadHref([])).toBeNull();
    expect(exporterPackUploadHref(undefined)).toBeNull();
  });
});

describe('exporter pack warning wiring', () => {
  it('integration detail layout mounts warning for every exporter plugin page', () => {
    const layoutSource = readFileSync(
      resolve(
        process.cwd(),
        'src/app/monitor/(pages)/integration/list/detail/layout.tsx'
      ),
      'utf8'
    );
    const configureSource = readFileSync(
      resolve(
        process.cwd(),
        'src/app/monitor/(pages)/integration/list/detail/configure/page.tsx'
      ),
      'utf8'
    );
    expect(layoutSource).toContain('<ExporterPackWarning pluginId={pluginId} />');
    expect(layoutSource).not.toContain('collectType');
    expect(configureSource).not.toContain('ExporterPackWarning');
  });

  it('does not query node-manager HTTP APIs for pack status', () => {
    const warningSource = readFileSync(
      resolve(
        process.cwd(),
        'src/app/monitor/(pages)/integration/list/detail/configure/exporterPackWarning.tsx'
      ),
      'utf8'
    );
    const apiSource = readFileSync(
      resolve(process.cwd(), 'src/app/monitor/api/integration.ts'),
      'utf8'
    );
    expect(warningSource).not.toMatch(/node-manager\/api/);
    expect(warningSource).not.toMatch(/\/node_mgmt\//);
    const method = apiSource.match(
      /getCollectorPackStatus: async[\s\S]*?(?=\n      [a-zA-Z]+: async)/
    )?.[0];
    expect(method).toContain(
      '/monitor/api/monitor_plugin/${String(id)}/collector_pack_status/'
    );
    expect(method).not.toMatch(/node_mgmt/);
  });
});
