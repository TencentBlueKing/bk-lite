import type { DragEndEvent } from '@dnd-kit/core';
import { act, renderHook } from '@testing-library/react';
import { expect, it } from 'vitest';
import { useOptionRows } from '../optionRows';

const newRow = (index: number) => ({ name: '', order: index + 1 });

it('keeps the loaded model intact when changing, sorting and removing draft rows', () => {
  const saved = [{ name: 'Alpha', order: 1 }, { name: 'Beta', order: 2 }];
  const { result } = renderHook(() => useOptionRows(newRow));

  act(() => result.current.reset(saved));
  act(() => result.current.update(0, { name: 'Edited' }));
  act(() => result.current.onDragEnd({ active: { id: '0' }, over: { id: '1' } } as DragEndEvent));
  expect(result.current.items.map(row => row.name)).toEqual(['Beta', 'Edited']);
  act(() => result.current.remove(0));
  expect(result.current.items).toEqual([{ name: 'Edited', order: 1 }]);
  expect(saved).toEqual([{ name: 'Alpha', order: 1 }, { name: 'Beta', order: 2 }]);
});

it('leaves rows in place on a cancelled drag and starts an empty model with one row', () => {
  const { result } = renderHook(() => useOptionRows(newRow));
  act(() => result.current.add());
  act(() => result.current.onDragEnd({ active: { id: '0' }, over: null } as DragEndEvent));
  expect(result.current.items).toEqual([newRow(0), newRow(1)]);
  act(() => result.current.reset([]));
  expect(result.current.items).toEqual([newRow(0)]);
});

it('allows an empty public library while keeping the last model attribute row', () => {
  const model = renderHook(() => useOptionRows(newRow));
  const library = renderHook(() => useOptionRows(newRow, 0));
  expect(library.result.current.items).toEqual([]);
  act(() => library.result.current.add());
  expect(library.result.current.items).toEqual([newRow(0)]);
  act(() => {
    model.result.current.remove(0);
    library.result.current.remove(0);
  });
  expect(model.result.current.items).toEqual([newRow(0)]);
  expect(library.result.current.items).toEqual([]);
});
