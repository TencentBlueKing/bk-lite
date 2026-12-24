'use client';

import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react';
import { useTranslation } from '@/utils/i18n';

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}

export function useStoredWidth(storageKey: string, fallback: number, min: number, max: number) {
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const raw = window.localStorage.getItem(storageKey);
    if (raw == null || raw === '') {
      setWidth(fallback);
      return;
    }
    const parsed = Number(raw);
    if (Number.isFinite(parsed)) setWidth(clamp(parsed, min, max));
  }, [fallback, max, min, storageKey]);
  const update = (value: number) => {
    const next = clamp(value, min, max);
    setWidth(next);
    window.localStorage.setItem(storageKey, String(next));
  };
  return [width, update] as const;
}

/** 侧栏和画布之间的拖拽边。拖边改宽度，中间的按钮只负责收起。 */
export function SplitEdge({
  edge,
  open,
  width,
  min,
  max,
  label,
  pointLeft,
  onWidth,
  onToggle,
}: {
  edge: 'left' | 'right';
  open: boolean;
  width: number;
  min: number;
  max: number;
  label: string;
  pointLeft: boolean;
  onWidth: (value: number) => void;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null);

  useEffect(() => () => {
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
  }, []);

  const onMouseDown = (event: ReactMouseEvent) => {
    if (!open || (event.target as HTMLElement).closest('button')) return;
    event.preventDefault();
    dragRef.current = { startX: event.clientX, startWidth: width };
    setDragging(true);
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    const sign = edge === 'right' ? 1 : -1;
    const move = (next: MouseEvent) => {
      if (!dragRef.current) return;
      onWidth(dragRef.current.startWidth + sign * (next.clientX - dragRef.current.startX));
    };
    const up = () => {
      dragRef.current = null;
      setDragging(false);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      document.removeEventListener('mousemove', move);
      document.removeEventListener('mouseup', up);
    };
    document.addEventListener('mousemove', move);
    document.addEventListener('mouseup', up);
  };

  return (
    <div
      role={open ? 'separator' : undefined}
      aria-label={open ? t('itsm.designerSplit.resize') : undefined}
      aria-orientation={open ? 'vertical' : undefined}
      aria-valuemin={open ? min : undefined}
      aria-valuemax={open ? max : undefined}
      aria-valuenow={open ? width : undefined}
      className={`group absolute top-0 z-30 h-full w-2 ${edge === 'right' ? '-right-1' : '-left-1'} ${open ? 'cursor-col-resize' : ''}`}
      onMouseDown={onMouseDown}
    >
      <span
        aria-hidden
        className={`pointer-events-none absolute inset-y-0 left-1/2 w-px -translate-x-1/2 ${dragging ? 'bg-[var(--color-primary)]' : 'bg-[var(--color-border)]'} ${open ? 'group-hover:bg-[var(--color-primary)]' : ''}`}
      />
      <button
        type="button"
        aria-label={label}
        className="absolute top-1/2 left-1/2 flex h-10 w-[26px] -translate-x-1/2 -translate-y-1/2 cursor-pointer items-center justify-center rounded-md border-[1px] border-solid border-[var(--color-border)] bg-[var(--color-bg)] text-[var(--color-text-2)] shadow-[0_1px_3px_rgba(0,0,0,0.12)] hover:border-[var(--color-primary)] hover:text-[var(--color-primary)] focus-visible:outline focus-visible:outline-[var(--color-primary)]"
        onMouseDown={(event) => event.stopPropagation()}
        onClick={onToggle}
      >
        <svg width="12" height="12" viewBox="0 0 14 14" aria-hidden="true" className={edge === 'right' ? '-translate-x-1.5' : 'translate-x-1.5'}>
          <path d={pointLeft ? 'M9 2.5 L4.5 7 L9 11.5' : 'M5 2.5 L9.5 7 L5 11.5'} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
    </div>
  );
}
