import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import ToolSelector from '../toolSelector';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string, fallback?: string) => fallback || key }) }));
vi.mock('@/app/opspilot/api/skill', () => ({
  useSkillApi: () => ({ fetchSkillTools: async () => [
    { id: 2, name: 'ssh', display_name: 'SSH', params: { kwargs: [] } },
  ] }),
}));
vi.mock('../operateModal', () => ({ default: () => null }));
vi.mock('@/components/operate-modal', () => ({ default: () => null }));
afterEach(cleanup);

it('keeps unavailable bindings until the user explicitly removes the missing MCP', async () => {
  const onChange = vi.fn();
  render(<ToolSelector defaultTools={[
    { id: 9, name: '告警中心', rawName: 'alerts', isBuildIn: true, kwargs: [] },
    { id: 8, name: '私有 MCP', rawName: 'private-mcp', isBuildIn: false, kwargs: [] },
  ]} onChange={onChange} />);
  // 工具目录按当前账号过滤。打开页面不会改写智能体的已保存绑定。
  expect(await screen.findAllByText('当前目录不可见')).toHaveLength(2);
  expect(screen.getByText('私有 MCP')).toBeTruthy();
  expect(screen.getByText('告警中心')).toBeTruthy();
  expect(onChange).not.toHaveBeenCalled();

  fireEvent.click(screen.getByLabelText('删除 私有 MCP'));
  expect(onChange).toHaveBeenCalledTimes(1);
  const selected = onChange.mock.lastCall![0] as { id: number }[];
  expect(selected.map((tool) => tool.id)).toContain(9);
  expect(selected.map((tool) => tool.id)).not.toContain(8);
});
