import { expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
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
    expect(english[key], key).not.toMatch(/[\u3400-\u9fff]/);
  }
});

it('ITSM 源码中使用的静态词条都有中英文翻译', () => {
  const keys = new Set(Object.keys(flatten(en)));
  const nonTranslationKeys = new Set(['itsm.ticketListView']);
  const root = dirname(dirname(fileURLToPath(import.meta.url)));
  const missing: string[] = [];
  const visit = (directory: string) => {
    for (const entry of readdirSync(directory, { withFileTypes: true })) {
      const path = join(directory, entry.name);
      if (entry.isDirectory()) { visit(path); continue; }
      if (!/\.(ts|tsx)$/.test(entry.name) || /\.test\.(ts|tsx)$/.test(entry.name)) continue;
      const source = readFileSync(path, 'utf8');
      for (const match of source.matchAll(/['"](itsm\.[A-Za-z][A-Za-z0-9_.]*)['"]/g)) {
        if (!keys.has(match[1]) && !nonTranslationKeys.has(match[1])) missing.push(`${path}: ${match[1]}`);
      }
    }
  };
  visit(root);
  expect(missing).toEqual([]);
});
