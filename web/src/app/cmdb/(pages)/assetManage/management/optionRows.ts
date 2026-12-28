import { useState } from 'react';
import type { DragEndEvent } from '@dnd-kit/core';
import { arrayMove } from '@dnd-kit/sortable';

export const enumFields = [
  { key: 'id', label: 'PublicEnumLibrary.optionId' },
  { key: 'name', label: 'PublicEnumLibrary.optionName' },
] as const;

export function useOptionRows<T extends object>(
  newRow: (index: number) => T,
  minRows: 0 | 1 = 1,
) {
  const initialRows = () => minRows ? [newRow(0)] : [];
  const [items, setItems] = useState<T[]>(initialRows);

  function reset(rows?: T[]) {
    setItems(Array.isArray(rows) && rows.length >= minRows ? rows : initialRows());
  }

  function add() {
    setItems((rows) => [...rows, newRow(rows.length)]);
  }

  function remove(index: number) {
    setItems((rows) => rows.length > minRows ? rows.filter((_, i) => i !== index) : rows);
  }

  function update(index: number, patch: Partial<T>) {
    setItems((rows) => rows.map((row, i) => i === index ? { ...row, ...patch } : row));
  }

  function onDragEnd({ active, over }: DragEndEvent) {
    if (!over || active.id === over.id) return;
    const from = parseInt(String(active.id), 10);
    const to = parseInt(String(over.id), 10);
    setItems((rows) => arrayMove(rows, from, to));
  }

  return { items, setItems, reset, add, remove, update, onDragEnd };
}
