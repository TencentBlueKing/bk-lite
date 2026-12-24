import React from 'react';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { Modal } from 'antd';
import { afterEach, expect, it, vi } from 'vitest';
import { usePageLeave } from './page-leave';
import { renderItsm } from '../test-utils';
const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => router }));
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.clearAllMocks(); });
function Editor() { usePageLeave(true); return <a href="/itsp/workflow">返回列表</a>; }
it('英文环境放弃编辑后站内跳转走客户端路由', () => {
  const confirm = vi.spyOn(Modal, 'confirm').mockReturnValue({ destroy: vi.fn(), update: vi.fn() });
  renderItsm(<Editor />, { locale: 'en' });
  fireEvent.click(screen.getByRole('link'));
  expect(confirm).toHaveBeenCalledTimes(1);
  expect(confirm.mock.calls[0][0]).toMatchObject({
    title: 'Discard unsaved changes?',
    content: 'Your changes will be lost if you leave this page.',
    okText: 'Discard changes',
    cancelText: 'Continue editing',
  });
  expect(router.push).not.toHaveBeenCalled();
  confirm.mock.calls[0][0].onOk?.();
  expect(router.push).toHaveBeenCalledWith('/itsp/workflow');
});
