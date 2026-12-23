import { describe, expect, it, vi } from 'vitest';
import { HandledRequestError } from '@/utils/request';
import { getItsmInlineError, ItsmInputError, shouldShowItsmToast, showItsmError } from './error-feedback';

describe('ITSM 错误展示', () => {
  it('请求已由全局提示处理时不重复弹出页面提示', () => {
    expect(shouldShowItsmToast(new HandledRequestError('包含接口内部信息', { status: 500 }))).toBe(false);
    expect(shouldShowItsmToast(new HandledRequestError('网络异常'))).toBe(true);
    expect(shouldShowItsmToast(new HandledRequestError('限流', { status: 429 }))).toBe(true);
  });

  it('取消请求不提示，局部错误使用安全文案', () => {
    const canceled = Object.assign(new Error('canceled'), { code: 'ERR_CANCELED' });
    expect(shouldShowItsmToast(canceled)).toBe(false);
    expect(getItsmInlineError(canceled, '加载失败')).toBeUndefined();
    expect(getItsmInlineError(new HandledRequestError('内部详情'), '加载失败')).toBe('加载失败');
    expect(getItsmInlineError(new Error('secret'), '加载失败')).toBe('加载失败');
    expect(getItsmInlineError(new ItsmInputError('请选择结束时间'), '加载失败')).toBe('请选择结束时间');
    expect(shouldShowItsmToast(new Error('secret'))).toBe(true);
    const notify = vi.fn();
    showItsmError(new Error('secret'), '操作失败', notify);
    expect(notify).toHaveBeenCalledWith('操作失败');
    showItsmError(new HandledRequestError('内部详情', { status: 500 }), '操作失败', notify);
    expect(notify).toHaveBeenCalledTimes(1);
    showItsmError(new HandledRequestError('内部详情', { status: 500 }), '操作失败', notify, true);
    expect(notify).toHaveBeenCalledTimes(2);
    showItsmError(new HandledRequestError('会话失效', { status: 401 }), '操作失败', notify, true);
    expect(notify).toHaveBeenCalledTimes(2);
    showItsmError(new ItsmInputError('请选择结束时间'), '操作失败', notify);
    expect(notify).toHaveBeenLastCalledWith('请选择结束时间');
  });
});
