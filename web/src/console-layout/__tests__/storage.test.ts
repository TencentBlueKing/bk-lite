import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  CONSOLE_CHROME_LAYOUT_OWNER_KEY,
  CONSOLE_CHROME_LAYOUT_STORAGE_KEY,
  CONSOLE_SIDE_NAV_STORAGE_KEY,
  clearConsoleChromeLayoutSession,
  normalizeConsoleChromeLayout,
  normalizeConsoleSideNavMode,
  persistConsoleChromeLayout,
  persistConsoleSideNavMode,
  readStoredConsoleChromeLayout,
  readStoredConsoleChromeLayoutOwner,
  readStoredConsoleSideNavMode,
  resolveLoginConsoleChromeLayout,
} from '../storage';

describe('console chrome layout storage', () => {
  afterEach(() => {
    window.localStorage.removeItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY);
    window.localStorage.removeItem(CONSOLE_CHROME_LAYOUT_OWNER_KEY);
    window.localStorage.removeItem(CONSOLE_SIDE_NAV_STORAGE_KEY);
  });

  it('defaults the side nav to expanded and only accepts collapsed as the other mode', () => {
    expect(readStoredConsoleSideNavMode()).toBe('expanded');
    window.localStorage.setItem(CONSOLE_SIDE_NAV_STORAGE_KEY, 'hidden');
    expect(readStoredConsoleSideNavMode()).toBe('expanded');
    persistConsoleSideNavMode('collapsed');
    expect(window.localStorage.getItem(CONSOLE_SIDE_NAV_STORAGE_KEY)).toBe('collapsed');
    expect(readStoredConsoleSideNavMode()).toBe('collapsed');
    expect(normalizeConsoleSideNavMode('collapsed')).toBe('collapsed');
  });

  it('reads app-top when storage is empty or invalid', () => {
    expect(readStoredConsoleChromeLayout()).toBe('app-top');
    window.localStorage.setItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY, 'side');
    expect(readStoredConsoleChromeLayout()).toBe('app-top');
  });

  it('persists and reads classic', () => {
    persistConsoleChromeLayout('classic', 'user-1');
    expect(window.localStorage.getItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY)).toBe('classic');
    expect(readStoredConsoleChromeLayout()).toBe('classic');
    expect(readStoredConsoleChromeLayoutOwner()).toBe('user-1');
    expect(normalizeConsoleChromeLayout('classic')).toBe('classic');
    clearConsoleChromeLayoutSession();
    expect(window.localStorage.getItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY)).toBeNull();
    expect(readStoredConsoleChromeLayout()).toBe('app-top');
    expect(readStoredConsoleChromeLayoutOwner()).toBeNull();
  });

  it('keeps the current account layout on refresh and restores the server layout after re-login', () => {
    expect(resolveLoginConsoleChromeLayout({
      localLayout: 'classic',
      localOwnerId: 'user-1',
      currentUserId: 'user-1',
      savedLayout: 'app-top',
    })).toBe('classic');
    expect(resolveLoginConsoleChromeLayout({
      localLayout: 'classic',
      localOwnerId: null,
      currentUserId: 'user-1',
      savedLayout: 'app-top',
    })).toBe('app-top');
    expect(resolveLoginConsoleChromeLayout({
      localLayout: 'classic',
      localOwnerId: null,
      currentUserId: 'user-1',
      savedLayout: null,
    })).toBe('classic');
    expect(resolveLoginConsoleChromeLayout({
      localLayout: null,
      localOwnerId: null,
      currentUserId: 'user-1',
      savedLayout: 'classic',
    })).toBe('classic');
    expect(resolveLoginConsoleChromeLayout({
      localLayout: 'classic',
      localOwnerId: 'user-2',
      currentUserId: 'user-1',
      savedLayout: null,
    })).toBe('app-top');
    expect(resolveLoginConsoleChromeLayout({
      localLayout: null,
      localOwnerId: null,
      currentUserId: 'user-1',
      savedLayout: null,
    })).toBe('app-top');
  });
});
