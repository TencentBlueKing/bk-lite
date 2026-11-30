import { expect, it } from 'vitest';
import en from './en.json';
import zh from './zh.json';

function flatten(value: unknown, prefix = ''): Record<string, string> {
  if (typeof value === 'string') return { [prefix]: value };
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error(`Invalid translation value: ${prefix}`);
  }
  return Object.fromEntries(
    Object.entries(value).flatMap(([key, child]) =>
      Object.entries(flatten(child, prefix ? `${prefix}.${key}` : key)),
    ),
  );
}

it('ITSM 中英文词条和插值变量保持一致', () => {
  const english = flatten(en);
  const chinese = flatten(zh);
  expect(Object.keys(english).sort()).toEqual(Object.keys(chinese).sort());
  for (const key of Object.keys(english)) {
    const placeholders = (text: string) =>
      [...text.matchAll(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g)].map(match => match[1]).sort();
    expect(placeholders(english[key]), key).toEqual(placeholders(chinese[key]));
  }
});
