import { expect, it } from 'vitest';
import { approvalOutcomeFields } from './branch-condition-fields';

it('分支条件提供审批节点结果及可选值', () => {
  expect(approvalOutcomeFields([
    { id: 'approve_ops', name: '运维审批', type: 'approval' },
    { id: 'submit', name: '提单', type: 'submit' },
  ])).toEqual([{
    key: 'out_approve_ops_result', label: '运维审批 · 审批结果', type: 'select',
    source: { type: 'static', options: [{ label: '同意', value: 'approve' }, { label: '驳回', value: 'reject' }] },
  }]);
});
