import {
  DEFAULT_CONSOLE_CHROME_LAYOUT,
  DEFAULT_CONSOLE_SIDE_NAV_MODE,
  type ConsoleChromeLayout,
  type ConsoleSideNavMode,
} from './contract';

export const CONSOLE_CHROME_LAYOUT_STORAGE_KEY = 'console-chrome-layout';
export const CONSOLE_CHROME_LAYOUT_OWNER_KEY = 'console-chrome-layout-owner';
export const CONSOLE_SIDE_NAV_STORAGE_KEY = 'console-side-nav';

export const normalizeConsoleSideNavMode = (value: unknown): ConsoleSideNavMode => (
  value === 'collapsed' ? 'collapsed' : DEFAULT_CONSOLE_SIDE_NAV_MODE
);

export const readStoredConsoleSideNavMode = (): ConsoleSideNavMode => {
  if (typeof window === 'undefined') {
    return DEFAULT_CONSOLE_SIDE_NAV_MODE;
  }
  try {
    return normalizeConsoleSideNavMode(
      window.localStorage.getItem(CONSOLE_SIDE_NAV_STORAGE_KEY),
    );
  } catch {
    return DEFAULT_CONSOLE_SIDE_NAV_MODE;
  }
};

export const persistConsoleSideNavMode = (mode: ConsoleSideNavMode) => {
  try {
    window.localStorage.setItem(CONSOLE_SIDE_NAV_STORAGE_KEY, mode);
  } catch {
    // Storage may be unavailable in hardened/private browser contexts.
  }
};

export const isConsoleChromeLayout = (value: unknown): value is ConsoleChromeLayout => (
  value === 'classic' || value === 'app-top'
);

export const normalizeConsoleChromeLayout = (value: unknown): ConsoleChromeLayout => (
  isConsoleChromeLayout(value) ? value : DEFAULT_CONSOLE_CHROME_LAYOUT
);

const readStorageItem = (key: string): string | null => {
  if (typeof window === 'undefined') {
    return null;
  }
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
};

export const readStoredConsoleChromeLayout = (): ConsoleChromeLayout => (
  normalizeConsoleChromeLayout(readStorageItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY))
);

export const readStoredConsoleChromeLayoutOwner = (): string | null => {
  const owner = readStorageItem(CONSOLE_CHROME_LAYOUT_OWNER_KEY);
  return owner || null;
};

export const persistConsoleChromeLayout = (layout: ConsoleChromeLayout, ownerId?: string) => {
  try {
    window.localStorage.setItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY, layout);
    if (ownerId) {
      window.localStorage.setItem(CONSOLE_CHROME_LAYOUT_OWNER_KEY, ownerId);
    }
  } catch {
    // Storage may be unavailable in hardened/private browser contexts.
  }
};

export const clearConsoleChromeLayoutSession = () => {
  try {
    window.localStorage.removeItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY);
    window.localStorage.removeItem(CONSOLE_CHROME_LAYOUT_OWNER_KEY);
  } catch {
    // Storage may be unavailable in hardened/private browser contexts.
  }
};

export const resolveLoginConsoleChromeLayout = ({
  localLayout,
  localOwnerId,
  currentUserId,
  savedLayout,
}: {
  localLayout: string | null;
  localOwnerId: string | null;
  currentUserId: string;
  savedLayout: unknown;
}): ConsoleChromeLayout => {
  if (localOwnerId === currentUserId && isConsoleChromeLayout(localLayout)) {
    return localLayout;
  }
  if (isConsoleChromeLayout(savedLayout)) {
    return savedLayout;
  }
  if (!localOwnerId && isConsoleChromeLayout(localLayout)) {
    return localLayout;
  }
  return DEFAULT_CONSOLE_CHROME_LAYOUT;
};
