'use client';

import React from 'react';
import { Button, Input } from 'antd';
import { DeleteOutlined, HolderOutlined } from '@ant-design/icons';
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';

import { FilterTokenInput } from '@/app/ops-analysis/components/filterTokenInput';
import { editorPromqlRows, type PromqlRow } from '@/app/ops-analysis/utils/promqlRows';

type PromqlTranslate = (
  key: string,
  defaultValue?: string,
  values?: Record<string, string | number>,
) => string;

interface PromqlQueryInputProps {
  t: PromqlTranslate;
  value?: string | PromqlRow[];
  onChange?: (value: string | PromqlRow[]) => void;
  id?: string;
  disabled?: boolean;
}

const rowId = (index: number) => String(index);

const PromqlQueryRow: React.FC<{
  id: string;
  row: PromqlRow;
  index: number;
  multiple: boolean;
  disabled: boolean;
  fieldId?: string;
  legendLabel: string;
  dragLabel: string;
  deleteLabel: string;
  onLegendChange: (legend: string) => void;
  onQueryChange: (query: string) => void;
  onDelete: () => void;
  t: PromqlTranslate;
}> = ({
  id,
  row,
  index,
  multiple,
  disabled,
  fieldId,
  legendLabel,
  dragLabel,
  deleteLabel,
  onLegendChange,
  onQueryChange,
  onDelete,
  t,
}) => {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id,
    disabled: disabled || !multiple,
  });

  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`flex items-center gap-2 ${isDragging ? 'relative z-10 bg-(--color-fill-1)' : ''}`}
    >
      {multiple ? (
        <button
          type="button"
          className="flex h-8 w-5 shrink-0 cursor-grab items-center justify-center border-0 bg-transparent p-0 text-(--color-text-3)"
          disabled={disabled}
          {...attributes}
          {...listeners}
          aria-label={dragLabel}
        >
          <HolderOutlined />
        </button>
      ) : null}
      <Input
        value={row.legend ?? ''}
        disabled={disabled}
        placeholder={legendLabel}
        aria-label={legendLabel}
        className="!w-32 shrink-0"
        onChange={(event) => onLegendChange(event.target.value)}
      />
      <div className="min-w-0 flex-1">
        <FilterTokenInput
          t={t}
          id={index === 0 ? fieldId : undefined}
          multiline
          rows={2}
          value={row.query ?? ''}
          onChange={onQueryChange}
          placeholder={t('common.inputTip', '请输入')}
          hint=""
          className="w-full resize-y"
          disabled={disabled}
        />
      </div>
      {multiple ? (
        <Button
          type="text"
          htmlType="button"
          size="small"
          className="!h-8 !w-7 shrink-0 !px-0 text-(--color-text-3)"
          icon={<DeleteOutlined />}
          aria-label={deleteLabel}
          disabled={disabled}
          onClick={onDelete}
        />
      ) : null}
    </div>
  );
};

export const PromqlQueryInput: React.FC<PromqlQueryInputProps> = ({
  t,
  value,
  onChange,
  id,
  disabled = false,
}) => {
  const rows = editorPromqlRows(value);
  const multiple = rows.length >= 2;
  const legendLabel = t('dashboard.promqlLegend', '图例');
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const writeRows = (next: PromqlRow[]) => {
    const kept = next.length ? next : [{ legend: '', query: '' }];
    if (kept.length === 1 && !kept[0].legend.trim()) {
      onChange?.(kept[0].query);
      return;
    }
    onChange?.(kept);
  };

  const updateRow = (index: number, patch: Partial<PromqlRow>) => {
    writeRows(rows.map((row, rowIndex) => (
      rowIndex === index ? { ...row, ...patch } : row
    )));
  };

  const onDragEnd = (event: DragEndEvent) => {
    const { active, over } = event;
    if (!over || active.id === over.id) {
      return;
    }
    const from = rows.findIndex((_, index) => rowId(index) === String(active.id));
    const to = rows.findIndex((_, index) => rowId(index) === String(over.id));
    if (from < 0 || to < 0) {
      return;
    }
    writeRows(arrayMove(rows, from, to));
  };

  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <SortableContext items={rows.map((_, index) => rowId(index))} strategy={verticalListSortingStrategy}>
        <div className="flex flex-col gap-2">
          {rows.map((row, index) => (
            <PromqlQueryRow
              key={rowId(index)}
              id={rowId(index)}
              row={row}
              index={index}
              multiple={multiple}
              disabled={disabled}
              fieldId={id}
              legendLabel={legendLabel}
              dragLabel={t('dashboard.promqlDrag', '拖拽排序')}
              deleteLabel={t('common.delete', '删除')}
              t={t}
              onLegendChange={(legend) => updateRow(index, { legend })}
              onQueryChange={(query) => updateRow(index, { query })}
              onDelete={() => writeRows(rows.filter((_, rowIndex) => rowIndex !== index))}
            />
          ))}
        </div>
      </SortableContext>
    </DndContext>
  );
};
