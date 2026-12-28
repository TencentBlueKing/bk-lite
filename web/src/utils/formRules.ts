import type { ReactElement } from 'react';

// 缺省消息交给 Form 的 validateMessages，显式传入的空字符串仍由字段决定。
export function required(...args: [] | [message: string | ReactElement]) {
  return args.length ? [{ required: true, message: args[0] }] : [{ required: true }];
}
