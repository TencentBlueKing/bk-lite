'use client';
import { createPagination } from '@/utils/pagination';
import PermissionButton from '@/components/permission/PermissionButton';
import React, { useEffect, useState, useRef } from 'react';
import { usePathname } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';
import { message } from 'antd';
import CustomTable from '@/components/custom-table';
import { useDetailColumns } from '@/app/node-manager/hooks';
import useNodeManagerApi from '@/app/node-manager/api';
import useApiClient from '@/utils/request';
import type { Pagination, TableDataItem } from '@/app/node-manager/types';
import { resolvePackageListPagination } from '@/app/node-manager/components/sidecar/packageListPagination';
import CollectorModal from '@/app/node-manager/components/sidecar/collectorModal';
import { ModalRef } from '@/app/node-manager/types';

const Collectordetail = () => {
  const { t } = useTranslation();
  const pathname = usePathname();
  const { getPackageList, deletePackage } = useNodeManagerApi();
  const { isLoading } = useApiClient();
  const modalRef = useRef<ModalRef>(null);
  const [pagination, setPagination] = useState<Pagination>(createPagination(20));
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [tableLoading, setTableLoading] = useState<boolean>(false);

  const getUrlParams = () => {
    const searchParams = new URLSearchParams(window.location.search);
    return {
      id: searchParams.get('id') || '',
      name: searchParams.get('name') || '',
      introduction: searchParams.get('introduction') || '',
      system: searchParams.get('system') || 'linux',
      architecture: searchParams.get('architecture') || '',
      icon: searchParams.get('icon') || 'caijiqizongshu'
    };
  };

  const isCollectorDetail = pathname.includes('/collector');

  const columns = useDetailColumns({
    handleDelete: (id) => handleDelete(id)
  });

  useEffect(() => {
    if (!isLoading) {
      getTableData();
    }
  }, [isLoading]);

  useEffect(() => {
    if (!isLoading) getTableData();
  }, [pagination.current, pagination.pageSize]);

  const getTableData = async () => {
    const urlParams = getUrlParams();
    try {
      setTableLoading(true);
      const param = {
        object: urlParams.name,
        os: urlParams.system,
        cpu_architecture: urlParams.architecture,
        page: pagination.current,
        page_size: pagination.pageSize
      };
      const getPackage = getPackageList(param);
      const res = await Promise.all([getPackage]);
      const packageInfo = res[0];
      setTableData(packageInfo?.items || []);
      setPagination((prev: Pagination) =>
        resolvePackageListPagination(prev, {
          count: packageInfo?.count || 0,
          itemCount: (packageInfo?.items || []).length
        })
      );
    } finally {
      setTableLoading(false);
    }
  };

  const handleDelete = (id: number) => {
    setTableLoading(true);
    deletePackage(id)
      .then(() => {
        getTableData();
        message.success(t('common.delSuccess'));
      })
      .catch(() => {
        setTableLoading(false);
      });
  };

  const handleTableChange = (pagination: any) => {
    setPagination(pagination);
  };

  const openModal = () => {
    const urlParams = getUrlParams();
    const formData = {
      id: urlParams.id,
      name: urlParams.name,
      description: urlParams.introduction,
      originalTags: [urlParams.system],
      os: urlParams.system,
      cpu_architecture: urlParams.architecture,
      icon: urlParams.icon,
      executable_path: '',
      execute_parameters: ''
    };
    modalRef.current?.showModal({
      title: t('node-manager.packetManage.uploadPackage'),
      type: 'upload',
      form: formData,
      key: isCollectorDetail ? 'collector' : 'controller'
    });
  };

  const handleSubmit = () => {
    getTableData();
  };

  return (
    <div className="w-full h-[calc(100vh-230px)]">
      {!isCollectorDetail && (
        <div className="flex justify-end mb-[10px]">
          <PermissionButton permission="AddPacket" type="primary" onClick={openModal}>
            {t('node-manager.packetManage.uploadPackage')}
          </PermissionButton>
        </div>
      )}

      <CustomTable
        scroll={{ y: 'calc(100vh - 357px)', x: 'max-content' }}
        columns={columns}
        dataSource={tableData}
        pagination={pagination}
        loading={tableLoading}
        rowKey="id"
        onChange={handleTableChange}
      />

      <CollectorModal ref={modalRef} onSuccess={handleSubmit} />
    </div>
  );
};

export default Collectordetail;
