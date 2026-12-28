import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { CANVAS_TYPES } from '../../constants/canvasTypes';
import { getCanvasTarget } from '../../utils/canvasTarget';
import { useCanvasDraft } from '../useCanvasDraft';
import { useCanvasPeriodicRefresh } from '../useCanvasPeriodicRefresh';

const get = vi.hoisted(() => vi.fn());
vi.mock('@/utils/request', () => ({ default: () => ({ get }), HandledRequestError: class extends Error {} }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

beforeEach(() => {
  get.mockReset().mockResolvedValue([]);
});

it.each(CANVAS_TYPES)('%s 草稿用数值 ID，刷新持久化保留原 ID', async (kind) => {
  const target = getCanvasTarget(kind, { data_id: '007' }, false);
  const updateItem = vi.fn().mockResolvedValue(undefined);
  const { result } = renderHook(() => {
    useCanvasDraft({ ...target, editing: true, getPayload: vi.fn(), applyPayload: vi.fn() });
    return useCanvasPeriodicRefresh({
      ...target, savedInterval: 0, hasEditPermission: true, updateItem, onPeriodicRefresh: vi.fn(),
    });
  });
  await waitFor(() => expect(get).toHaveBeenCalledWith(`/operation_analysis/api/canvas_draft/${kind}/7/history/`));
  await act(async () => result.current.handleFrequencyChange(60000));
  expect(updateItem).toHaveBeenCalledWith(kind, '007', { refresh_interval: 60000 });
});

it.each([
  { editing: false, builtIn: false, shared: false, id: '1' },
  { editing: true, builtIn: true, shared: false, id: '1' },
  { editing: true, builtIn: false, shared: true, id: '1' },
  { editing: true, builtIn: false, shared: false, id: '0' },
  { editing: true, builtIn: false, shared: false, id: 'temp' },
])('只在可编辑的有效资源上加载历史 %o', ({ editing, builtIn, shared, id }) => {
  const target = getCanvasTarget('screen', { data_id: id, is_build_in: builtIn }, shared);
  renderHook(() => useCanvasDraft({ ...target, editing, getPayload: vi.fn(), applyPayload: vi.fn() }));
  expect(get).not.toHaveBeenCalled();
});
