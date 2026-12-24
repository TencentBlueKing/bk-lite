'use client';

import { DndContext, DragOverlay, PointerSensor, pointerWithin, useDraggable, useDroppable, useSensor, useSensors, type CollisionDetection, type DragEndEvent, type DragMoveEvent, type DragStartEvent } from '@dnd-kit/core';
import { SortableContext, rectSortingStrategy, useSortable } from '@dnd-kit/sortable';
import { Button, Checkbox, DatePicker, Empty, Input, InputNumber, message, Radio, Select, Switch } from 'antd';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ALL_FIELDS, BASIC_FIELDS, CASCADE_TYPES, CHOICE_TYPES, FULL_ROW_TYPES, SCENE_FIELDS, SENIOR_FIELDS, fieldLabelId, type CatalogField } from '../constants/field-catalog';
import type { FormFieldSchema } from '../types';
import { SubProcessBinding } from './subprocess-field';
import { FieldFetchEditor } from './field-fetch-editor';
import { ConditionBuilder } from './condition-builder';
import { FieldCardTools } from './canvas-tools';
import { SplitEdge, useStoredWidth } from './designer-split';
import { FIELD_GROUP_COLOR, FieldGlyph } from './field-glyph';
import { useTranslation } from '@/utils/i18n';

const isDropContainer = (field: FormFieldSchema) => field.type === 'section' || (field.type === 'table' && Array.isArray(field.children));
const subformTypes = new Set(BASIC_FIELDS.map(field => field.type));

const WIDTHS = [
  { span: 3, label: '1/4' },
  { span: 4, label: '1/3' },
  { span: 6, label: '1/2' },
  { span: 8, label: '2/3' },
  { span: 9, label: '3/4' },
  { span: 12, label: '1' },
];

const columnClass: Record<number, string> = {
  3: 'col-span-3',
  4: 'col-span-4',
  6: 'col-span-6',
  8: 'col-span-8',
  9: 'col-span-9',
  12: 'col-span-12',
};

const fieldSpan = (field: FormFieldSchema) => {
  if (FULL_ROW_TYPES.has(field.type) || field.span === 24) {
    return 12;
  }
  return WIDTHS.some((item) => item.span === field.span) ? field.span || 6 : 6;
};

const visualRows = (list: FormFieldSchema[]) => {
  const rows: number[][] = [];
  let current: number[] = [];
  let used = 0;
  list.forEach((field, index) => {
    const span = fieldSpan(field);
    if (current.length && (field.rowBreak || used + span > 12)) {
      rows.push(current);
      current = [];
      used = 0;
    }
    current.push(index);
    used += span;
  });
  if (current.length) {
    rows.push(current);
  }
  return rows;
};

const equalSpan = (count: number) => (count <= 2 ? 6 : count === 3 ? 4 : 3);

const balanceKeys = (list: FormFieldSchema[], keys: string[]) => {
  const adjustable = keys.filter((key) => !FULL_ROW_TYPES.has(list.find((field) => field.key === key)?.type || ''));
  if (!adjustable.length || adjustable.length > 4) {
    return list;
  }
  const span = equalSpan(adjustable.length);
  const set = new Set(adjustable);
  return list.map((field) => (set.has(field.key) ? { ...field, span } : field));
};

const rowOf = (list: FormFieldSchema[], index: number) => visualRows(list).find((row) => row.includes(index)) || [index];

interface InsertGuide {
  anchor: string;
  edge: 'left' | 'right' | 'top' | 'bottom';
  scope: string;
  keys: string[];
}

const dropPoint = (event: DragEndEvent | DragMoveEvent) => {
  const start = event.activatorEvent;
  if (!start || !('clientX' in start) || !('clientY' in start)) {
    return null;
  }
  const x = start.clientX;
  const y = start.clientY;
  if (typeof x !== 'number' || typeof y !== 'number') {
    return null;
  }
  return { x: x + event.delta.x, y: y + event.delta.y };
};

const cardRects = (list: FormFieldSchema[]) => (
  [...document.querySelectorAll<HTMLElement>('[data-field-key]')]
    .map((element) => ({ key: element.dataset.fieldKey || '', rect: element.getBoundingClientRect() }))
    .filter((card) => list.some((item) => item.key === card.key))
);

const resolveGuide = (list: FormFieldSchema[], point: { x: number; y: number } | null, scope: string, skipKey = ''): InsertGuide | null => {
  if (!point || !list.length) {
    return null;
  }
  const cards = cardRects(list).filter((card) => card.key !== skipKey);
  const rows = visualRows(list).map((indexes) => {
    const visible = indexes.filter((index) => list[index].key !== skipKey);
    const rects = visible.map((index) => cards.find((card) => card.key === list[index].key)?.rect).filter((rect): rect is DOMRect => Boolean(rect));
    return {
      indexes: visible,
      top: rects.length ? Math.min(...rects.map((rect) => rect.top)) : 0,
      bottom: rects.length ? Math.max(...rects.map((rect) => rect.bottom)) : 0,
    };
  }).filter((row) => row.indexes.length && row.bottom > 0);
  const guideForRow = (indexes: number[], edge: 'top' | 'bottom'): InsertGuide => ({
    anchor: list[indexes[edge === 'top' ? 0 : indexes.length - 1]].key,
    edge,
    scope,
    keys: indexes.map((index) => list[index].key),
  });
  for (let index = 0; index < rows.length - 1; index += 1) {
    const upper = rows[index];
    const lower = rows[index + 1];
    const mid = (upper.bottom + lower.top) / 2;
    if (point.y >= upper.bottom - 18 && point.y <= lower.top + 18) {
      return point.y < mid ? guideForRow(upper.indexes, 'bottom') : guideForRow(lower.indexes, 'top');
    }
  }
  const band = rows.find((row) => point.y >= row.top && point.y <= row.bottom);
  if (!band) {
    if (rows[0] && point.y < rows[0].top) {
      return guideForRow(rows[0].indexes, 'top');
    }
    const last = rows[rows.length - 1];
    return last ? guideForRow(last.indexes, 'bottom') : null;
  }
  if (point.y <= band.top + 8) {
    return guideForRow(band.indexes, 'top');
  }
  if (point.y >= band.bottom - 8) {
    return guideForRow(band.indexes, 'bottom');
  }
  const items = band.indexes
    .map((index) => ({ index, rect: cards.find((card) => card.key === list[index].key)?.rect }))
    .filter((item): item is { index: number; rect: DOMRect } => Boolean(item.rect))
    .sort((left, right) => left.rect.left - right.rect.left);
  if (!items.length) {
    return guideForRow(band.indexes, 'bottom');
  }
  const blocked = items.some((item) => FULL_ROW_TYPES.has(list[item.index].type)) || band.indexes.length >= 4;
  if (blocked) {
    return guideForRow(band.indexes, point.y < band.top + (band.bottom - band.top) / 2 ? 'top' : 'bottom');
  }
  for (let index = 0; index < items.length - 1; index += 1) {
    const leftCard = items[index];
    const rightCard = items[index + 1];
    const seamStart = leftCard.rect.left + leftCard.rect.width * 0.35;
    const seamEnd = rightCard.rect.left + rightCard.rect.width * 0.65;
    if (point.x >= seamStart && point.x <= seamEnd) {
      return { anchor: list[leftCard.index].key, edge: 'right', scope, keys: [list[leftCard.index].key] };
    }
  }
  const first = items[0];
  const last = items[items.length - 1];
  if (point.x <= first.rect.left + first.rect.width * 0.65) {
    return { anchor: list[first.index].key, edge: 'left', scope, keys: [list[first.index].key] };
  }
  return { anchor: list[last.index].key, edge: 'right', scope, keys: [list[last.index].key] };
};

const applyGuide = (list: FormFieldSchema[], field: FormFieldSchema, guide: InsertGuide | null) => {
  if (!guide) {
    return [...list, field];
  }
  const index = list.findIndex((item) => item.key === guide.anchor);
  if (index < 0) {
    return [...list, field];
  }
  if (guide.edge === 'left') {
    return insertIntoRow(list, index, field);
  }
  if (guide.edge === 'right') {
    const row = rowOf(list, index);
    if (row.length >= 4 || row.some((item) => FULL_ROW_TYPES.has(list[item].type)) || FULL_ROW_TYPES.has(field.type)) {
      const next = [...list];
      next.splice(row[row.length - 1] + 1, 0, field);
      return next;
    }
    const next = [...list];
    next.splice(index + 1, 0, { ...field, rowBreak: false });
    const keys = row.map((item) => list[item].key);
    keys.splice(keys.indexOf(guide.anchor) + 1, 0, field.key);
    return balanceKeys(next, keys);
  }
  const row = rowOf(list, index);
  const at = guide.edge === 'top' ? row[0] : row[row.length - 1] + 1;
  const next = [...list];
  const span = FULL_ROW_TYPES.has(field.type) ? 12 : field.span || 6;
  next.splice(at, 0, { ...field, span, rowBreak: true });
  if (next[at + 1]) {
    next[at + 1] = { ...next[at + 1], rowBreak: true };
  }
  return next;
};

const insertIntoRow = (list: FormFieldSchema[], index: number, field: FormFieldSchema) => {
  const row = rowOf(list, index);
  const rowLocked = FULL_ROW_TYPES.has(field.type) || row.some((item) => FULL_ROW_TYPES.has(list[item].type));
  if (rowLocked) {
    const next = [...list];
    const at = row[row.length - 1] + 1;
    next.splice(at, 0, { ...field, span: FULL_ROW_TYPES.has(field.type) ? 12 : field.span });
    return next;
  }
  if (row.length >= 4) {
    const next = [...list];
    next.splice(row[row.length - 1] + 1, 0, field);
    return next;
  }
  const next = [...list];
  next.splice(index, 0, { ...field, rowBreak: false });
  const keys = row.map((item) => list[item].key);
  keys.splice(row.indexOf(index), 0, field.key);
  return balanceKeys(next, keys);
};

interface FormDesignerProps {
  fields: FormFieldSchema[];
  onChange: (fields: FormFieldSchema[]) => void;
}

function PaletteControl({
  item,
  onAdd,
}: {
  item: CatalogField;
  onAdd: (item: CatalogField) => void;
}) {
  const dragId = item.key ? `scene:${item.key}` : `control:${item.type}`;
  const { t } = useTranslation();
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: dragId,
    data: { catalogKey: item.key || item.type },
  });
  const origin = useRef<{ x: number; y: number } | null>(null);
  return (
    <div
      ref={setNodeRef}
      role="button"
      tabIndex={0}
      className={`group flex cursor-grab items-center gap-2 rounded-md px-2 py-1 text-left transition-colors hover:bg-[var(--color-fill-1)] focus-visible:outline focus-visible:outline-[var(--color-primary)] active:cursor-grabbing ${
        isDragging ? 'opacity-40' : ''
      }`}
      {...listeners}
      {...attributes}
      onPointerDown={(event) => {
        origin.current = { x: event.clientX, y: event.clientY };
        listeners?.onPointerDown?.(event);
      }}
      onClick={(event) => {
        const start = origin.current;
        if (start && Math.hypot(event.clientX - start.x, event.clientY - start.y) > 6) {
          return;
        }
        onAdd(item);
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onAdd(item);
        }
      }}
    >
      <span className="shrink-0" style={{ color: FIELD_GROUP_COLOR[item.group] }}>
        <FieldGlyph type={item.type} />
      </span>
      <span className="truncate text-xs text-[var(--color-text-1)]">
        {t(fieldLabelId(item))}
      </span>
    </div>
  );
}

function CanvasPane({ children, onBlankClick }: { children: ReactNode; onBlankClick?: () => void }) {
  const { setNodeRef, isOver } = useDroppable({ id: 'form-canvas' });
  return (
    <div
      id="itsm-form-canvas"
      ref={setNodeRef}
      className={`mx-auto h-full min-h-0 w-full flex-1 overflow-y-auto overscroll-contain bg-[var(--color-fill-1)] ${
        isOver ? 'outline outline-1 outline-[var(--color-primary)]' : ''
      }`}
      onClick={onBlankClick}
    >
      <div className="flex min-h-full shrink-0 flex-col bg-[var(--color-fill-1)] p-3 pb-0">
        <div className="flex flex-1 flex-col gap-4 bg-[var(--color-bg)] p-4 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
          {children}
        </div>
      </div>
    </div>
  );
}

function columnNames(field: FormFieldSchema, t: ReturnType<typeof useTranslation>['t']) {
  if (field.children?.length) return field.children.map(column => column.label || column.key);
  const names = String(field.props?.columns || '')
    .split('\n')
    .map((line) => line.split(':')[0].trim())
    .filter(Boolean);
  return names.length ? names : [1, 2].map(index => t('itsm.design.form.columnName', undefined, { index }));
}

function TableSketch({ field }: { field: FormFieldSchema }) {
  const { t } = useTranslation();
  const heads = columnNames(field, t);
  return (
    <div className="pointer-events-none overflow-hidden rounded border border-[var(--color-border)] text-xs">
      <div className="grid bg-[var(--color-fill-1)]" style={{ gridTemplateColumns: `repeat(${heads.length}, minmax(0,1fr))` }}>
        {heads.map((name) => (
          <div key={name} className="truncate px-2 py-1 text-[var(--color-text-3)]">{name}</div>
        ))}
      </div>
      <div className="px-2 py-2 text-[var(--color-text-3)]">{field.type === 'task' ? t('itsm.design.form.addTask') : t('itsm.design.form.noData')}</div>
    </div>
  );
}

function FieldPreview({ field }: { field: FormFieldSchema }) {
  const { t } = useTranslation();
  const options = field.source?.options || [];
  const layout = field.optionLayout === 'vertical' ? 'flex flex-col gap-1' : '';
  const placeholder = field.placeholder || t('itsm.design.form.chooseOption');
  if (field.type === 'radio') {
    return <Radio.Group disabled className={`pointer-events-none ${layout}`} options={options} />;
  }
  if (field.type === 'checkbox') {
    return <Checkbox.Group disabled className={`pointer-events-none ${layout}`} options={options} />;
  }
  if (field.type === 'select' || field.type === 'multiselect' || field.type === 'cascade' || field.type === 'multiCascade' || field.type === 'cmdb' || field.type === 'multiCmdb' || field.type === 'singleAssociateConfig' || field.type === 'associateConfig') {
    const multiple = field.type === 'multiselect' || field.type === 'multiCascade' || field.type === 'multiCmdb' || field.type === 'associateConfig';
    return <Select disabled className="pointer-events-none w-full" placeholder={placeholder} mode={multiple ? 'multiple' : undefined} options={options} />;
  }
  if (field.type === 'textarea' || field.type === 'richtext') {
    return <Input.TextArea disabled className="pointer-events-none" rows={field.type === 'richtext' ? 4 : field.rows || 2} placeholder={field.placeholder || t('itsm.design.form.enterValue')} />;
  }
  if (field.type === 'number' || field.type === 'calculate') {
    return <InputNumber disabled className="pointer-events-none w-full" placeholder={field.placeholder || String(field.props?.expr || t('itsm.design.form.enterValue'))} />;
  }
  if (field.type === 'date') {
    return <DatePicker disabled className="pointer-events-none w-full" />;
  }
  if (field.type === 'datetime') {
    return <DatePicker disabled showTime className="pointer-events-none w-full" />;
  }
  if (field.type === 'time') {
    return <DatePicker disabled picker="time" className="pointer-events-none w-full" />;
  }
  if (field.type === 'dateRange') {
    return <DatePicker.RangePicker disabled className="pointer-events-none w-full" />;
  }
  if (field.type === 'organization' || field.type === 'userGroup' || field.type === 'multiUserGroup') {
    return <Select disabled className="pointer-events-none w-full" placeholder={field.placeholder || t('itsm.design.form.chooseOrganization')} mode={field.type === 'multiUserGroup' ? 'multiple' : undefined} />;
  }
  if (field.type === 'user' || field.type === 'multiUser') {
    return <Select disabled className="pointer-events-none w-full" placeholder={field.placeholder || t('itsm.design.form.searchUsers')} mode={field.type === 'multiUser' ? 'multiple' : undefined} />;
  }
  if (field.type === 'attachment') {
    return <Button disabled className="pointer-events-none">{t('itsm.design.form.uploadAttachment')}</Button>;
  }
  if (field.type === 'link') {
    return <span className="text-sm text-[var(--color-primary)]">{String(field.props?.href || field.label || t('itsm.design.form.link'))}</span>;
  }
  if (field.type === 'table' || field.type === 'nestedTable' || field.type === 'task' || field.type === 'cab') {
    return <TableSketch field={field} />;
  }
  if (field.type === 'tab') {
    return <div className="rounded border border-[var(--color-border)] px-3 py-2 text-xs text-[var(--color-text-3)]">{field.label}</div>;
  }
  if (field.type === 'subProcessForm') {
    return <div className="rounded border border-dashed border-[var(--color-border)] px-3 py-3 text-xs text-[var(--color-text-3)]">{t('itsm.design.form.subprocessForm')}</div>;
  }
  if (field.type === 'signature') {
    return <div className="flex h-16 items-center justify-center rounded border border-dashed border-[var(--color-border)] text-xs text-[var(--color-text-3)]">{t('itsm.design.form.clickToSign')}</div>;
  }
  if (field.type === 'section') {
    return null;
  }
  return <Input disabled className="pointer-events-none" placeholder={field.placeholder || t('itsm.design.form.enterValue')} />;
}

function SortableCard({ field, selected, guide, onSelect, onCopy, onRemove, children }: { field: FormFieldSchema; selected: boolean; guide?: InsertGuide | null; onSelect: () => void; onCopy: () => void; onRemove: () => void; children?: ReactNode }) {
  const { attributes, listeners, setNodeRef, isDragging } = useSortable({ id: field.key, animateLayoutChanges: () => false });
  const edge = guide?.keys.includes(field.key) ? guide.edge : null;
  const line = 'pointer-events-none absolute z-10 rounded-full bg-[var(--color-primary)]';
  return (
    <div
      ref={setNodeRef}
      data-field-key={field.key}
      className={`group relative flex cursor-grab flex-col gap-2 rounded-md border-[1px] border-solid bg-[var(--color-bg)] px-3 py-2.5 active:cursor-grabbing ${columnClass[fieldSpan(field)]} ${field.rowBreak ? 'col-start-1' : ''} ${
        isDragging ? 'opacity-40' : ''
      } ${selected ? 'border-[var(--color-primary)]' : 'border-[var(--color-border)]'}`}
      {...attributes}
      {...listeners}
      onClick={(event) => {
        event.stopPropagation();
        onSelect();
      }}
    >
      {selected ? <FieldCardTools onCopy={onCopy} onDelete={onRemove} /> : null}
      <div className={`flex items-center ${selected ? 'pr-12' : ''}`}>
        <span className="min-w-0 truncate text-sm font-medium text-[var(--color-text-1)]">
          {field.required ? <span className="mr-0.5 text-[var(--color-fail)]">*</span> : null}
          {field.label}
        </span>
      </div>
      {children ?? <FieldPreview field={field} />}
      {edge === 'left' ? <span className={`${line} -left-2 bottom-1 top-1 w-0.5`} /> : null}
      {edge === 'right' ? <span className={`${line} -right-2 bottom-1 top-1 w-0.5`} /> : null}
      {edge === 'top' ? <span className={`${line} -top-2 right-1 left-1 h-0.5`} /> : null}
      {edge === 'bottom' ? <span className={`${line} -bottom-2 right-1 left-1 h-0.5`} /> : null}
    </div>
  );
}

function GroupDrop({
  field,
  selectedKey,
  guide,
  onSelect,
  onCopy,
  onRemove,
}: {
  field: FormFieldSchema;
  selectedKey: string;
  guide?: InsertGuide | null;
  onSelect: (key: string) => void;
  onCopy: (key: string) => void;
  onRemove: (key: string) => void;
}) {
  const { t } = useTranslation();
  const { setNodeRef } = useDroppable({ id: `group:${field.key}` });
  const children = field.children || [];
  const open = guide?.scope === field.key;
  return (
    <div
      ref={setNodeRef}
      data-group-key={field.key}
      className={`rounded-md border-[1px] border-dashed p-2 transition-[background-color,border-color,min-height,box-shadow] duration-200 ease-out ${open ? 'min-h-24 border-[var(--color-primary)] bg-[var(--color-primary-bg-active)] shadow-[inset_0_0_0_1px_var(--color-primary)]' : 'min-h-16 border-[var(--color-border)] bg-[var(--color-fill-1)]'}`}
    >
      <SortableContext items={children.map((item) => item.key)} strategy={rectSortingStrategy}>
        <div className="grid grid-cols-12 gap-2">
          {children.map((item) => (
            <SortableCard
              key={item.key}
              field={item}
              guide={guide}
              selected={item.key === selectedKey}
              onSelect={() => onSelect(item.key)}
              onCopy={() => onCopy(item.key)}
              onRemove={() => onRemove(item.key)}
            />
          ))}
        </div>
      </SortableContext>
      {children.length ? null : <div className={`py-3 text-center text-xs ${open ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-3)]'}`}>{open ? t('itsm.design.form.releaseToAdd') : field.type === 'table' ? t('itsm.design.form.dropBasicField') : t('itsm.design.form.dropIntoGroup')}</div>}
    </div>
  );
}

export function FormDesigner({ fields, onChange }: FormDesignerProps) {
  const { t } = useTranslation();
  const [selectedKey, setSelectedKey] = useState('');
  const [paletteTab, setPaletteTab] = useState<'type' | 'scene'>('type');
  const [draggingKey, setDraggingKey] = useState('');
  const [activeFieldId, setActiveFieldId] = useState('');
  const [guide, setGuide] = useState<InsertGuide | null>(null);
  const guideRef = useRef<InsertGuide | null>(null);
  const draggingRef = useRef(false);
  const skipClearRef = useRef(false);
  const holdClear = () => {
    skipClearRef.current = true;
    window.setTimeout(() => { skipClearRef.current = false; }, 0);
  };
  const updateGuide = (next: InsertGuide | null) => {
    guideRef.current = next;
    setGuide(next);
  };
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [leftWidth, setLeftWidth] = useStoredWidth('itsm-form-palette-width-v5', 210, 200, 360);
  const [rightWidth, setRightWidth] = useStoredWidth('itsm-form-inspector-width-v3', 380, 300, 480);
  const selected = fields.flatMap((field) => [field, ...(field.children || [])]).find((field) => field.key === selectedKey);
  const rowTable = fields.find(parent => parent.type === 'table' && parent.children?.some(child => child.key === selected?.key));
  const rowFields = rowTable?.children;
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  const removeField = (key: string) => {
    const visit = (list: FormFieldSchema[]): FormFieldSchema[] => list
      .filter((field) => field.key !== key)
      .map((field) => ({ ...field, children: field.children ? visit(field.children) : field.children }));
    const next = visit(fields);
    onChange(next);
    if (selectedKey === key) setSelectedKey('');
  };

  const copyField = (key: string) => {
    let copiedKey = '';
    const duplicate = (field: FormFieldSchema): FormFieldSchema => ({
      ...field,
      key: `${field.key}_${Math.random().toString(36).slice(2, 6)}`,
      children: field.children?.map(duplicate),
    });
    const visit = (list: FormFieldSchema[]): FormFieldSchema[] => list.flatMap((field) => {
      if (field.key === key) {
        const copied = duplicate(field);
        copiedKey = copied.key;
        return [field, copied];
      }
      return [{ ...field, children: field.children ? visit(field.children) : field.children }];
    });
    onChange(visit(fields));
    if (copiedKey) {
      setSelectedKey(copiedKey);
    }
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.key !== 'Backspace' && event.key !== 'Delete') || !selectedKey) {
        return;
      }
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) {
        return;
      }
      event.preventDefault();
      removeField(selectedKey);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [fields, selectedKey]);

  const patch = (key: string, next: Partial<FormFieldSchema>) => {
    const visit = (list: FormFieldSchema[]): FormFieldSchema[] => list.map((field) => (
      field.key === key
        ? { ...field, ...next }
        : { ...field, children: field.children ? visit(field.children) : field.children }
    ));
    onChange(visit(fields));
  };

  const usedKeys = new Set(fields.flatMap((field) => [field.key, ...(field.children || []).map((child) => child.key)]));

  const createField = (item: CatalogField): FormFieldSchema => {
    const baseKey = item.key || `${item.type}_${usedKeys.size + 1}`;
    const key = usedKeys.has(baseKey) ? `${baseKey}_${usedKeys.size + 1}` : baseKey;
    const choice = CHOICE_TYPES.has(item.type);
    return {
      key,
      type: item.type,
      children: item.type === 'table' ? [] : undefined,
      label: t(fieldLabelId(item)),
      span: FULL_ROW_TYPES.has(item.type) ? 12 : 6,
      placeholder: item.placeholder,
      state: 'default',
      hideValueClearMode: 'keep',
      hideLogic: 'visible',
      optionLayout: item.type === 'radio' || item.type === 'checkbox' ? 'horizontal' : undefined,
      rows: item.type === 'textarea' ? 3 : undefined,
      source: choice ? { type: 'static', options: [1, 2].map(index => ({ label: t('itsm.design.form.optionName', undefined, { index }), value: String(index) })) } : undefined,
    };
  };

  const add = (item: CatalogField) => {
    const field = createField(item);
    onChange([...fields, field]);
    setSelectedKey(field.key);
  };

  const catalogOf = (token: string) => ALL_FIELDS.find((item) => (item.key || item.type) === token);

  const onDragStart = (event: DragStartEvent) => {
    draggingRef.current = true;
    const token = String(event.active.data.current?.catalogKey || '');
    if (token) {
      setDraggingKey(token);
      setActiveFieldId('');
      return;
    }
    setActiveFieldId(String(event.active.id));
  };

  useEffect(() => {
    const release = () => {
      window.setTimeout(() => {
        if (!draggingRef.current) return;
        draggingRef.current = false;
        setDraggingKey('');
        setActiveFieldId('');
        updateGuide(null);
      }, 0);
    };
    window.addEventListener('pointerup', release);
    window.addEventListener('pointercancel', release);
    return () => {
      window.removeEventListener('pointerup', release);
      window.removeEventListener('pointercancel', release);
    };
  }, []);

  const refreshGuide = (event: DragMoveEvent) => {
    const point = dropPoint(event);
    const scroller = document.getElementById('itsm-form-canvas');
    if (scroller && point) {
      const rect = scroller.getBoundingClientRect();
      if (point.y > rect.bottom - 72) {
        scroller.scrollTop += 28;
      } else if (point.y < rect.top + 72) {
        scroller.scrollTop -= 28;
      }
    }
    const activeId = String(event.active.id);
    const group = [...document.querySelectorAll<HTMLElement>('[data-group-key]')].find((element) => {
      if (!point) {
        return false;
      }
      const rect = element.getBoundingClientRect();
      return point.x >= rect.left && point.x <= rect.right && point.y >= rect.top && point.y <= rect.bottom;
    });
    if (group) {
      const parent = fields.find((field) => field.key === group.dataset.groupKey);
      updateGuide(parent ? resolveGuide(parent.children || [], point, parent.key, activeId) ?? { scope: parent.key, anchor: '', edge: 'bottom', keys: [] } : null);
      return;
    }
    updateGuide(resolveGuide(fields, point, '', activeId.startsWith('control:') || activeId.startsWith('scene:') ? '' : activeId));
  };

  const onDragEnd = (event: DragEndEvent) => {
    holdClear();
    const guide = guideRef.current;
    const overId = String(event.over?.id ?? '');
    const currentGuide = overId.startsWith('group:') && guide?.scope !== overId.slice(6)
      ? { scope: overId.slice(6), anchor: '', edge: 'bottom' as const, keys: [] } : guide;
    const target = fields.find(item => item.key === currentGuide?.scope);
    const accepts = (field: FormFieldSchema) => {
      if (target?.type === 'table' && !subformTypes.has(field.type)) {
        message.info(t('itsm.design.form.chooseSubformBasicField'));
        return false;
      }
      return !target || !isDropContainer(field);
    };
    draggingRef.current = false;
    setDraggingKey('');
    setActiveFieldId('');
    updateGuide(null);
    const { active, over } = event;
    if (!over && !currentGuide) {
      return;
    }
    const token = String(active.data.current?.catalogKey || '');
    const catalog = catalogOf(token);
    if (catalog) {
      const field = createField(catalog);
      if (currentGuide?.scope) {
        if (!accepts(field)) {
          return;
        }
        onChange(fields.map((item) => (
          item.key === currentGuide.scope ? { ...item, children: applyGuide(item.children || [], field, currentGuide) } : item
        )));
        setSelectedKey(field.key);
        return;
      }
      onChange(applyGuide(fields, field, currentGuide));
      setSelectedKey(field.key);
      return;
    }
    if (!currentGuide || String(active.id) === currentGuide.anchor) {
      return;
    }
    const activeId = String(active.id);
    const moving = fields.find((field) => field.key === activeId)
      || fields.flatMap((field) => field.children || []).find((field) => field.key === activeId);
    if (!moving || !accepts(moving)) {
      return;
    }
    const rest = fields
      .filter((field) => field.key !== activeId)
      .map((field) => ({ ...field, children: field.children?.filter((child) => child.key !== activeId) }));
    if (currentGuide.scope) {
      onChange(rest.map((item) => (
        item.key === currentGuide.scope ? { ...item, children: applyGuide(item.children || [], moving, currentGuide) } : item
      )));
      return;
    }
    onChange(applyGuide(rest, moving, currentGuide));
  };

  const collision: CollisionDetection = (args) => {
    const inside = pointerWithin(args);
    const child = inside.find((item) => fields.some((field) => field.children?.some((entry) => entry.key === item.id)));
    if (child) {
      return [child];
    }
    const group = inside.find((item) => String(item.id).startsWith('group:'));
    if (group) {
      return [group];
    }
    const card = inside.find((item) => fields.some((field) => field.key === item.id));
    if (card) {
      return [card];
    }
    const canvas = inside.find((item) => item.id === 'form-canvas');
    return canvas ? [canvas] : [];
  };

  const dragging = catalogOf(draggingKey);
  const activeField = fields.flatMap((field) => [field, ...(field.children || [])]).find((field) => field.key === activeFieldId);
  const paletteGroups = paletteTab === 'type'
    ? [{ name: t('itsm.admin.basicFields'), tone: 'basic' as const, items: BASIC_FIELDS }, { name: t('itsm.admin.seniorFields'), tone: 'senior' as const, items: SENIOR_FIELDS }]
    : [{ name: t('itsm.admin.sceneFields'), tone: 'scene' as const, items: SCENE_FIELDS }];

  return (
    <DndContext sensors={sensors} collisionDetection={collision} onDragStart={onDragStart} onDragMove={refreshGuide} onDragEnd={onDragEnd} onDragCancel={() => { holdClear(); draggingRef.current = false; setDraggingKey(''); setActiveFieldId(''); updateGuide(null); }}>
    <div className="grid h-full min-h-0 grid-rows-[minmax(0,1fr)] items-stretch overflow-hidden bg-[var(--color-bg)]" style={{ gridTemplateColumns: `${leftOpen ? leftWidth : 28}px minmax(0,1fr) ${rightOpen ? rightWidth : 28}px` }}>
      <div className={`relative z-20 flex h-full min-h-0 flex-col gap-3 overflow-hidden bg-[var(--color-bg)] ${leftOpen ? 'py-3' : 'p-1'}`}>
        <SplitEdge edge="right" open={leftOpen} width={leftWidth} min={200} max={360} label={leftOpen ? t('itsm.design.form.collapseControls') : t('itsm.design.form.expandControls')} pointLeft={leftOpen} onWidth={setLeftWidth} onToggle={() => setLeftOpen((open) => !open)} />
        {leftOpen ? <>
        <div className="mr-3 grid grid-cols-2 gap-1 rounded-lg bg-[var(--color-fill-1)] p-1">
          <button type="button" className={`cursor-pointer rounded px-2 py-1 text-xs ${paletteTab === 'type' ? 'bg-[var(--color-bg)] font-medium text-[var(--color-text-1)]' : 'text-[var(--color-text-3)]'}`} onClick={() => setPaletteTab('type')}>{t('itsm.design.form.fieldTypes')}</button>
          <button type="button" className={`cursor-pointer rounded px-2 py-1 text-xs ${paletteTab === 'scene' ? 'bg-[var(--color-bg)] font-medium text-[var(--color-text-1)]' : 'text-[var(--color-text-3)]'}`} onClick={() => setPaletteTab('scene')}>{t('itsm.admin.sceneTab')}</button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="space-y-3 pr-3">
          {paletteGroups.map((group) => (
            <div key={group.name} className="flex flex-col gap-1.5">
              <div className="flex items-center gap-1.5 text-xs font-medium text-[var(--color-text-3)]">
                <span className="h-3 w-0.5 rounded-full" style={{ background: FIELD_GROUP_COLOR[group.tone] }} />
                {group.name}
              </div>
              {group.items.map((item) => (
                <PaletteControl key={item.key || item.type} item={item} onAdd={add} />
              ))}
            </div>
          ))}
          </div>
        </div>
        </> : null}
      </div>

      <div className="flex h-full min-h-0 flex-col overflow-hidden bg-[var(--color-fill-1)]">
        <CanvasPane onBlankClick={() => { if (!skipClearRef.current && !draggingRef.current) setSelectedKey(''); }}>
          <div className="text-sm font-medium text-[var(--color-text-1)]">{t('itsm.design.form.canvas')}</div>
          {fields.length ? (
            <SortableContext items={fields.map((field) => field.key)} strategy={rectSortingStrategy}>
              <div className="grid shrink-0 grid-cols-12 content-start gap-4">
                {fields.map((field) => (
                  <SortableCard
                    key={field.key}
                    field={field}
                    guide={guide}
                    selected={field.key === selected?.key}
                    onSelect={() => setSelectedKey(field.key)}
                    onCopy={() => copyField(field.key)}
                    onRemove={() => removeField(field.key)}
                  >
                    {isDropContainer(field) ? (
                      <GroupDrop field={field} guide={guide} selectedKey={selectedKey} onSelect={setSelectedKey} onCopy={copyField} onRemove={removeField} />
                    ) : null}
                  </SortableCard>
                ))}
              </div>
            </SortableContext>
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center rounded-lg border-[1px] border-dashed border-[var(--color-border)] bg-[var(--color-bg)] py-16">
              <Empty description={t('itsm.design.form.emptyCanvas')} />
            </div>
          )}
        </CanvasPane>
      </div>

      <div className="relative z-20 flex h-full min-h-0 flex-col overflow-hidden bg-[var(--color-bg)]">
        <SplitEdge edge="left" open={rightOpen} width={rightWidth} min={300} max={480} label={rightOpen ? t('itsm.design.form.collapseProperties') : t('itsm.design.form.expandProperties')} pointLeft={!rightOpen} onWidth={setRightWidth} onToggle={() => setRightOpen((open) => !open)} />
        {rightOpen ? <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto py-4 pr-4 pl-5">
        <div className="text-sm font-medium text-[var(--color-text-1)]">{t('itsm.design.form.fieldProperties')}</div>
        {selected ? (
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.fieldName')}</span>
              <Input value={selected.label} placeholder={t('itsm.design.form.fieldLabelPlaceholder')} onChange={(event) => patch(selected.key, { label: event.target.value })} />
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.fieldKey')}</span>
              <Input key={selected.key} defaultValue={selected.key} placeholder="key" onBlur={event => {
                const key = event.target.value.trim();
                if (key === selected.key) return;
                if (!key || usedKeys.has(key)) {
                  event.target.value = selected.key;
                  message.warning(t('itsm.design.form.uniqueFieldKey'));
                  return;
                }
                patch(selected.key, { key });
                setSelectedKey(key);
              }} />
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.placeholderText')}</span>
              <Input value={selected.placeholder || ''} placeholder={t('itsm.design.form.enterValue')} onChange={(event) => patch(selected.key, { placeholder: event.target.value })} />
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.description')}</span>
              <Input.TextArea rows={3} value={selected.hint || ''} placeholder={t('itsm.design.form.enterValue')} onChange={(event) => patch(selected.key, { hint: event.target.value })} />
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.state')}</span>
              <div className="grid grid-cols-4 overflow-hidden rounded-lg border border-[var(--color-border)] text-xs">
                {([
                  ['default', t('itsm.design.form.stateDefault')],
                  ['disabled', t('itsm.design.form.stateDisabled')],
                  ['readonly', t('itsm.design.form.stateReadonly')],
                  ['hidden', t('itsm.design.form.stateHidden')],
                ] as const).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    className={`cursor-pointer px-1 py-1.5 ${(selected.state || 'default') === value ? 'bg-[var(--color-primary)] text-white' : 'bg-[var(--color-bg)] text-[var(--color-text-2)]'}`}
                    onClick={() => patch(selected.key, { state: value })}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            {(selected.state || 'default') === 'hidden' ? (
              <>
                <div className="flex flex-col gap-2">
                  <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.hiddenValueBehavior')}</span>
                  <Radio.Group
                    value={selected.hideValueClearMode || 'keep'}
                    options={[{ label: t('itsm.design.form.clearImmediately'), value: 'clear' }, { label: t('itsm.design.form.keepEnteredValue'), value: 'keep' }]}
                    onChange={(event) => patch(selected.key, { hideValueClearMode: event.target.value })}
                  />
                </div>
                <div className="flex flex-col gap-2">
                  <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.hiddenSubmitBehavior')}</span>
                  <Select
                    value={selected.hideLogic || 'visible'}
                    options={[{ value: 'visible', label: t('itsm.design.form.submitWhenVisible') }, { value: 'always', label: t('itsm.design.form.alwaysSubmit') }]}
                    onChange={(hideLogic) => patch(selected.key, { hideLogic })}
                  />
                </div>
              </>
            ) : null}
            <FieldFetchEditor key={selected.key} field={selected} fields={fields} tableKey={rowTable?.key} patch={patch} />
            <FieldTypeProps field={selected} patch={patch} />
            {CASCADE_TYPES.has(selected.type) ? (
              <div className="flex flex-col gap-2 rounded-lg border border-[var(--color-border)] p-3">
                <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.settings')}</span>
                <label className="flex cursor-pointer items-center gap-2 text-sm font-medium leading-5 text-[var(--color-text-2)]">
                  <input type="checkbox" className="cursor-pointer" checked={Boolean(selected.cascadeAnyLevel)} onChange={(event) => patch(selected.key, { cascadeAnyLevel: event.target.checked })} />
                  {t('itsm.design.form.allowAnyCascadeLevel')}
                </label>
                <label className="flex cursor-pointer items-center gap-2 text-sm font-medium leading-5 text-[var(--color-text-2)]">
                  <input type="checkbox" className="cursor-pointer" checked={selected.showCascadePath !== false} onChange={(event) => patch(selected.key, { showCascadePath: event.target.checked })} />
                  {t('itsm.design.form.showCascadePath')}
                </label>
              </div>
            ) : null}
            <div className="flex items-center justify-between rounded-lg bg-[var(--color-fill-1)] px-3 py-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.validationRequired')}</span>
              <Switch aria-label={t('itsm.design.form.validationRequired')} checked={Boolean(selected.required)} onChange={(required) => patch(selected.key, { required })} />
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.width')}</span>
              <div className="flex overflow-hidden rounded-lg border border-[var(--color-border)] text-xs">
                {WIDTHS.map((item, index) => {
                  const locked = FULL_ROW_TYPES.has(selected.type) && item.span !== 12;
                  return (
                    <button
                      key={item.span}
                      type="button"
                      disabled={locked}
                      className={`flex-1 px-1 py-1.5 ${index ? 'border-l border-[var(--color-border)]' : ''} ${fieldSpan(selected) === item.span ? 'bg-[var(--color-primary)] text-white' : 'bg-[var(--color-bg)] text-[var(--color-text-2)]'} ${locked ? 'cursor-not-allowed opacity-40' : 'cursor-pointer'}`}
                      onClick={() => patch(selected.key, { span: item.span })}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="flex flex-col gap-2">
              <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.visibilityConditions')}</span>
              <ConditionBuilder
                fields={(rowFields || fields).filter(field => field.key !== selected.key).map(field => field.key)}
                value={selected.visibleWhen || undefined}
                onChange={(visibleWhen) => patch(selected.key, { visibleWhen })}
              />
            </div>
          </div>
        ) : (
          <div className="flex flex-1 items-center justify-center text-xs text-[var(--color-text-3)]">{t('itsm.design.form.selectField')}</div>
        )}
        </div> : null}
      </div>
    </div>
    <DragOverlay dropAnimation={{ duration: 180, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' }}>
      {dragging ? (
        <div className="flex cursor-grabbing items-center gap-2 rounded-md bg-[var(--color-bg)] px-2 py-1.5 shadow-[0_8px_20px_rgba(0,0,0,0.12)]">
          <span className="shrink-0" style={{ color: FIELD_GROUP_COLOR[dragging.group] }}>
            <FieldGlyph type={dragging.type} />
          </span>
          <span className="text-xs text-[var(--color-text-1)]">{dragging.label}</span>
        </div>
      ) : activeField ? (
        <div className="cursor-grabbing rounded-md border-[1px] border-solid border-[var(--color-primary)] bg-[var(--color-bg)] px-3 py-2 shadow-[0_8px_20px_rgba(0,0,0,0.12)]">
          <span className="text-sm font-medium text-[var(--color-text-1)]">{activeField.label}</span>
        </div>
      ) : null}
    </DragOverlay>
    </DndContext>
  );
}

function FieldTypeProps({ field, patch }: { field: FormFieldSchema; patch: (key: string, next: Partial<FormFieldSchema>) => void }) {
  const { t } = useTranslation();
  const setProp = (key: string, value: unknown) => patch(field.key, { props: { ...field.props, [key]: value } });
  return (
    <>
      {field.type === 'select' && <div className="flex items-center justify-between rounded-lg bg-[var(--color-fill-1)] px-3 py-2">
        <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.defaultFirstOption')}</span>
        <Switch aria-label={t('itsm.design.form.defaultFirstOption')} checked={field.props?.defaultFirstOption === true} onChange={enabled => setProp('defaultFirstOption', enabled)} />
      </div>}
      {field.type === 'radio' || field.type === 'checkbox' ? (
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.layout')}</span>
          <Radio.Group
            value={field.optionLayout || 'horizontal'}
            options={[{ label: t('itsm.design.form.horizontal'), value: 'horizontal' }, { label: t('itsm.design.form.vertical'), value: 'vertical' }]}
            onChange={(event) => patch(field.key, { optionLayout: event.target.value })}
          />
        </div>
      ) : null}
      {field.type === 'number' ? (
        <div className="grid grid-cols-2 gap-2">
          <Input placeholder={t('itsm.design.form.minimum')} value={String(field.props?.min ?? '')} onChange={(event) => setProp('min', event.target.value)} />
          <Input placeholder={t('itsm.design.form.maximum')} value={String(field.props?.max ?? '')} onChange={(event) => setProp('max', event.target.value)} />
          <Input className="col-span-2" placeholder={t('itsm.design.form.decimalPlaces')} value={String(field.props?.precision ?? '')} onChange={(event) => setProp('precision', event.target.value)} />
        </div>
      ) : null}
      {field.type === 'textarea' ? (
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.visibleRows')}</span>
          <Input value={String(field.rows || 3)} onChange={(event) => patch(field.key, { rows: Number(event.target.value) || 3 })} />
        </div>
      ) : null}
      {field.type === 'time' ? (
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.timeStepMinutes')}</span>
          <Input value={String(field.props?.step ?? 1)} onChange={(event) => setProp('step', event.target.value)} />
        </div>
      ) : null}
      {field.type === 'attachment' ? (
        <div className="grid grid-cols-2 gap-2">
          <Input placeholder={t('itsm.design.form.maxCount')} value={String(field.props?.count ?? '')} onChange={(event) => setProp('count', event.target.value)} />
          <Input placeholder={t('itsm.design.form.sizeMb')} value={String(field.props?.size ?? '')} onChange={(event) => setProp('size', event.target.value)} />
        </div>
      ) : null}
      {field.type === 'section' ? (
        <div className="flex items-center justify-between rounded-lg border border-[var(--color-border)] px-3 py-2">
          <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.collapsedByDefault')}</span>
          <Switch checked={Boolean(field.props?.fold)} onChange={(fold) => setProp('fold', fold)} />
        </div>
      ) : null}
      {field.type === 'calculate' ? (
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.formula')}</span>
          <Input placeholder={t('itsm.design.form.formulaExample')} value={String(field.props?.expr || '')} onChange={(event) => setProp('expr', event.target.value)} />
        </div>
      ) : null}
      {field.type === 'link' ? (
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.linkAddress')}</span>
          <Input placeholder="https://" value={String(field.props?.href || '')} onChange={(event) => setProp('href', event.target.value)} />
        </div>
      ) : null}
      {field.type === 'subProcessForm' && <SubProcessBinding value={Number(field.props?.workflow_version_id) || undefined} onChange={(value) => setProp('workflow_version_id', value)} />}
      {(field.type === 'table' && !field.children) || field.type === 'nestedTable' || field.type === 'task' || field.type === 'cab' ? (
        <div className="flex flex-col gap-2">
          {field.children?.filter(column => column.type === 'select').map(column => (
            <label key={column.key} className="flex items-center justify-between text-sm font-medium leading-5 text-[var(--color-text-2)]">
              {t('itsm.design.form.columnDefaultFirstOption', undefined, { name: column.label })}
              <Switch aria-label={t('itsm.design.form.columnDefaultFirstOption', undefined, { name: column.label })} checked={column.props?.defaultFirstOption === true}
                onChange={enabled => patch(field.key, {children: field.children?.map(item => item.key === column.key
                  ? {...item, props: {...item.props, defaultFirstOption: enabled}} : item)})}/>
            </label>
          ))}
          <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.design.form.columnDefinitions')}</span>
          <Input.TextArea rows={3} value={String(field.props?.columns || '')} onChange={(event) => setProp('columns', event.target.value)} />
        </div>
      ) : null}
    </>
  );
}
