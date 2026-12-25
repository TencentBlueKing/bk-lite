'use client';

import React, { createContext, useContext, useLayoutEffect, useRef, useState } from 'react';

export const SIDEBAR_COLLAPSE_BUTTON_WIDTH = 22;
export const SIDEBAR_TOOLBAR_BUTTON_GAP = 8;
export const SIDEBAR_TOOLBAR_BUTTON_RESERVE =
  SIDEBAR_COLLAPSE_BUTTON_WIDTH + SIDEBAR_TOOLBAR_BUTTON_GAP;

export interface SidebarChromeContextValue {
  collapsible: boolean;
  collapsed: boolean;
  placement: 'start' | 'end';
  registerToolbar: (element: HTMLElement | null) => () => void;
}

export const SidebarChromeContext = createContext<SidebarChromeContextValue | null>(null);

export interface SidebarToolbarProps {
  children: React.ReactNode;
  className?: string;
}

const readPadding = (value: string) => {
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : 0;
};

export const SidebarToolbar: React.FC<SidebarToolbarProps> = ({
  children,
  className = '',
}) => {
  const chrome = useContext(SidebarChromeContext);
  const toolbarRef = useRef<HTMLDivElement>(null);
  const [reserve, setReserve] = useState(0);
  const registerToolbar = chrome?.registerToolbar;
  const collapsible = chrome?.collapsible ?? false;
  const collapsed = chrome?.collapsed ?? false;
  const placement = chrome?.placement ?? 'start';

  useLayoutEffect(() => {
    if (!registerToolbar) return undefined;
    return registerToolbar(toolbarRef.current);
  }, [registerToolbar]);

  useLayoutEffect(() => {
    if (!collapsible || collapsed) {
      setReserve(0);
      return undefined;
    }

    const updateReserve = () => {
      const toolbar = toolbarRef.current;
      const inner = toolbar?.closest('[data-resizable-sidebar-inner]');
      if (!toolbar || !(inner instanceof HTMLElement)) return;

      const innerRect = inner.getBoundingClientRect();
      const toolbarRect = toolbar.getBoundingClientRect();
      const toolbarStyle = window.getComputedStyle(toolbar);
      const ancestorInset = placement === 'end'
        ? toolbarRect.left - innerRect.left
        : innerRect.right - toolbarRect.right;
      const toolbarPad = placement === 'end'
        ? readPadding(toolbarStyle.paddingInlineStart)
        : readPadding(toolbarStyle.paddingInlineEnd);
      setReserve(Math.max(0, Math.round(SIDEBAR_TOOLBAR_BUTTON_RESERVE - ancestorInset - toolbarPad)));
    };

    updateReserve();
    window.addEventListener('resize', updateReserve);
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(updateReserve);
    if (toolbarRef.current) observer?.observe(toolbarRef.current);
    const inner = toolbarRef.current?.closest('[data-resizable-sidebar-inner]');
    if (inner instanceof HTMLElement) observer?.observe(inner);

    return () => {
      window.removeEventListener('resize', updateReserve);
      observer?.disconnect();
    };
  }, [collapsible, collapsed, placement]);

  return (
    <div ref={toolbarRef} className={`flex min-w-0 items-center gap-2 ${className}`.trim()}>
      <div
        className="min-w-0 flex-1"
        style={placement === 'end' ? { paddingInlineStart: reserve } : { paddingInlineEnd: reserve }}
      >
        {children}
      </div>
    </div>
  );
};
