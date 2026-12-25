'use client';

import React, { useState } from 'react';
import { Button, Modal, Popconfirm, Select, Space, message } from 'antd';
import Permission from '@/components/permission';
import { useUserInfoContext } from '@/context/userInfo';
import { useTranslation } from '@/utils/i18n';
import { formatUserName, type UserDisplayItem } from '@/utils/userDisplay';
import { canClaimOrAssignAlert, canCloseAlert, canReassignAlert } from './handlers';

type Handlers = Array<string | number>;

export interface AlertActionProps {
  closeText: string;
  size?: 'small' | 'middle';
  onSuccess: () => void;
}

type MessageKey =
  | 'claim' | 'claimTitle' | 'claimContent' | 'closeTitle' | 'closeContent'
  | 'assign' | 'assignTitle' | 'assignPlaceholder'
  | 'reassign' | 'reassignTitle' | 'reassignPlaceholder'
  | 'successfullyClaimed' | 'successfullyClosed' | 'successfullyAssigned' | 'successfullyReassigned';

interface Props extends AlertActionProps {
  status: unknown;
  activeStatus: string;
  handlers: unknown;
  requiredPermissions?: string[];
  instPermissions?: string[];
  permissionPath?: string;
  inline?: boolean;
  stopRowClick?: boolean;
  disableCloseConfirm?: boolean;
  confirmText?: string;
  cancelText?: string;
  text: (key: MessageKey) => string;
  loadUsers: () => Promise<UserDisplayItem[]> | UserDisplayItem[];
  claim: () => Promise<unknown>;
  close: () => Promise<unknown>;
  assign: (ids: Handlers) => Promise<unknown>;
  reassign: (ids: Handlers) => Promise<unknown>;
}

export default function AlertHandlerActions({
  status, activeStatus, handlers, size, closeText, requiredPermissions = ['Operate'],
  instPermissions, permissionPath, inline, stopRowClick, disableCloseConfirm, text, loadUsers,
  claim, close, assign, reassign, onSuccess, confirmText, cancelText,
}: Props) {
  const { t } = useTranslation();
  const { userId, username } = useUserInfoContext();
  const [actionLoading, setActionLoading] = useState(false);
  const [assignOpen, setAssignOpen] = useState(false);
  const [handlerAction, setHandlerAction] = useState<'assign' | 'reassign'>('assign');
  const [orgUsers, setOrgUsers] = useState<UserDisplayItem[]>([]);
  const [selectedHandlers, setSelectedHandlers] = useState<Handlers>([]);
  const actor = { id: userId, username };
  const canClaimOrAssign = canClaimOrAssignAlert(status, handlers, activeStatus);
  const canReassign = canReassignAlert(status, handlers, actor, activeStatus);
  const canClose = canCloseAlert(handlers, actor);

  const submit = async (run: () => Promise<unknown>, success: MessageKey, dismiss = false) => {
    setActionLoading(true);
    try {
      await run();
      message.success(text(success));
      if (dismiss) setAssignOpen(false);
      onSuccess();
    } finally {
      setActionLoading(false);
    }
  };

  const openHandlerModal = async (action: 'assign' | 'reassign', event: React.MouseEvent) => {
    event.stopPropagation();
    const recipients = loadUsers();
    const users = Array.isArray(recipients) ? recipients : await recipients;
    setOrgUsers(Array.isArray(users) ? users : []);
    setSelectedHandlers([]);
    setHandlerAction(action);
    setAssignOpen(true);
  };

  const handleAssign = () => {
    if (!selectedHandlers.length) return;
    return handlerAction === 'reassign'
      ? submit(() => reassign(selectedHandlers), 'successfullyReassigned', true)
      : submit(() => assign(selectedHandlers), 'successfullyAssigned', true);
  };

  const confirmProps = {
    okText: confirmText ?? t('common.confirm'),
    cancelText: cancelText ?? t('common.cancel'),
    okButtonProps: { loading: actionLoading },
  };
  const buttonClass = inline ? 'mr-[10px] p-0' : 'p-0';
  const onClick = stopRowClick ? (event: React.MouseEvent) => event.stopPropagation() : undefined;
  const inactive = status !== activeStatus;
  const buttons = (
    <>
      {canClaimOrAssign ? (
        <>
          <Popconfirm
            title={text('claimTitle')}
            description={text('claimContent')}
            {...confirmProps}
            onConfirm={() => submit(claim, 'successfullyClaimed')}
          >
            <Button type="link" size={size} className={buttonClass} onClick={onClick}>
              {text('claim')}
            </Button>
          </Popconfirm>
          <Button type="link" size={size} className={buttonClass} onClick={(event) => void openHandlerModal('assign', event)}>
            {text('assign')}
          </Button>
        </>
      ) : null}
      {canReassign ? (
        <Button type="link" size={size} className={buttonClass} onClick={(event) => void openHandlerModal('reassign', event)}>
          {text('reassign')}
        </Button>
      ) : null}
      {canClose ? (
        <Popconfirm
          disabled={disableCloseConfirm}
          title={text('closeTitle')}
          description={text('closeContent')}
          {...confirmProps}
          onConfirm={() => submit(close, 'successfullyClosed')}
        >
          <Button type="link" size={size} className={inline ? undefined : 'p-0'} onClick={onClick} disabled={inactive}>
            {closeText}
          </Button>
        </Popconfirm>
      ) : null}
    </>
  );

  return (
    <>
      <Permission requiredPermissions={requiredPermissions} instPermissions={instPermissions} permissionPath={permissionPath}>
        {inline ? buttons : <Space size={4}>{buttons}</Space>}
      </Permission>
      <Modal
        title={text(handlerAction === 'reassign' ? 'reassignTitle' : 'assignTitle')}
        open={assignOpen}
        confirmLoading={actionLoading}
        okButtonProps={{ disabled: !selectedHandlers.length }}
        onOk={() => void handleAssign()}
        onCancel={() => setAssignOpen(false)}
      >
        <Select
          className="w-full"
          mode="multiple"
          showSearch
          optionFilterProp="label"
          placeholder={text(
            handlerAction === 'reassign'
              ? 'reassignPlaceholder'
              : 'assignPlaceholder'
          )}
          value={selectedHandlers}
          onChange={setSelectedHandlers}
          options={orgUsers.map((item) => ({
            value: item.id,
            label: formatUserName(item)
          }))}
        />
      </Modal>
    </>
  );
}
