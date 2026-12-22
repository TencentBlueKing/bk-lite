import { useState } from 'react';
import type { DragEndEvent } from '@dnd-kit/core';
import { arrayMove } from '@dnd-kit/sortable';

export function useOptionRows<T extends object>(newRow: (index: number) => T) {
  const [items, setItems] = useState<T[]>(() => [newRow(0)]);

  function reset(rows?: T[]) {
    setItems(Array.isArray(rows) && rows.length ? rows : [newRow(0)]);
  }

  function add() {
    setItems((rows) => [...rows, newRow(rows.length)]);
  }

  function remove(index: number) {
    setItems((rows) => rows.length > 1 ? rows.filter((_, i) => i !== index) : rows);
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
