import { expect, it } from 'vitest';
import { copyFields } from '../copyFields';

it('只读取白名单字段，缺失值显式覆盖旧值并保持对象引用', () => {
  const source: { style: object; unit?: string; extra: string } = {
    style: { width: 100 },
    get extra(): string { throw new Error('不应读取额外属性'); },
  };
  const patch = copyFields(source, ['unit', 'style']);
  expect(Object.keys(patch)).toEqual(['unit', 'style']);
  expect(patch.style).toBe(source.style);
  expect({ unit: 'ms', ...patch }.unit).toBeUndefined();
});
