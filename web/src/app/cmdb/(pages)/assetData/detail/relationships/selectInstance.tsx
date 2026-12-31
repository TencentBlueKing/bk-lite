'use client';

import { createPagination } from '@/utils/pagination';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, {
  useState,
  forwardRef,
  useImperativeHandle,
  useEffect,
} from 'react';
import {
  Select,
  Button,
  message,
  TablePaginationConfig,
  Spin,
  Modal,
} from 'antd';
import OperateModal from '@/components/operate-modal';
import { useTranslation } from '@/utils/i18n';
import {
  AttrFieldType,
  ColumnItem,
  AssoFieldType,
  ListItem,
  RelationListInstItem,
  CrentialsAssoInstItem,
  RelationInstanceRef,
} from '@/app/cmdb/types/assetManage';
import { getAssetColumns } from '@/app/cmdb/utils/common';
import { useInstanceApi, useModelApi } from '@/app/cmdb/api';
import SearchFilter from '../../list/searchFilter';
import CustomTable from '@/components/custom-table';
import { SelectInstanceProps } from '@/app/cmdb/types/assetData';
import PermissionWrapper from '@/components/permission';
import { RACK_ROOM_ASSET_PERMISSION_PATH } from './rackRoomEdit';
import useAssetDataStore from '@/app/cmdb/store/useAssetDataStore';
import { sortAssociationPickerOptions } from '../../associationPicker';
import {
  excludeCurrentInstanceFromPicker,
  resolveAssociationEndpoints,
  resolveAssociationRecordEndpoints,
} from './associationEndpoints';

const { confirm } = Modal;

const SelectInstance = forwardRef<RelationInstanceRef, SelectInstanceProps>(
  ({ userList, models, assoTypes, needFetchAssoInstIds, onSuccess }, ref) => {
    const { t } = useTranslation();
    const instanceApi = useInstanceApi();
    const modelApi = useModelApi();
    const [groupVisible, setGroupVisible] = useState<boolean>(false);
    const [loading, setLoading] = useState<boolean>(false);
    const [title, setTitle] = useState<string>('');
    const [assoModelId, setAssoModelId] = useState<number>(0);
    const [instUuid, setInstUuid] = useState<string>('');
    const [modelId, setModelId] = useState<string>('');
    const [tableLoading, setTableLoading] = useState<boolean>(false);
    const [columns, setColumns] = useState<ColumnItem[]>([]);
    const [tableData, setTableData] = useState<any[]>([]);
    const [queryList, setQueryList] = useState<unknown>(null);
    const [relationList, setRelationList] = useState<ListItem[]>([]);
    const [assoInstIds, setAssoInstIds] = useState<RelationListInstItem[]>([]);
    const [proxyOptions, setProxyOptions] = useState<
      { proxy_id: string; proxy_name: string }[]
    >([]);
    const [intancePropertyList, setIntancePropertyList] = useState<
      AttrFieldType[]
    >([]);
    const [pagination, setPagination] = useState<TablePaginationConfig>(createPagination(20));
    const [searchResetKey, setSearchResetKey] = useState(0);

    useEffect(() => {
      if (modelId && assoModelId && pagination?.current) {
        fetchData();
      }
    }, [pagination?.current, pagination?.pageSize, queryList]);

    useEffect(() => {
      // 当点击关联+模型为host时，获取云区域选项test8.9
      if (modelId === 'host') {
        // 使用store中的云区域列表数据替代直接获取
        setProxyOptions(useAssetDataStore.getState().cloud_list || []);
      }
    }, [modelId]);

    useEffect(() => {
      if (relationList.length && assoModelId && intancePropertyList.length) {
        const columns = [
          ...getAssetColumns({
            attrList: intancePropertyList,
            userList,
            t,
          }),
          tableColumn('action', t('common.actions'), {
            fixed: 'right',
            width: 120,
            render: (_: unknown, record: any) => {
              const isRelated = !!assoInstIds.find(
                (item) => item.id === record.inst_uuid
              );
              return (
                <PermissionWrapper
                  requiredPermissions={[
                    isRelated ? 'Delete Associate' : 'Add Associate',
                  ]}
                  permissionPath={RACK_ROOM_ASSET_PERMISSION_PATH}
                  instPermissions={record.permission}
                >
                  <Button
                    type="link"
                    onClick={() => handleRelate(record, isRelated)}
                  >
                    {t(
                      isRelated ? 'Model.disassociation' : 'Model.association'
                    )}
                  </Button>
                </PermissionWrapper>
              );
            },
          }),
        ];
        columns[0].fixed = true;
        setColumns(columns);
      }
    }, [relationList, assoModelId, intancePropertyList, assoInstIds]);

    useImperativeHandle(ref, () => ({
      showModal: async ({ title, model_id, list, instUuid }) => {
        // 开启弹窗的交互
        setGroupVisible(true);
        setSearchResetKey((key) => key + 1);
        setTitle(title);
        setModelId(model_id);
        setInstUuid(instUuid);
        setAssoInstIds(list);
        setLoading(true);
        try {
          const getAssoModelList = modelApi.getModelAssociations(model_id);
          Promise.all([
            getAssoModelList,
            needFetchAssoInstIds &&
            instanceApi.getAssociationInstanceList(
              model_id,
              instUuid.toString()
            ),
          ])
            .then((res) => {
              const relationData: ListItem[] = res[0].map((item: AssoFieldType) => ({
                ...item,
                name: `${showModelName(item.src_model_id)}-${showConnectType(
                  item.asst_id,
                  'asst_name'
                )}-${showModelName(item.dst_model_id)}`,
                id:
                  item.src_model_id === model_id
                    ? item.dst_model_id
                    : item.src_model_id,
              }));
              const sortedRelations = sortAssociationPickerOptions(relationData);
              const rawAssoId = sortedRelations[0]?._id;
              const currentAssoModelId =
                typeof rawAssoId === 'number'
                  ? rawAssoId
                  : typeof rawAssoId === 'string'
                    ? Number(rawAssoId) || 0
                    : 0;
              const _modelId = sortedRelations[0]?.id || '';
              setRelationList(sortedRelations);
              setAssoModelId(currentAssoModelId);
              if (_modelId) {
                initPage(String(_modelId));
              } else {
                setIntancePropertyList([]);
                setTableData([]);
                setColumns([]);
                setPagination((prev) => ({
                  ...prev,
                  total: 0,
                  current: 1,
                }));
                setLoading(false);
              }
              if (needFetchAssoInstIds) {
                const assoIds = res[1].reduce(
                  (pre: RelationListInstItem[], cur: CrentialsAssoInstItem) => {
                    const allInstIds = cur.inst_list.map((item) => {
                      const endpoints = resolveAssociationRecordEndpoints(
                        item,
                        {
                          src_model_id: cur.src_model_id != null ? String(cur.src_model_id) : undefined,
                          dst_model_id: cur.dst_model_id != null ? String(cur.dst_model_id) : undefined,
                        },
                        model_id,
                        String(instUuid),
                      );
                      return {
                        id: String(item.inst_uuid || ''),
                        src_inst_uuid: endpoints.srcInstUuid,
                        dst_inst_uuid: endpoints.dstInstUuid,
                        model_asst_id: String(cur.model_asst_id || ''),
                      };
                    });
                    pre = [...pre, ...allInstIds];
                    return pre;
                  },
                  []
                );
                setAssoInstIds(assoIds);
              }
            })
            .catch(() => {
              setLoading(false);
            });
        } catch {
          setLoading(false);
        }
      },
    }));

    const initPage = async (modelId: string) => {
      setLoading(true);
      try {
        const params = getTableParams();
        params.model_id = modelId;
        params.page = 1;
        const attrList = modelApi.getModelAttrList(modelId);
        const getInstanseList = instanceApi.searchInstances(params);
        Promise.all([attrList, getInstanseList])
          .then((res) => {
            setIntancePropertyList(res[0]);
            setTableData(res[1].insts);
            setPagination((prev) => ({
              ...prev,
              total: res[1].count,
              current: 1,
            }));
            setLoading(false);
          })
          .catch(() => {
            setLoading(false);
          });
      } catch {
        setLoading(false);
      }
    };

    const getModelId = (id: number) => {
      const target = relationList.find((item) => item._id === id);
      return target?.id || '';
    };

    const showModelName = (id: string) => {
      return models.find((item) => item.model_id === id)?.model_name || '--';
    };
    const showConnectType = (id: string, key: string) => {
      return assoTypes.find((item) => item.asst_id === id)?.[key] || '--';
    };

    const handleRelate = async (row: { inst_uuid?: string } = {}, isRelated: boolean) => {
      const peerUuid = String(row.inst_uuid || '');
      if (isRelated) {
        cancelRelate(peerUuid);
        return;
      }
      if (peerUuid && peerUuid === instUuid) {
        message.error(t('common.operationFailed'));
        return;
      }
      setTableLoading(true);
      try {
        const target = relationList.find((item) => item._id === assoModelId);
        const { srcInstUuid, dstInstUuid } = resolveAssociationEndpoints({
          srcModelId: target?.src_model_id ? String(target.src_model_id) : undefined,
          dstModelId: target?.dst_model_id ? String(target.dst_model_id) : undefined,
          currentModelId: modelId,
          currentUuid: instUuid,
          peerUuid,
        });
        const params = {
          model_asst_id: String(target?.model_asst_id || ''),
          src_model_id: target?.src_model_id ? String(target.src_model_id) : undefined,
          dst_model_id: target?.dst_model_id ? String(target.dst_model_id) : undefined,
          asst_id: target?.asst_id ? String(target.asst_id) : undefined,
          src_inst_uuid: srcInstUuid,
          dst_inst_uuid: dstInstUuid,
        };
        await instanceApi.createInstanceAssociation(params);
        // 更新关联状态
        setAssoInstIds([
          ...assoInstIds,
          {
            id: peerUuid,
            src_inst_uuid: srcInstUuid,
            dst_inst_uuid: dstInstUuid,
            model_asst_id: String(target?.model_asst_id || ''),
          },
        ]);
        message.success(t('successfullyAssociated'));
        onSuccess && onSuccess();
      } finally {
        setTableLoading(false);
      }
    };

    const cancelRelate = async (id: unknown) => {
      confirm({
        title: t('disassociationTitle'),
        content: t('common.disassociationContent'),
        centered: true,
        onOk() {
          return new Promise(async (resolve) => {
            try {
              const assoc = assoInstIds.find((item) => item.id === id);

              if (!assoc?.src_inst_uuid || !assoc?.dst_inst_uuid || !assoc?.model_asst_id) {
                message.error(t('common.operationFailed'));
                resolve(true);
                return;
              }

              await instanceApi.deleteInstanceAssociation(
                assoc.src_inst_uuid,
                assoc.dst_inst_uuid,
                assoc.model_asst_id
              );
              // 更新关联状态
              setAssoInstIds(assoInstIds.filter((item) => item.id !== id));
              message.success(t('successfullyDisassociated'));
              onSuccess && onSuccess();
            } finally {
              resolve(true);
            }
          });
        },
      });
    };

    const fetchData = async () => {
      setTableLoading(true);
      const params = getTableParams();
      try {
        const data = await instanceApi.searchInstances(params);
        setTableData(data.insts);
        setPagination((prev) => ({
          ...prev,
          total: data.count,
        }));
      } catch (error) {
        console.log(error);
      } finally {
        setTableLoading(false);
      }
    };

    const getTableParams = () => {
      return {
        query_list: queryList ? [queryList] : [],
        page: pagination.current,
        page_size: pagination.pageSize,
        order: '',
        model_id: getModelId(assoModelId),
        role: '',
      };
    };

    const handleCancel = () => {
      setGroupVisible(false);
    };

    const handleSearch = (condition: unknown) => {
      setQueryList(condition);
      setPagination((prev) => ({
        ...prev,
        current: 1,
      }));
    };

    const handleTableChange = (pagination = {}) => {
      setPagination(pagination);
    };

    const handleModelChange = (model: number) => {
      setAssoModelId(model);
      const id: any = getModelId(model);
      initPage(id);
    };

    return (
      <OperateModal
        title={title}
        styles={{ body: { display: 'flex', flexDirection: 'column' } }}
        open={groupVisible}
        width={900}
        onCancel={handleCancel}
        footer={
          <div>
            <Button onClick={handleCancel}>{t('common.cancel')}</Button>
          </div>
        }
      >
        <div className="flex flex-col">
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <Select
              showSearch
              optionFilterProp="label"
              className="w-[300px]"
              value={relationList.length ? assoModelId : undefined}
              placeholder={t('Model.noAssociations')}
              disabled={!relationList.length}
              onChange={handleModelChange}
              options={relationList.map((item) => ({
                value: item._id,
                label: item.name,
              }))}
            />
            <SearchFilter
              key={`${searchResetKey}:${intancePropertyList.map((item) => item.attr_id).join(',')}`}
              syncSearchAttr={false}
              userList={userList}
              attrList={intancePropertyList}
              proxyOptions={proxyOptions}
              onSearch={handleSearch}
            />
          </div>
          <div className="flex-1 overflow-hidden">
            <Spin spinning={loading}>
              <CustomTable
                size="middle"
                dataSource={excludeCurrentInstanceFromPicker(
                  tableData,
                  instUuid,
                  relationList.find((item) => item._id === assoModelId)?.src_model_id as string | undefined,
                  relationList.find((item) => item._id === assoModelId)?.dst_model_id as string | undefined,
                )}
                columns={columns}
                pagination={pagination}
                loading={tableLoading}
                rowKey="inst_uuid"
                scroll={{ x: 840, y: 'calc(100vh - 421px)' }}
                onChange={handleTableChange}
              />
            </Spin>
          </div>
        </div>
      </OperateModal>
    );
  }
);
SelectInstance.displayName = 'fieldMoadal';
export default SelectInstance;
