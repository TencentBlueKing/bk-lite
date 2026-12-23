import type { FormFieldSchema } from '../types';

interface ApprovalNode {
  id: string;
  name: string;
  type: string;
}

type Translate = (id: string, defaultMessage?: string) => string;

/** 审批动作写入 Flowable 的 out_<节点>_result，供后续网关判断。 */
export function approvalOutcomeFields(nodes: ApprovalNode[], t?: Translate): FormFieldSchema[] {
  return nodes.filter(node => node.type === 'approval').map(node => ({
    key: `out_${node.id}_result`,
    label: `${node.name || node.id} · ${t ? t('itsm.design.branchCondition.approvalOutcome', '审批结果') : '审批结果'}`,
    type: 'select',
    source: { type: 'static', options: [
      { label: t ? t('itsm.action.approve', '同意') : '同意', value: 'approve' },
      { label: t ? t('itsm.action.reject', '驳回') : '驳回', value: 'reject' },
    ] },
  }));
}
