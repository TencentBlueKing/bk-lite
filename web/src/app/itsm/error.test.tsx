import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ItsmError from './error';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
afterEach(() => { cleanup(); vi.clearAllMocks(); });

it('渲染异常只显示安全文案，并可重新尝试或返回', () => {
  const reset = vi.fn();
  render(<ItsmError error={new Error('internal secret')} reset={reset} />);
  expect(screen.queryByText(/internal secret/)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'itsm.common.tryAgain' }));
  expect(reset).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'itsm.common.back' }));
  expect(push).toHaveBeenCalledWith('/itsd/tickets');
});
