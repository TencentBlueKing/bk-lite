'use client';

import React, { createContext, useContext, useLayoutEffect } from 'react';

export interface SidebarChromeContextValue {
  collapsible: boolean;
  collapsed: boolean;
  collapseButton: React.ReactNode;
  registerToolbar: () => () => void;
}

export const SidebarChromeContext = createContext<SidebarChromeContextValue | null>(null);

export interface SidebarToolbarProps {
  children: React.ReactNode;
  className?: string;
}

export const SidebarToolbar: React.FC<SidebarToolbarProps> = ({
  children,
  className = '',
}) => {
  const chrome = useContext(SidebarChromeContext);

  const registerToolbar = chrome?.registerToolbar;

  useLayoutEffect(() => {
    if (!registerToolbar) return undefined;
    return registerToolbar();
  }, [registerToolbar]);

  return (
    <div className={`flex min-w-0 items-center gap-2 ${className}`.trim()}>
      <div className="min-w-0 flex-1">{children}</div>
      {chrome?.collapsible && !chrome.collapsed ? chrome.collapseButton : null}
    </div>
  );
};
