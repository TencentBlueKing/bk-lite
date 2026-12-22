'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { Input, Modal, Table, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from '@/utils/i18n';
import useApiClient, { HandledRequestError } from '@/utils/request';
import { useCmdbInstanceQueries } from './cmdbQueries';
import { resolveCmdbInstUuid } from './cmdbInstUuid';
import { parseMonitorBindConflict } from './monitorBindConflict';

type Props = {
  open: boolean;
  onCancel: () => void;
  onSuccess: () => void;
} & (
  | { source: 'cmdb'; instUuid: string; alreadyLinked: boolean }
  | { source: 'monitor'; modelId: string; monitorId: string }
);

interface Candidate {
  id: string;
  name?: string;
  ip?: string | null;
  object_name?: string | null;
}

interface Asset {
  inst_uuid?: string;
  inst_name?: string;
  ip_addr?: string;
}

const SEARCH_DEBOUNCE_MS = 300;
const display = (value: string) => value || '--';

export default function MonitorCmdbBindModal(props: Props) {
  const { open, onCancel, onSuccess, source } = props;
  const searchId = source === 'cmdb' ? props.instUuid : props.modelId;
  const { t } = useTranslation();
  const { get, post } = useApiClient();
  const { searchInstances } = useCmdbInstanceQueries(get, post);
  const [search, setSearch] = useState('');
  const [items, setItems] = useState<Candidate[]>([]);
  const [loading, setLoading] = useState(false);
  const [binding, setBinding] = useState(false);
  const [selectedId, setSelectedId] = useState<string>();

  useEffect(() => {
    if (!open) {
      setSearch('');
      setItems([]);
      setSelectedId(undefined);
      setBinding(false);
    }
  }, [open]);

  useEffect(() => {
    if (!open || !searchId) return;
    let cancelled = false;
    const loadCandidates = async (): Promise<Candidate[]> => {
      const q = search.trim();
      if (source === 'cmdb') {
        const data = await get<Candidate[]>(`/cmdb/api/instance/${searchId}/monitor_bind_candidates/`, {
          params: { q },
        });
        return Array.isArray(data) ? data : [];
      }
      const data = await searchInstances({
        model_id: searchId,
        query_list: q ? [{ field: 'inst_name', type: 'str*', value: q }] : [],
        page: 1,
        page_size: 20,
        order: '',
        role: '',
        case_sensitive: false,
      });
      const assets: Asset[] = Array.isArray(data?.insts) ? data.insts : [];
      return assets.flatMap((asset) => {
        const id = resolveCmdbInstUuid(asset.inst_uuid);
        return id ? [{ id, name: asset.inst_name, ip: asset.ip_addr }] : [];
      });
    };
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const candidates = await loadCandidates();
        if (!cancelled) setItems(candidates);
      } catch {
        if (!cancelled) setItems([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, search ? SEARCH_DEBOUNCE_MS : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open, source, searchId, search, get, searchInstances]);

  const columns = useMemo<ColumnsType<Candidate>>(() => {
    const fromAsset = source === 'cmdb';
    const fields: ColumnsType<Candidate> = [
      {
        title: t(fromAsset ? 'Model.systemLinkageBindName' : 'ModuleLink.instName'),
        dataIndex: 'name',
        ellipsis: true,
        render: display,
      },
      {
        title: t(fromAsset ? 'Model.systemLinkageBindIp' : 'ModuleLink.ip'),
        dataIndex: 'ip',
        width: 140,
        render: display,
      },
    ];
    if (!fromAsset) {
      return [...fields, { title: t('ModuleLink.cmdbId'), dataIndex: 'id', ellipsis: true }];
    }
    return [
      ...fields,
      {
        title: t('Model.systemLinkageBindObject'),
        dataIndex: 'object_name',
        width: 140,
        render: display,
      },
      {
        title: t('Model.systemLinkageBindId'),
        dataIndex: 'id',
        width: 160,
        ellipsis: true,
        render: (value: string) => (
          <span className="text-xs text-[var(--color-text-3)]">{value || '--'}</span>
        ),
      },
    ];
  }, [source, t]);

  const confirmRebind = (id: string) => {
    Modal.confirm({
      centered: true,
      title: t('Model.systemLinkageRebindConfirm'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      onOk: () => submitBind(id, true),
    });
  };

  const submitBind = async (id: string, confirm = false) => {
    const instUuid = source === 'cmdb' ? props.instUuid : id;
    const monitorId = source === 'cmdb' ? id : props.monitorId;
    setBinding(true);
    try {
      await post(
        `/cmdb/api/instance/${instUuid}/bind_monitor/`,
        { monitor_id: monitorId, ...(confirm ? { confirm: true } : {}) },
        { suppressErrorNotification: true },
      );
      message.success(t('Model.systemLinkageBindSuccess'));
      onSuccess();
    } catch (error) {
      const conflict = parseMonitorBindConflict(error);
      if (error instanceof HandledRequestError && error.status === 409) {
        if (conflict.status === 'occupied') {
          message.error(
            t('Model.systemLinkageOccupied', '', {
              name: conflict.occupiedLabel || '--',
            })
          );
          return;
        }
        if (conflict.status === 'confirm_required') {
          confirmRebind(id);
          return;
        }
      }
      message.error(
        error instanceof HandledRequestError && error.message
          ? error.message
          : t('Model.systemLinkageBindFailed')
      );
    } finally {
      setBinding(false);
    }
  };

  const handleOk = () => {
    if (!selectedId) return;
    if (source === 'cmdb' && props.alreadyLinked) {
      confirmRebind(selectedId);
      return;
    }
    void submitBind(selectedId);
  };

  return (
    <Modal
      title={t(source === 'cmdb' ? 'Model.systemLinkageBindTitle' : 'ModuleLink.bind')}
      open={open}
      onCancel={onCancel}
      onOk={handleOk}
      confirmLoading={binding}
      okText={t('common.confirm')}
      cancelText={t('common.cancel')}
      okButtonProps={{ disabled: !selectedId }}
      width={720}
      destroyOnClose
      centered
    >
      <Input
        allowClear
        value={search}
        placeholder={t('Model.systemLinkageBindSearch')}
        className="mb-3"
        onChange={(event) => setSearch(event.target.value)}
      />
      <Table<Candidate>
        size="small"
        rowKey={(row) => String(row.id)}
        loading={loading}
        dataSource={items}
        columns={columns}
        pagination={false}
        scroll={{ y: 360 }}
        locale={{ emptyText: t(source === 'cmdb' ? 'Model.systemLinkageBindEmpty' : 'ModuleLink.empty') }}
        rowSelection={{
          type: 'radio',
          selectedRowKeys: selectedId ? [selectedId] : [],
          onChange: (keys) => setSelectedId(keys[0] ? String(keys[0]) : undefined),
        }}
        onRow={(record) => ({
          onClick: () => setSelectedId(String(record.id)),
        })}
      />
    </Modal>
  );
}
