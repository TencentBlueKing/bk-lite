import React from 'react';
import { STRATEGY_HINT_TEXT_CLASS } from './alertDurationFields';

export const GROUP_RULE_UNSAVED_MESSAGE =
  '这条规则还有未保存的修改，离开后不会保存。';

export type GroupRuleFocus = 'schedule' | 'notice' | 'members';

export const confirmLeaveGroupRule = (
  dirty: boolean,
  leave: () => void,
  confirm: (message: string, onOk: () => void) => void
) => {
  if (!dirty) {
    leave();
    return;
  }
  confirm(GROUP_RULE_UNSAVED_MESSAGE, leave);
};

export const buildPolicyGroupFocusUrl = ({
  monitorObjId,
  groupId,
  focus
}: {
  monitorObjId: string;
  groupId: string;
  focus: GroupRuleFocus;
}) => {
  const params = new URLSearchParams({
    objId: monitorObjId,
    groupId,
    rules: '1',
    focus
  });
  return `/monitor/event/policy-group?${params.toString()}`;
};

export const readPolicyGroupFocus = (
  params: Pick<URLSearchParams, 'get'> | null | undefined
): GroupRuleFocus | null => {
  const focus = params?.get('focus');
  if (focus === 'schedule' || focus === 'notice' || focus === 'members') {
    return focus;
  }
  return null;
};

export const stripPolicyGroupFocus = (search: string) => {
  const params = new URLSearchParams(search);
  params.delete('focus');
  const query = params.toString();
  return query
    ? `/monitor/event/policy-group?${query}`
    : '/monitor/event/policy-group';
};

export const GroupRuleTextLink = ({
  children,
  onClick
}: {
  children: string;
  onClick: () => void;
}) => (
  <button
    type="button"
    className="ml-1 cursor-pointer border-0 bg-transparent p-0 text-[var(--color-primary)]"
    onClick={onClick}
  >
    {children}
  </button>
);

export const GroupRuleNoticeHint = ({ onEdit }: { onEdit: () => void }) => (
  <div className={`mb-6 ${STRATEGY_HINT_TEXT_CLASS}`}>
    <span>通知和处理人在策略组上设置，保存这条规则不会改它们。</span>
    <GroupRuleTextLink onClick={onEdit}>去策略组修改</GroupRuleTextLink>
  </div>
);
