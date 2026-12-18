import React from 'react';
import { useTranslation } from '@/utils/i18n';
import { STRATEGY_HINT_TEXT_CLASS } from './alertDurationFields';

export type GroupRuleFocus = 'schedule' | 'notice' | 'members';

export const confirmLeaveGroupRule = (
  dirty: boolean,
  leave: () => void,
  confirm: (onOk: () => void) => void
) => {
  if (!dirty) {
    leave();
    return;
  }
  confirm(leave);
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

export const GroupRuleNoticeHint = ({ onEdit }: { onEdit: () => void }) => {
  const { t } = useTranslation();
  return (
    <div className={`mb-6 ${STRATEGY_HINT_TEXT_CLASS}`}>
      <span>{t('monitor.events.groupRuleNoticeTip')}</span>
      <GroupRuleTextLink onClick={onEdit}>
        {t('monitor.events.groupRuleEditInGroup')}
      </GroupRuleTextLink>
    </div>
  );
};
