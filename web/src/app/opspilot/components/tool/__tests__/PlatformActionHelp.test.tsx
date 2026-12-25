import React from 'react';
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import PlatformActionHelp from '../PlatformActionHelp';

const get = vi.hoisted(() => vi.fn());
vi.mock('@/utils/request', () => ({ default: () => ({ get }) }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

afterEach(() => {
  cleanup();
  get.mockReset();
});

it('shows the example immediately and links to the full API reference only after a View grant', async () => {
  get.mockResolvedValue([{ children: [{ name: 'openapi_docs', operation: ['View'] }] }]);
  render(<PlatformActionHelp />);
  expect(screen.getByText('tool.platformActionExample')).toBeTruthy();
  expect(screen.queryByRole('link')).toBeNull();
  const link = await screen.findByRole('link');
  expect(link.getAttribute('href')).toBe('/system-manager/settings/openapi-docs');
  expect(link.getAttribute('target')).toBe('_blank');
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith('/core/api/get_user_menus/', expect.objectContaining({
    params: { name: 'system-manager' },
  }));
});

it.each(['no access', 'request failed'])('keeps usage guidance without the docs link on %s', async (reason) => {
  if (reason === 'request failed') get.mockRejectedValue(new Error('offline'));
  else get.mockResolvedValue([{ name: 'api_secret_key', operation: ['View'] }, { name: 'openapi_docs', operation: [] }]);
  await act(async () => { render(<PlatformActionHelp />); });
  expect(screen.getByText('tool.platformActionExample')).toBeTruthy();
  expect(screen.getByText('tool.platformActionScope')).toBeTruthy();
  expect(screen.queryByRole('link')).toBeNull();
});
