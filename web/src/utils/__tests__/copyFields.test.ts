import { expect, it } from 'vitest';
import { copyFields } from '../copyFields';

it('按声明顺序读取字段，遇到异常后停止并保留原异常', () => {
  const reads: string[] = [];
  const error = new Error('field unavailable');
  const source = {
    get first() { reads.push('first'); return 1; },
    get second(): number { reads.push('second'); throw error; },
    get third() { reads.push('third'); return 3; },
  };

  let caught: unknown;
  try {
    copyFields(source, ['third', 'second', 'first']);
  } catch (failure) {
    caught = failure;
  }
  expect(caught).toBe(error);
  expect(reads).toEqual(['third', 'second']);
});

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
