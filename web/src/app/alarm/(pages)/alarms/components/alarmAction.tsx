'use client';

import React, { useEffect, useState } from 'react';
import AlarmAssignModal from './assignModal';
import PermissionWrapper from '@/components/permission';
import OperateModal from '@/components/operate-modal';
import { Button, Dropdown, Input, Menu, Modal, Tag, Tooltip, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { DownOutlined, MoreOutlined, QuestionCircleOutlined } from '@ant-design/icons';
import { AlarmActionProps, ActionType } from '@/app/alarm/types/alarms';
import { ActionRuleListItem } from '@/app/alarm/types/settings';
import { useAlarmApi } from '@/app/alarm/api/alarms';
import { useIncidentsApi } from '@/app/alarm/api/incidents';
import { useSettingApi } from '@/app/alarm/api/settings';
import { useSession } from 'next-auth/react';
import { showOperatorFailureMessages } from '@/app/alarm/utils/operatorResult';
import { alarmActionsForStatus, canManuallyTriggerAlertAction, canReassignAlert } from '@/app/alarm/utils/alertActionAccess';
import { shouldPromptActionOnClose } from '@/app/alarm/utils/closeActionPrompt';
import { useUserInfoContext } from '@/context/userInfo';
import { runManualActionTrigger } from './manualActionExecuteModal';

const AlarmAction: React.FC<AlarmActionProps> = ({
  rowData,
  btnSize = 'middle',
  displayMode = 'inline',
  showAll = false,
  from = 'alarm',
  maxVisible,
  leading = [],
  onAction,
}) => {
  const idKeyMap = {
    alarm: 'alert_id',
    incident: 'incident_id',
  };
  const { t } = useTranslation();
  const { data: session } = useSession();
  const { isSuperUser, loading: userInfoLoading } = useUserInfoContext();
  const allowSuperuserReassign = isSuperUser && !userInfoLoading;
  const { alertActionOperate, previewSourceClose } = useAlarmApi();
  const { incidentActionOperate } = useIncidentsApi();
  const { getActionRuleList, manualTriggerAction } = useSettingApi();
  const [assignVisible, setAssignVisible] = useState(false);
  const [closeVisible, setCloseVisible] = useState(false);
  const [closeReason, setCloseReason] = useState('');
  const [closeLoading, setCloseLoading] = useState(false);
  const [sourcePreview, setSourcePreview] = useState<{
    monitor_involved?: boolean;
    log_involved?: boolean;
  } | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [actionType, setActionType] = useState<ActionType>('assign');
  const [jobRules, setJobRules] = useState<ActionRuleListItem[]>([]);
  const [rulesLoading, setRulesLoading] = useState(false);
  const idList = rowData.map((item) => item[idKeyMap[from]]);
  const username = (session?.user as any)?.username;

  const isMine = () =>
    rowData.every((item) =>
      Array.isArray(item?.operator) ? item.operator.includes(username) : false
    );

  const apiNameMap = {
    alarm: alertActionOperate,
    incident: incidentActionOperate,
  };

  const allTypes: ActionType[] = (() => {
    if (from === 'alarm') {
      return ['assign', 'acknowledge', 'reassign', 'close'];
    }
    return ['acknowledge', 'close', 'reopen'];
  })();

  let statusActionMap: Record<string, ActionType[]>;
  if (from === 'alarm') {
    statusActionMap = {
      unassigned: ['assign'],
      pending: alarmActionsForStatus('pending', { isSuperUser: allowSuperuserReassign }),
      processing: ['reassign', 'close'],
      closed: [],
      auto_close: [],
    };
  } else {
    statusActionMap = {
      pending: ['acknowledge'],
      processing: ['close'],
      closed: ['reopen'],
      auto_close: [],
    };
  }

  let validStatusMap: Record<string, string[]>;
  if (from === 'alarm') {
    validStatusMap = {
      assign: ['unassigned'],
      acknowledge: ['pending'],
      reassign: ['processing'],
      close: ['processing'],
      auto_close: ['processing'],
    };
  } else {
    validStatusMap = {
      acknowledge: ['pending'],
      close: ['processing'],
      reopen: ['closed'],
    };
  }

  let availableTypes: ActionType[];
  if (showAll) {
    availableTypes = allTypes;
  } else if (rowData[0]?.status) {
    availableTypes = statusActionMap?.[rowData[0].status] || [];
  } else {
    availableTypes = [];
  }

  const isActionDisabled = (type: ActionType) => {
    if (!rowData.length) return true;
    if (from === 'alarm' && type === 'reassign') {
      return !rowData.every((item) =>
        canReassignAlert(
          { status: item.status, operator: item.operator },
          { username, isSuperUser: allowSuperuserReassign }
        )
      );
    }
    const allStatusValid = rowData.every((item) =>
      validStatusMap[type]?.includes(item.status)
    );
    const needMine = from === 'alarm' && type === 'acknowledge';
    return !allStatusValid || (needMine && !isMine());
  };

  const hasPusher = (pusher: string) =>
    rowData.some((item) =>
      (item.push_source_ids || []).map(String).includes(pusher)
    );
  const monitorFromRows = hasPusher('lite-monitor');
  const logFromRows = hasPusher('lite-log');
  const monitorInvolved = Boolean(sourcePreview?.monitor_involved) || monitorFromRows;
  const logInvolved = Boolean(sourcePreview?.log_involved) || logFromRows;
  const sourceInvolved = monitorInvolved || logInvolved;

  useEffect(() => {
    if (!closeVisible || from !== 'alarm' || !idList.length) {
      return;
    }
    // 列表已带 lite-monitor / lite-log 时直接展示三选一，不再等预览接口。
    // 环境上预览若走源侧查询会转很久，失败还会把按钮收成只剩「确定」。
    if (monitorFromRows || logFromRows) {
      setPreviewLoading(false);
      return;
    }
    let cancelled = false;
    setSourcePreview(null);
    setPreviewLoading(true);
    previewSourceClose(idList.map(String))
      .then((data) => {
        if (!cancelled) {
          setSourcePreview(data || {});
        }
      })
      .catch(() => {
        if (!cancelled) {
          setSourcePreview({});
        }
      })
      .finally(() => {
        if (!cancelled) {
          setPreviewLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [closeVisible, from, idList.join(','), monitorFromRows, logFromRows]);

  const resetCloseModal = () => {
    setCloseReason('');
    setCloseVisible(false);
    setSourcePreview(null);
    setPreviewLoading(false);
  };

  const sourceClosePrompt = (() => {
    if (monitorInvolved && logInvolved) {
      return t('alarms.sourceClosePromptBoth');
    }
    if (monitorInvolved) {
      return t('alarms.sourceClosePromptMonitor');
    }
    if (logInvolved) {
      return t('alarms.sourceClosePromptLog');
    }
    return '';
  })();

  const maybeRunCloseActions = async () => {
    if (from !== 'alarm' || idList.length !== 1) return;
    const alert = rowData[0];
    const alertId = alert?.[idKeyMap[from]];
    if (!alertId) return;
    try {
      const res = await getActionRuleList({
        action_type: 'job',
        is_active: true,
        page: 1,
        page_size: 100,
      });
      const rules = Array.isArray(res?.items)
        ? res.items
        : Array.isArray(res)
          ? res
          : [];
      const eligible = rules.filter((rule: ActionRuleListItem) =>
        shouldPromptActionOnClose(rule, { team: alert.team })
      );
      if (!eligible.length) return;
      const names = eligible.map((rule: ActionRuleListItem) => rule.name).join('、');
      const shouldRun = await new Promise<boolean>((resolve) => {
        Modal.confirm({
          title: t('settings.actionClosePromptTitle'),
          content: t(
            'settings.actionClosePromptContent',
            '规则「{names}」勾选了关闭触发且未开启自动执行。关闭前是否执行告警处理？',
            { names }
          ),
          okText: t('settings.actionManualTrigger'),
          cancelText: t('settings.actionSkipAndClose'),
          centered: true,
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      });
      if (!shouldRun) return;
      for (const rule of eligible) {
        await runManualActionTrigger({
          alertId: String(alertId),
          rule,
          trigger: manualTriggerAction,
          t,
        });
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleCloseConfirm = async (closeSource = true) => {
    if (closeLoading || previewLoading) return;
    setCloseLoading(true);
    const fallback = `${t('alarms.close')}${t('alarms.alert')}${t('alarmCommon.partialFailure')}`;
    const reason = closeReason.trim();
    try {
      await maybeRunCloseActions();
      const data = await alertActionOperate('close', {
        alert_id: idList,
        assignee: [],
        ...(reason ? { reason } : {}),
        ...(closeSource ? {} : { close_source: false }),
      });
      if (Object.values(data).some((res: any) => !res.result)) {
        showOperatorFailureMessages(data, fallback);
        return;
      }
      message.success(t('alarms.close') + t('alarmCommon.success'));
      resetCloseModal();
      onAction();
    } catch (err) {
      console.error(err);
      showOperatorFailureMessages(null, fallback, err);
    } finally {
      setCloseLoading(false);
    }
  };

  const handleOperate = (type: ActionType) => {
    if (!['acknowledge', 'close', 'reopen'].includes(type)) {
      setActionType(type);
      setAssignVisible(true);
      return;
    }
    if (type === 'close' && from === 'alarm') {
      setCloseReason('');
      setSourcePreview(null);
      setPreviewLoading(!(monitorFromRows || logFromRows));
      setCloseVisible(true);
      return;
    }
    const fromLabel = `${from === 'alarm' ? t('alarms.alert') : t('alarms.incident')}`;
    Modal.confirm({
      title: `${t(`alarms.${type}`)}${fromLabel}`,
      content: `${t('common.confirm')}${t(`alarms.${type}`)}${fromLabel}？`,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      centered: true,
      onOk: async () => {
        const fallback = `${t(`alarms.${type}`)}${t(`alarms.alert`)}${t('alarmCommon.partialFailure')}`;
        try {
          const data = await apiNameMap[from](type, {
            [idKeyMap[from]]: idList,
            assignee: [],
          });
          if (Object.values(data).some((res: any) => !res.result)) {
            showOperatorFailureMessages(data, fallback);
          } else {
            message.success(t(`alarms.${type}`) + t('alarmCommon.success'));
            onAction();
          }
        } catch (err) {
          console.error(err);
          showOperatorFailureMessages(null, fallback, err);
        }
      },
    });
  };

  const renderActionButton = (type: ActionType) => {
    const disabled = isActionDisabled(type);
    
    return (
      <PermissionWrapper requiredPermissions={['Edit']} key={type}>
        <Button
          size={btnSize}
          type="link"
          className={maxVisible == null ? 'mr10' : '!h-6 !px-0'}
          disabled={disabled}
          onClick={() => handleOperate(type)}
        >
          {t(`alarms.${type}`)}
        </Button>
      </PermissionWrapper>
    );
  };

  const handleFetchJobRules = async () => {
    if (rulesLoading) return;
    setRulesLoading(true);
    try {
      const res = await getActionRuleList({ action_type: 'job', is_active: true, page: 1, page_size: 100 });
      // request.ts 的 handleResponse 已 unwrap 到 data，本应用分页返回 { items, count }
      setJobRules(Array.isArray(res?.items) ? res.items : Array.isArray(res) ? res : []);
    } catch (err) {
      console.error(err);
      setJobRules([]);
    } finally {
      setRulesLoading(false);
    }
  };

  const handleManualTrigger = async (rule: ActionRuleListItem) => {
    if (!rowData.length) return;
    const alertId = rowData[0][idKeyMap[from]];
    try {
      const result = await runManualActionTrigger({
        alertId,
        rule,
        trigger: manualTriggerAction,
        t,
      });
      if (result === 'triggered') {
        message.success(t('common.operationSuccess') || '已触发');
        onAction();
      }
    } catch (err) {
      console.error(err);
    }
  };

  const jobRuleMenuItems = rulesLoading
    ? [{ key: '__loading__', label: <span>{t('common.loading') || '加载中...'}</span>, disabled: true }]
    : jobRules.length === 0
      ? [{ key: '__empty__', label: <span>{t('settings.noAvailableRules', '暂无可用规则')}</span>, disabled: true }]
      : jobRules.map((rule) => {
        // 三态展示主机来源：fixed 醒目蓝、from_alert 浅灰、mode 缺省（老规则）按 from_alert 语义显示
        const rawMode = rule.action_config?.target_binding?.mode;
        let hostTagText: string;
        let hostTagColor: string;
        if (rawMode === 'fixed') {
          hostTagText = t('settings.actionTargetHostModeFixed');
          hostTagColor = 'blue';
        } else if (rawMode === 'from_alert') {
          hostTagText = t('settings.actionTargetHostModeFromAlert');
          hostTagColor = 'default';
        } else {
          hostTagText = t('settings.actionTargetHostModeLegacy');
          hostTagColor = 'default';
        }
        return {
          key: String(rule.id),
          label: (
            <span
              className="inline-flex items-center gap-2"
              onClick={() => handleManualTrigger(rule)}
            >
              <span>{rule.name}</span>
              <Tag color={hostTagColor}>{hostTagText}</Tag>
            </span>
          ),
        };
      });

  const canShowManualTrigger =
    from === 'alarm' &&
    rowData.length > 0 &&
    rowData.every((item) => canManuallyTriggerAlertAction(item.status));

  const manualTriggerDropdown = canShowManualTrigger ? (
    <PermissionWrapper requiredPermissions={['Edit']}>
      <Dropdown
        overlay={<Menu items={jobRuleMenuItems} />}
        trigger={['click']}
        onOpenChange={(open) => { if (open) handleFetchJobRules(); }}
      >
        <Button size={btnSize} type="link" className="mr10">
          {t('settings.actionManualTrigger')}
          <DownOutlined />
        </Button>
      </Dropdown>
    </PermissionWrapper>
  ) : null;

  const actionButtons = (
    <>
      {availableTypes.map(renderActionButton)}
      {manualTriggerDropdown}
    </>
  );

  const menuItems = availableTypes.map((type, idx) => {
    const disabled = isActionDisabled(type);

    return {
      key: idx.toString(),
      label: (
        <PermissionWrapper requiredPermissions={['Edit']}>
          <Button
            type="text"
            size="small"
            disabled={disabled}
            onClick={() => handleOperate(type)}
            className="w-full text-left"
          >
            {t(`alarms.${type}`)}
          </Button>
        </PermissionWrapper>
      ),
    };
  });

  const dropdown = menuItems.length ? (
    <PermissionWrapper requiredPermissions={['Edit']}>
      <Dropdown overlay={<Menu items={menuItems} />} trigger={['click']}>
        <Button
          size={btnSize}
          type="primary"
        >
          {t('common.actions')}
          <DownOutlined />
        </Button>
      </Dropdown>
    </PermissionWrapper>
  ) : null;

  const inlineEntries = [
    ...leading,
    ...availableTypes.map(renderActionButton),
    manualTriggerDropdown,
  ].filter((node) => node != null && node !== false);
  const inline = maxVisible != null && inlineEntries.length > maxVisible ? (
    <div className="flex flex-nowrap items-center gap-2">
      {inlineEntries.slice(0, maxVisible)}
      <Dropdown
        trigger={['hover']}
        dropdownRender={() => (
          <div className="flex min-w-[120px] flex-col overflow-hidden rounded-[8px] border border-solid border-[var(--color-border-1)] bg-[var(--color-bg-1)] py-1 shadow-md">
            {inlineEntries.slice(maxVisible).map((node, index) => (
              <div
                key={index}
                className="w-full hover:bg-[var(--color-fill-2)] [&>span]:block [&>span]:w-full [&>div]:w-full [&_.ant-btn]:!h-auto [&_.ant-btn]:!w-full [&_.ant-btn]:!justify-start [&_.ant-btn]:!rounded-none [&_.ant-btn]:!border-0 [&_.ant-btn]:!bg-transparent [&_.ant-btn]:!px-3 [&_.ant-btn]:!py-1.5 [&_.ant-btn]:!text-left [&_.ant-btn]:!font-normal [&_.ant-btn]:!text-[var(--color-text-1)] [&_.ant-btn]:!shadow-none [&_.ant-btn:hover]:!bg-transparent [&_.ant-btn:hover]:!text-[var(--color-text-1)] [&_.ant-btn[disabled]]:!text-[var(--color-text-4)]"
              >
                {node}
              </div>
            ))}
          </div>
        )}
      >
        <Button
          type="text"
          size="small"
          className="!h-6 !w-6 !min-w-0 !border-0 !bg-transparent !p-0 !shadow-none text-[var(--color-text-3)] hover:!bg-[var(--color-fill-2)] hover:!text-[var(--color-text-1)]"
          aria-label={t('common.more')}
          icon={<MoreOutlined />}
        />
      </Dropdown>
    </div>
  ) : (
    <div className="flex flex-nowrap items-center gap-2">{maxVisible == null ? actionButtons : inlineEntries}</div>
  );

  const dropdownWithManual = (
    <div className="gap-2 flex items-center">
      {dropdown}
      {manualTriggerDropdown}
    </div>
  );

  return (
    <>
      {displayMode === 'dropdown' ? dropdownWithManual : inline}
      <AlarmAssignModal
        alertIds={idList}
        visible={assignVisible}
        actionType={actionType}
        onCancel={() => setAssignVisible(false)}
        onSuccess={() => {
          setAssignVisible(false);
          onAction();
        }}
      />
      <OperateModal
        zIndex={9999}
        title={`${t('alarms.close')}${t('alarms.alert')}`}
        open={closeVisible}
        confirmLoading={closeLoading || previewLoading}
        okButtonProps={{ disabled: previewLoading }}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        onOk={() => handleCloseConfirm(true)}
        onCancel={() => {
          if (closeLoading) return;
          resetCloseModal();
        }}
        footer={
          sourceInvolved
            ? (
              <div className="flex justify-end gap-2">
                <Button
                  disabled={closeLoading || previewLoading}
                  onClick={() => {
                    if (closeLoading || previewLoading) return;
                    resetCloseModal();
                  }}
                >
                  {t('common.cancel')}
                </Button>
                <Button
                  disabled={closeLoading || previewLoading}
                  loading={closeLoading}
                  onClick={() => handleCloseConfirm(false)}
                >
                  {t('alarms.sourceCloseAlertOnly')}
                </Button>
                <Button
                  type="primary"
                  disabled={closeLoading || previewLoading}
                  loading={closeLoading}
                  onClick={() => handleCloseConfirm(true)}
                >
                  {t('alarms.sourceCloseTogether')}
                </Button>
              </div>
            )
            : undefined
        }
      >
        <div className="mb-4 mt-2">
          {sourceInvolved ? (
            <div
              role="alert"
              className="mb-3 flex items-start gap-1 text-[var(--color-warning)]"
            >
              <span>{sourceClosePrompt}</span>
              <Tooltip title={t('alarms.sourceCloseTooltip')}>
                <QuestionCircleOutlined
                  className="mt-0.5 cursor-help text-[var(--color-text-3)]"
                  aria-label={t('alarms.sourceCloseTooltip')}
                />
              </Tooltip>
            </div>
          ) : null}
          <label className="mb-2 block">{t('alarms.closeReasonLabel')}</label>
          <Input.TextArea
            rows={4}
            maxLength={500}
            showCount
            value={closeReason}
            aria-label={t('alarms.closeReasonLabel')}
            placeholder={t('alarms.closeReasonPlaceholder')}
            onChange={(event) => setCloseReason(event.target.value)}
          />
        </div>
      </OperateModal>
    </>
  );
};

export default AlarmAction;
