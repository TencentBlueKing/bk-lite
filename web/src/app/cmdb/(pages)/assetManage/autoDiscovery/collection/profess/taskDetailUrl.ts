export type TaskDetailUrlEffect =
  | { type: 'idle' }
  | { type: 'open'; taskId: string }
  | { type: 'close' };

/**
 * 详情抽屉由点击直接打开。地址栏里的 taskId 只负责深链和返回。
 * 没有 taskId 时不能把已经打开的抽屉关掉，否则点击后的一次渲染就会把它收起。
 */
export function resolveTaskDetailUrlEffect(input: {
  categoryReady: boolean;
  urlTaskId: string | null;
  previousUrlTaskId: string | null;
  detailVisible: boolean;
  currentTaskId: string | null;
  closing: boolean;
}): TaskDetailUrlEffect {
  if (!input.categoryReady) {
    return { type: 'idle' };
  }

  if (input.urlTaskId) {
    if (input.closing) {
      return { type: 'idle' };
    }
    // 抽屉已经开着时，以当前任务为准。地址栏里的旧 taskId 不能把用户刚点开的另一条盖回去。
    if (input.detailVisible && input.currentTaskId) {
      return { type: 'idle' };
    }
    return { type: 'open', taskId: input.urlTaskId };
  }

  if (input.previousUrlTaskId && input.detailVisible) {
    return { type: 'close' };
  }

  return { type: 'idle' };
}
