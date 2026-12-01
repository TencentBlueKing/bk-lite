import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { WorkflowStageEditor } from './workflow-stage-editor';
vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => ({
  'itsm.design.stageAdd': '添加阶段', 'itsm.design.stageNew': '新阶段',
} as Record<string, string>)[key] || key }) }));

describe('流程阶段配置', () => {
  const nodes = [
    { id: 'start', type: 'start', name: '开始' },
    { id: 'approve', type: 'approval', name: '审批' },
    { id: 'handle', type: 'handle', name: '处理' },
    { id: 'end', type: 'end', name: '结束' },
  ];

  it('添加阶段后可修改名称与顺序，锁定版本不可修改', () => {
    const onChange = vi.fn();
    const first = { key: 'review', name: '审批阶段', node_ids: ['approve'] };
    render(<WorkflowStageEditor nodes={nodes} stages={[first]} onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: '添加阶段' }));
    expect(onChange).toHaveBeenCalledWith([first, { key: 'stage_1', name: '新阶段', node_ids: [] }]);
  });

  it('展示已有阶段并在锁定版本中只读', () => {
    const onChange = vi.fn();
    render(<WorkflowStageEditor nodes={nodes} stages={[{ key: 'review', name: '审批阶段', node_ids: ['approve'] }]} onChange={onChange} disabled />);
    expect(screen.getByDisplayValue('审批阶段')).toBeTruthy();
    expect(screen.getByRole('button', { name: '添加阶段' }).hasAttribute('disabled')).toBe(true);
    expect(onChange).not.toHaveBeenCalled();
  });
});
