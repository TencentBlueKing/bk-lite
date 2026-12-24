'use client';

import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { Tooltip } from 'antd';
import { MenuFoldOutlined, MenuUnfoldOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { clampWidth } from './clamp';
import {
  SidebarChromeContext,
  type SidebarChromeContextValue,
} from './sidebar-toolbar';
import styles from './index.module.scss';

export { SidebarToolbar } from './sidebar-toolbar';
export type { SidebarToolbarProps } from './sidebar-toolbar';

export interface ResizableSidebarProps {
  storageKey?: string;
  collapseStorageKey?: string;
  defaultWidth?: number;
  minWidth?: number;
  maxWidth?: number;
  collapsible?: boolean;
  placement?: 'start' | 'end';
  children: React.ReactNode;
}

const KEYBOARD_STEP = 16;
const DEFAULT_EXPAND_TOP = 12;

const readNumber = (key: string, fallback: number): number => {
  if (typeof window === 'undefined') return fallback;
  const raw = window.localStorage.getItem(key);
  const n = raw == null ? NaN : Number(raw);
  return Number.isFinite(n) ? n : fallback;
};

const readBool = (key: string): boolean => {
  if (typeof window === 'undefined') return false;
  return window.localStorage.getItem(key) === '1';
};

const ResizableSidebar: React.FC<ResizableSidebarProps> = ({
  storageKey = 'monitor.objectTree.width',
  collapseStorageKey,
  defaultWidth = 216,
  minWidth = 180,
  maxWidth = 480,
  collapsible = true,
  placement = 'start',
  children,
}) => {
  const { t } = useTranslation();
  const isEnd = placement === 'end';
  const wrapRef = useRef<HTMLDivElement>(null);
  const collapseButtonRef = useRef<HTMLButtonElement>(null);
  const [width, setWidth] = useState(defaultWidth);
  const [collapsed, setCollapsed] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [toolbarCount, setToolbarCount] = useState(0);
  const [expandTop, setExpandTop] = useState(DEFAULT_EXPAND_TOP);
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null);

  const persistWidth = useCallback((nextWidth: number) => {
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(storageKey, String(nextWidth));
    }
  }, [storageKey]);

  useEffect(() => {
    setWidth(clampWidth(readNumber(storageKey, defaultWidth), minWidth, maxWidth, defaultWidth));
    if (collapseStorageKey) setCollapsed(readBool(collapseStorageKey));
  }, [storageKey, collapseStorageKey, defaultWidth, minWidth, maxWidth]);

  const onMouseMove = useCallback(
    (e: MouseEvent) => {
      if (!dragRef.current) return;
      const delta = e.clientX - dragRef.current.startX;
      const next = clampWidth(
        dragRef.current.startWidth + (isEnd ? -delta : delta),
        minWidth,
        maxWidth,
        defaultWidth,
      );
      setWidth(next);
    },
    [minWidth, maxWidth, defaultWidth, isEnd],
  );

  const onMouseUp = useCallback(() => {
    dragRef.current = null;
    setDragging(false);
    document.removeEventListener('mousemove', onMouseMove);
    document.removeEventListener('mouseup', onMouseUp);
    setWidth(currentWidth => {
      persistWidth(currentWidth);
      return currentWidth;
    });
  }, [onMouseMove, persistWidth]);

  const onMouseDown = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      dragRef.current = { startX: e.clientX, startWidth: width };
      setDragging(true);
      document.addEventListener('mousemove', onMouseMove);
      document.addEventListener('mouseup', onMouseUp);
    },
    [width, onMouseMove, onMouseUp],
  );

  const resizeBy = useCallback((delta: number) => {
    setWidth(currentWidth => {
      const next = clampWidth(currentWidth + delta, minWidth, maxWidth, defaultWidth);
      persistWidth(next);
      return next;
    });
  }, [minWidth, maxWidth, defaultWidth, persistWidth]);

  const onHandleKeyDown = useCallback((e: React.KeyboardEvent<HTMLDivElement>) => {
    const growKey = isEnd ? 'ArrowLeft' : 'ArrowRight';
    const shrinkKey = isEnd ? 'ArrowRight' : 'ArrowLeft';
    if (e.key === growKey) {
      e.preventDefault();
      resizeBy(KEYBOARD_STEP);
    } else if (e.key === shrinkKey) {
      e.preventDefault();
      resizeBy(-KEYBOARD_STEP);
    } else if (e.key === 'Home') {
      e.preventDefault();
      setWidth(() => {
        persistWidth(minWidth);
        return minWidth;
      });
    } else if (e.key === 'End') {
      e.preventDefault();
      setWidth(() => {
        persistWidth(maxWidth);
        return maxWidth;
      });
    }
  }, [isEnd, resizeBy, persistWidth, minWidth, maxWidth]);

  useEffect(() => {
    return () => {
      document.removeEventListener('mousemove', onMouseMove);
      document.removeEventListener('mouseup', onMouseUp);
    };
  }, [onMouseMove, onMouseUp]);

  const captureExpandTop = useCallback(() => {
    const wrap = wrapRef.current;
    const button = collapseButtonRef.current;
    if (!wrap || !button) return;
    const wrapRect = wrap.getBoundingClientRect();
    const buttonRect = button.getBoundingClientRect();
    setExpandTop(Math.max(0, Math.round(buttonRect.top - wrapRect.top)));
  }, []);

  const toggleCollapsed = useCallback(() => {
    setCollapsed(currentCollapsed => {
      if (!currentCollapsed) captureExpandTop();
      const next = !currentCollapsed;
      if (collapseStorageKey && typeof window !== 'undefined') {
        window.localStorage.setItem(collapseStorageKey, next ? '1' : '0');
      }
      return next;
    });
  }, [captureExpandTop, collapseStorageKey]);

  const registerToolbar = useCallback(() => {
    setToolbarCount(count => count + 1);
    return () => setToolbarCount(count => Math.max(0, count - 1));
  }, []);

  const collapseLabel = t('common.collapseSidebar');
  const expandLabel = t('common.expandSidebar');

  const collapseButton = (
    <Tooltip title={collapseLabel}>
      <button
        ref={collapseButtonRef}
        type="button"
        className={styles.collapse}
        aria-expanded="true"
        aria-label={collapseLabel}
        onClick={toggleCollapsed}
      >
        {isEnd ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
      </button>
    </Tooltip>
  );

  const chromeValue = useMemo<SidebarChromeContextValue>(() => ({
    collapsible,
    collapsed,
    collapseButton,
    registerToolbar,
  }), [collapsible, collapsed, collapseButton, registerToolbar]);

  const showFallbackCollapse = collapsible && !collapsed && toolbarCount === 0;

  return (
    <SidebarChromeContext.Provider value={chromeValue}>
      <div
        ref={wrapRef}
        className={`${styles.wrap} ${dragging ? styles.dragging : ''} ${
          collapsed ? styles.collapsed : ''
        } ${isEnd ? styles.end : ''}`}
        data-sidebar-collapsed={collapsed ? 'true' : undefined}
        data-sidebar-placement={isEnd ? 'end' : 'start'}
      >
        <div className={styles.panel} style={{ width: collapsed ? 0 : width }}>
          <div className={styles.inner} style={{ width }}>
            {showFallbackCollapse ? (
              <div className={styles.fallbackCollapse}>{collapseButton}</div>
            ) : null}
            {children}
          </div>
        </div>
        {!collapsed && (
          <div
            className={styles.handle}
            role="separator"
            aria-orientation="vertical"
            aria-valuenow={width}
            aria-valuemin={minWidth}
            aria-valuemax={maxWidth}
            aria-label={t('common.resizeSidebar')}
            tabIndex={0}
            onMouseDown={onMouseDown}
            onKeyDown={onHandleKeyDown}
          />
        )}
        {collapsible && collapsed && (
          <Tooltip title={expandLabel}>
            <button
              type="button"
              className={styles.expand}
              style={{ top: expandTop }}
              aria-expanded="false"
              aria-label={expandLabel}
              onClick={toggleCollapsed}
            >
              {isEnd ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
            </button>
          </Tooltip>
        )}
      </div>
    </SidebarChromeContext.Provider>
  );
};

export default ResizableSidebar;
