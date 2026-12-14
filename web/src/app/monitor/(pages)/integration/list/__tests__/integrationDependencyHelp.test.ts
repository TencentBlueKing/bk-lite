import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const root = dirname(fileURLToPath(import.meta.url));

const read = (rel: string) => readFileSync(resolve(root, rel), 'utf8');

const I18N_KEYS = [
  'dependencyHelp',
  'dependencyHelpTelegraf',
  'dependencyHelpExporter',
  'dependencyHelpStarGazer',
  'dependencyHelpSelfBuilt',
] as const;

describe('integration dependency help', () => {
  it('中英文都有采集依赖说明文案', () => {
    const zh = JSON.parse(read('../../../../locales/zh.json'));
    const en = JSON.parse(read('../../../../locales/en.json'));
    for (const locale of [zh, en]) {
      for (const key of I18N_KEYS) {
        expect(locale.monitor.integrations[key]).toBeTruthy();
      }
    }
    expect(zh.monitor.integrations.dependencyHelp).toBe('采集依赖说明');
    expect(zh.monitor.integrations.dependencyHelpTelegraf).toContain('Telegraf');
    expect(zh.monitor.integrations.dependencyHelpExporter).toContain('/metrics');
    expect(zh.monitor.integrations.dependencyHelpStarGazer).toContain('StarGazer');
    expect(zh.monitor.integrations.dependencyHelpSelfBuilt).toContain('API');
  });

  it('SearchActionBar actions 中问号在新建左侧且不依赖 Setting', () => {
    const page = read('../page.tsx');
    const actions = page.match(/<SearchActionBar[\s\S]*?actions=\{\(([\s\S]*?)\)\}/)?.[1] ?? '';
    expect(actions).toContain('IntegrationDependencyHelp');
    expect(actions).toContain("requiredPermissions={['Setting']}");
    expect(actions.indexOf('IntegrationDependencyHelp')).toBeLessThan(
      actions.indexOf("requiredPermissions={['Setting']}")
    );
    expect(page).not.toMatch(/集成[\s\S]{0,80}QuestionCircleOutlined/);
  });

  it('帮助抽屉固定四段静态说明且不拉插件列表', () => {
    const source = read('../integrationDependencyHelp.tsx');
    expect(source).toContain('QuestionCircleOutlined');
    expect(source).toContain("from '@/components/operate-drawer'");
    expect(source).toContain('aria-label');
    expect(source).toMatch(/INTEGRATION_DEPENDENCY_HELP_DRAWER_WIDTH = 420/);
    expect(source).toContain("id: 'telegraf'");
    expect(source).toContain("id: 'exporter'");
    expect(source).toContain("id: 'stargazer'");
    expect(source).toContain("id: 'selfBuilt'");
    expect(source).not.toMatch(/getPlugin|pluginGuidePanel|plugin list/i);
  });
});
