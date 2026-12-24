'use client';

import { tableColumn } from '@/components/custom-table/tableColumn';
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
      tableColumn('name', t('settings.actionRuleName'), {
        width: 150,
      }),
      tableColumn('trigger_events', t('settings.actionTriggerEvent'), {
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
      }),
      tableColumn('match_rules', t('settings.assignStrategy.formMatchingRules'), {
        width: 250,
        render: (matchRules: ActionRuleListItem['match_rules']) => (
          <Tooltip title={renderMatchRulesSummary(matchRules)}>
            <span className="truncate block max-w-[220px]">
              {renderMatchRulesSummary(matchRules)}
            </span>
          </Tooltip>
        ),
      }),
      tableColumn('action_type', t('settings.actionType'), {
        width: 120,
        render: (type: ActionRuleListItem['action_type']) => (
          <Tag>{actionTypeLabelMap[type] || type}</Tag>
        ),
      }),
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
