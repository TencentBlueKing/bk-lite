'use client';

import { formatMatchRules } from '@/app/alarm/utils/multivalueRules';

import React, { useMemo } from 'react';
import OperateModal from './components/operateModal';
import RuleList from '../components/ruleList';
import { ActionRuleListItem } from '@/app/alarm/types/settings';
import { useSettingApi } from '@/app/alarm/api/settings';
import { Tag, Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { ACTION_TRIGGER_EVENTS, ACTION_TYPES } from '@/app/alarm/constants/settings';

const ActionRules: React.FC = () => {
  const { t } = useTranslation();
  const { getActionRuleList, deleteActionRule, patchActionRule } = useSettingApi();

  const triggerEventLabelMap = useMemo(
    () => Object.fromEntries(ACTION_TRIGGER_EVENTS.map(({ value, labelKey }) => [value, t(labelKey)])),
    [t]
  );

  const actionTypeLabelMap = useMemo(
    () => Object.fromEntries(ACTION_TYPES.map(({ value, labelKey }) => [value, t(labelKey)])),
    [t]
  );

  const renderMatchRulesSummary = (matchRules: ActionRuleListItem['match_rules']): string => {
    if (!matchRules || matchRules.length === 0) return '--';
    return formatMatchRules(matchRules, t);
  };

  const columns = useMemo(
    () => [
      {
        title: t('settings.actionRuleName'),
        dataIndex: 'name',
        key: 'name',
        width: 150,
      },
      {
        title: t('settings.actionTriggerEvent'),
        dataIndex: 'trigger_events',
        key: 'trigger_events',
        width: 220,
        render: (events: string[]) =>
          events && events.length > 0 ? (
            <div className="flex flex-wrap gap-1">
              {events.map((e) => (
                <Tag key={e}>{triggerEventLabelMap[e] || e}</Tag>
              ))}
            </div>
          ) : (
            '--'
          ),
      },
      {
        title: t('settings.assignStrategy.formMatchingRules'),
        dataIndex: 'match_rules',
        key: 'match_rules',
        width: 250,
        render: (matchRules: ActionRuleListItem['match_rules']) => (
          <Tooltip title={renderMatchRulesSummary(matchRules)}>
            <span className="truncate block max-w-[220px]">
              {renderMatchRulesSummary(matchRules)}
            </span>
          </Tooltip>
        ),
      },
      {
        title: t('settings.actionType'),
        dataIndex: 'action_type',
        key: 'action_type',
        width: 120,
        render: (type: ActionRuleListItem['action_type']) => (
          <Tag>{actionTypeLabelMap[type] || type}</Tag>
        ),
      },
    ],
    [t, triggerEventLabelMap, actionTypeLabelMap]
  );

  return (
    <RuleList<ActionRuleListItem>
      title={t('settings.actionRuleTitle')}
      content={t('settings.actionRuleMessage')}
      columns={columns}
      editor={OperateModal}
      fetchList={getActionRuleList}
      deleteItem={deleteActionRule}
      patchItem={patchActionRule}
    />
  );
};

export default ActionRules;
