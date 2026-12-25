import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { TooltipIconButton } from '..';

it('图标按钮共用提示和可访问名称，禁用后不触发操作', async () => {
  const onClick = vi.fn();
  const props = { label: '复制', icon: <span aria-hidden>+</span>, onClick };
  const { rerender } = render(<TooltipIconButton {...props} />);
  const button = screen.getByRole('button', { name: '复制' });
  fireEvent.mouseEnter(button);
  expect((await screen.findByRole('tooltip')).textContent).toBe('复制');
  fireEvent.click(button);
  expect(onClick).toHaveBeenCalledTimes(1);

  rerender(<TooltipIconButton {...props} label="已复制" disabled />);
  fireEvent.click(screen.getByRole('button', { name: '已复制' }));
  expect(onClick).toHaveBeenCalledTimes(1);
});
