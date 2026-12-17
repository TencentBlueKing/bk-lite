// @vitest-environment node
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import {
  resolveCustomTemplateTypeKey,
  resolvePluginSourceBadge
} from '../pluginSourceBadge';

describe('resolveCustomTemplateTypeKey', () => {
  it.each(['api', 'pull', 'snmp', 'script'] as const)(
    'maps custom template type %s',
    (templateType) => {
      expect(resolveCustomTemplateTypeKey({ template_type: templateType })).toBe(
        templateType
      );
    }
  );

  it('returns empty for builtin', () => {
    expect(resolveCustomTemplateTypeKey({ template_type: 'builtin' })).toBe('');
  });

  it.each(['builtin', '', undefined] as const)(
    'returns empty when is_custom is true and template_type is %s',
    (templateType) => {
      expect(
        resolveCustomTemplateTypeKey({
          is_custom: true,
          template_type: templateType
        })
      ).toBe('');
    }
  );

  it('marks api template as self-built', () => {
    expect(
      resolvePluginSourceBadge({ template_type: 'api' }).showSelfBuilt
    ).toBe(true);
  });
});

describe('集成列表卡片类型标签', () => {
  it('calls resolveCustomTemplateTypeKey next to the self-built badge', () => {
    const pageSource = readFileSync(
      join(
        dirname(fileURLToPath(import.meta.url)),
        '../../(pages)/integration/list/page.tsx'
      ),
      'utf8'
    );
    expect(pageSource).toContain('resolveCustomTemplateTypeKey');
  });
});
