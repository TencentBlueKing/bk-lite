'use client';

import React, { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import {
  getAppStripOverflow,
  isScreenModeEnabled,
  resolveAppLandingHref,
  withScreenQuery,
} from '@/console-layout';
import {
  findAppTopNavActiveApp,
  isAppTopNavActive,
  shouldStayOnAppTopNavClick,
} from './appTopNavHomepage';
import type { ClientData, MenuItem } from '@/types/index';
import Icon from '@/components/icon';
import { resolveAppDisplayName } from '@/utils/appDisplayName';
import { useTranslation } from '@/utils/i18n';
import styles from './index.module.scss';

interface AppTopNavProps {
  apps: ClientData[];
  pathname: string | null;
  menus?: MenuItem[];
}

const AppTopNav = ({ apps, pathname, menus = [] }: AppTopNavProps) => {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const screenMode = isScreenModeEnabled(searchParams);
  const containerRef = useRef<HTMLDivElement>(null);
  const [overflow, setOverflow] = useState({ left: false, right: false });
  const origin = typeof window === 'undefined' ? '' : window.location.origin;
  const activeApp = findAppTopNavActiveApp(apps, pathname, origin, searchParams);

  const measureOverflow = useCallback(() => {
    const node = containerRef.current;
    if (!node) {
      return;
    }
    const next = getAppStripOverflow(node.scrollLeft, node.clientWidth, node.scrollWidth);
    setOverflow((prev) => (prev.left === next.left && prev.right === next.right ? prev : next));
  }, []);

  useLayoutEffect(() => {
    const node = containerRef.current;
    if (!node) {
      return;
    }

    measureOverflow();
    node.addEventListener('scroll', measureOverflow, { passive: true });
    window.addEventListener('resize', measureOverflow);
    const observer = new ResizeObserver(measureOverflow);
    observer.observe(node);

    return () => {
      node.removeEventListener('scroll', measureOverflow);
      window.removeEventListener('resize', measureOverflow);
      observer.disconnect();
    };
  }, [apps.length, measureOverflow]);

  useLayoutEffect(() => {
    const active = containerRef.current?.querySelector<HTMLElement>('[data-app-active="true"]');
    active?.scrollIntoView?.({ inline: 'nearest', block: 'nearest', behavior: 'instant' });
    measureOverflow();
  }, [activeApp?.url, apps.length, measureOverflow]);

  const handleWheel = (event: React.WheelEvent<HTMLDivElement>) => {
    const node = containerRef.current;
    if (!node || node.scrollWidth <= node.clientWidth) {
      return;
    }
    if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) {
      return;
    }
    node.scrollLeft += event.deltaY;
    event.preventDefault();
  };

  const scrollByDirection = (direction: -1 | 1) => {
    const node = containerRef.current;
    if (!node) {
      return;
    }
    const delta = Math.max(180, Math.round(node.clientWidth * 0.7)) * direction;
    if (typeof node.scrollBy === 'function') {
      node.scrollBy({ left: delta, behavior: 'smooth' });
      return;
    }
    node.scrollLeft += delta;
  };

  const maskClass = overflow.left && overflow.right
    ? '[mask-image:linear-gradient(to_right,transparent,#000_16px,#000_calc(100%-16px),transparent)] [-webkit-mask-image:linear-gradient(to_right,transparent,#000_16px,#000_calc(100%-16px),transparent)]'
    : overflow.left
      ? '[mask-image:linear-gradient(to_right,transparent,#000_16px,#000)] [-webkit-mask-image:linear-gradient(to_right,transparent,#000_16px,#000)]'
      : overflow.right
        ? '[mask-image:linear-gradient(to_right,#000_calc(100%-16px),transparent)] [-webkit-mask-image:linear-gradient(to_right,#000_calc(100%-16px),transparent)]'
        : '';

  return (
    <div
      role="navigation"
      aria-label={t('common.appList')}
      className="flex min-w-0 items-center gap-2 pr-2"
    >
      {overflow.left && (
        <StripArrow
          direction="left"
          label={t('common.scrollAppsLeft')}
          onClick={() => scrollByDirection(-1)}
        />
      )}
      <div
        ref={containerRef}
        data-app-strip
        onWheel={handleWheel}
        className={`flex min-w-0 flex-1 items-center justify-start gap-2.5 overflow-x-auto overflow-y-hidden [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden ${maskClass}`}
      >
        {apps.map((app) => (
          <AppTopNavItem
            key={app.url}
            app={app}
            active={isAppTopNavActive(app, pathname, origin, searchParams)}
            origin={origin}
            menus={menus}
            screenMode={screenMode}
          />
        ))}
      </div>
      {overflow.right && (
        <StripArrow
          direction="right"
          label={t('common.scrollAppsRight')}
          onClick={() => scrollByDirection(1)}
        />
      )}
    </div>
  );
};

const StripArrow = ({
  direction,
  label,
  onClick,
}: {
  direction: 'left' | 'right';
  label: string;
  onClick: () => void;
}) => {
  const Icon = direction === 'left' ? LeftOutlined : RightOutlined;
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="flex h-9 w-7 shrink-0 cursor-pointer appearance-none items-center justify-center rounded-md border-0 bg-transparent p-0 text-[14px] leading-none text-[var(--color-text-2)] shadow-none transition-colors hover:bg-[var(--color-components-nav-button-bg-hover)] hover:text-[var(--color-text-1)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--color-primary)]"
    >
      <Icon aria-hidden className={styles.stripArrowIcon} />
    </button>
  );
};

const AppTopNavItem = ({
  app,
  active,
  origin,
  menus,
  screenMode,
}: {
  app: ClientData;
  active: boolean;
  origin: string;
  menus: MenuItem[];
  screenMode: boolean;
}) => {
  const { t } = useTranslation();
  const target = useMemo(
    () => resolveAppLandingHref(app, origin, menus),
    [app, origin, menus],
  );
  const href = withScreenQuery(target.href, screenMode, origin);
  const className = `flex h-9 shrink-0 items-center rounded-md px-3 text-[14.5px] leading-[22px] ${active ? 'font-medium' : 'font-normal'} ${styles.menuCol} ${active ? styles.active : ''}`;
  const label = resolveAppDisplayName(app, t);
  const icon = (
    <Icon
      type={app.icon || app.name}
      className={`mr-1.5 h-4 w-4 shrink-0 ${active ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-3)]'}`}
    />
  );
  const stayOnCurrent = shouldStayOnAppTopNavClick(active, target);
  const handleClick = (event: React.MouseEvent<HTMLAnchorElement>) => {
    if (
      stayOnCurrent
      && !event.metaKey
      && !event.ctrlKey
      && !event.shiftKey
      && !event.altKey
    ) {
      event.preventDefault();
    }
  };

  if (target.mode === 'new-tab') {
    return (
      <a
        href={href}
        target="_blank"
        rel="noreferrer"
        data-app-active={active ? 'true' : undefined}
        className={className}
      >
        {icon}
        {label}
      </a>
    );
  }

  return (
    <Link
      href={href}
      prefetch={false}
      aria-current={active ? 'page' : undefined}
      data-app-active={active ? 'true' : undefined}
      className={className}
      onClick={handleClick}
    >
      {icon}
      {label}
    </Link>
  );
};

export default AppTopNav;
