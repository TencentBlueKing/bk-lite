/**
 * 单值节点配置面板
 * 专门处理数据驱动的 single-value 节点（数据源、参数、字段选择、阈值、compare）
 */
import React, {
  useEffect,
  useState,
  useRef,
  useCallback,
} from 'react';
import { useDataSourceManager } from '@/app/ops-analysis/hooks/useDataSource';
import { useSingleValueConfig } from '@/app/ops-analysis/hooks/useSingleValueConfig';
import { useDataSourceApi } from '@/app/ops-analysis/api/dataSource';
import { applyParamInputOverrides, discardLinkedFilterDrafts } from '@/app/ops-analysis/utils/componentFilterOptions';
import type { DatasourceItem, ParamItem } from '@/app/ops-analysis/types/dataSource';
import type { FilterBindings } from '@/app/ops-analysis/types/dashBoard';
import type {
  NodeConfPanelProps,
  NodeConfigFormValues,
  TopologyNodeData,
} from '@/app/ops-analysis/types/topology';
import { NODE_DEFAULTS } from '../constants/nodeDefaults';
import { initThresholdColors } from '@/app/ops-analysis/utils/thresholdUtils';
import { canEnableCompare } from '@/app/ops-analysis/utils/compareQuery';
import { SingleValueSettingsSection } from '@/app/ops-analysis/components/singleValueSettingsSection';
import { requiredParamsMessage } from '@/app/ops-analysis/utils/requiredParams';
import { useTranslation } from '@/utils/i18n';
import DataSourceParamsConfig from '@/app/ops-analysis/components/paramsConfig';
import DataSourceSelect from '@/app/ops-analysis/components/dataSourceSelect';
import { normalizeColorFields } from '../utils/formColorUtils';
import {
  buildDefaultFilterBindings,
  resolveWidgetRequest,
} from '@/app/ops-analysis/utils/widgetDataTransform';
import { computePreviewDefinitions } from '@/app/ops-analysis/components/widgetConfig/utils/widgetConfigFormState';
import {
  Form,
  Input,
  InputNumber,
  Spin,
  Button,
  Drawer,
  ColorPicker,
  message,
} from 'antd';

type SingleValueFormValues = NodeConfigFormValues & {
  params?: Record<string, unknown>;
  compareMode?: 'percent' | 'value';
};

const SingleValueNodePanel: React.FC<NodeConfPanelProps> = ({
  readonly = false,
  editingNodeData,
  visible = false,
  title,
  builtinNamespaceId,
  filterDefinitions = [],
  globalFilterValues,
  canRepairOptionSource = false,
  onClose,
  onConfirm,
  onCancel,
}) => {
  const [form] = Form.useForm();
  const [currentDataSource, setCurrentDataSource] = useState<number | null>(null);
  const [filteredDataSources, setFilteredDataSources] = useState<DatasourceItem[]>([]);
  const initializedRef = useRef<string | null>(null);
  const [filterBindings, setFilterBindings] = useState<FilterBindings>({});

  const { getSourceDataByApiId, getDataSourceBriefList } = useDataSourceApi();
  const { t } = useTranslation();

  const {
    dataSourcesLoading,
    selectedDataSource: catalog,
    setSelectedDataSource,
    ensureDataSource,
    setDefaultParamValues,
    restoreUserParamValues,
    processFormParamsForSubmit,
  } = useDataSourceManager();

  const [overrides, setOverrides] = useState<ParamItem[]>([]);
  const selectedDataSource = React.useMemo(() => catalog && overrides.length
    ? { ...catalog, params: applyParamInputOverrides(catalog.params, overrides) }
    : catalog, [catalog, overrides]);

  const singleValueConfig = useSingleValueConfig({
    form,
    selectedDataSource,
    builtinNamespaceId,
    dataSourceId: currentDataSource,
    getSourceDataByApiId,
    open: visible,
    chartType: 'single',
    filterDefinitions,
    filterBindings,
    unifiedFilterValues: globalFilterValues,
  });

  const initializeNewNode = useCallback(() => {
    const defaultValues: SingleValueFormValues = {
      dataSource: undefined,
      compare: false,
      compareMode: 'percent',
      params: {},
      selectedFields: [],
      name: '',
      nameFontSize: 12,
      nameColor: 'var(--color-text-3)',
      unit: '',
      conversionFactor: 1,
      decimalPlaces: 2,
      fontSize: NODE_DEFAULTS.SINGLE_VALUE_NODE.fontSize,
      textColor: NODE_DEFAULTS.SINGLE_VALUE_NODE.textColor,
    };

    setCurrentDataSource(null);
    setSelectedDataSource(undefined);
    setOverrides([]);
    setFilterBindings({});
    singleValueConfig.resetSingleValueConfig();

    form.resetFields();
    form.setFieldsValue(defaultValues);
  }, [form, setSelectedDataSource, singleValueConfig]);

  const initializeEditNode = useCallback(
    async (editingNodeData: TopologyNodeData) => {
      const { styleConfig = {}, valueConfig = {} } = editingNodeData;

      const normalizeColorForForm = (value?: string) =>
        value === 'transparent' ? undefined : value;

      const formValues: SingleValueFormValues = {
        name: editingNodeData.name,
        dataSource: valueConfig.dataSource,
        compare: valueConfig.compare,
        compareMode: valueConfig.compareMode || 'percent',
        selectedFields: valueConfig.selectedFields,
        scalarCalcMethod: valueConfig.scalarCalc?.method,
        scalarCalcTimeField: valueConfig.scalarCalc?.timeField,
        fontSize: styleConfig.fontSize,
        textColor: normalizeColorForForm(styleConfig.textColor),
        backgroundColor: normalizeColorForForm(styleConfig.backgroundColor),
        borderColor: normalizeColorForForm(styleConfig.borderColor),
        nameFontSize: styleConfig.nameFontSize,
        nameColor: styleConfig.nameColor,
        unit: editingNodeData.unit,
        unitId: valueConfig.unitId,
        valueMappings: valueConfig.valueMappings,
        conversionFactor: editingNodeData.conversionFactor,
        decimalPlaces: editingNodeData.decimalPlaces,
      };

      const dataSourceId =
        typeof valueConfig.dataSource === 'string'
          ? parseInt(valueConfig.dataSource, 10)
          : valueConfig.dataSource;
      setCurrentDataSource(
        typeof dataSourceId === 'number' && !Number.isNaN(dataSourceId)
          ? dataSourceId
          : null,
      );
      singleValueConfig.setSelectedFields(valueConfig.selectedFields || []);
      singleValueConfig.setThresholdColors(initThresholdColors(styleConfig.thresholdColors));

      if (valueConfig.dataSource) {
        const selectedSource = await ensureDataSource(valueConfig.dataSource);
        setSelectedDataSource(selectedSource);
        setOverrides(valueConfig.dataSourceParams ?? []);

        // 如果数据源不再支持 compare，强制关闭
        if (formValues.compare && !canEnableCompare({
          config: { chartType: 'single', dataSourceParams: selectedSource?.params },
          dataSource: selectedSource,
        })) {
          formValues.compare = false;
        }

        formValues.params = formValues.params || {};
        const params = formValues.params as Parameters<typeof setDefaultParamValues>[1];

        if (selectedSource?.params?.length) {
          setDefaultParamValues(selectedSource.params, params);

          if (valueConfig.dataSourceParams?.length) {
            restoreUserParamValues(
              valueConfig.dataSourceParams,
              params,
            );
          }

          const previewDefs = computePreviewDefinitions(
            filterDefinitions,
            selectedSource,
          );
          setFilterBindings(
            buildDefaultFilterBindings(
              valueConfig.dataSourceParams?.length
                ? valueConfig.dataSourceParams
                : selectedSource.params,
              previewDefs,
              valueConfig.filterBindings,
            ) || {},
          );
        } else {
          setFilterBindings({});
        }
      } else {
        setSelectedDataSource(undefined);
        setFilterBindings({});
      }

      form.setFieldsValue(formValues);
    },
    [
      form,
      ensureDataSource,
      setSelectedDataSource,
      setDefaultParamValues,
      restoreUserParamValues,
      singleValueConfig,
      filterDefinitions,
    ]
  );

  useEffect(() => {
    if (!visible) {
      initializedRef.current = null;
      return;
    }

    const fetchBriefList = async () => {
      try {
        const response = await getDataSourceBriefList({
          chart_type: 'single',
          page_size: -1,
        });
        setFilteredDataSources(Array.isArray(response) ? response : []);
      } catch (error) {
        console.error('Failed to fetch single-value datasource list:', error);
        setFilteredDataSources([]);
      }
    };

    void fetchBriefList();
  }, [getDataSourceBriefList, visible]);

  useEffect(() => {
    if (!visible) return;

    const initKey = editingNodeData?.id || '__new__';
    if (initializedRef.current === initKey) return;

    initializedRef.current = initKey;

    if (editingNodeData) {
      void initializeEditNode(editingNodeData);
    } else {
      initializeNewNode();
    }
  }, [visible, editingNodeData, initializeEditNode, initializeNewNode]);

  const handleDataSourceChange = useCallback(
    async (dataSourceId: number) => {
      setCurrentDataSource(dataSourceId);
      const selectedSource = await ensureDataSource(dataSourceId);
      setSelectedDataSource(selectedSource);
      setOverrides([]);
      singleValueConfig.setSingleValueTreeData([]);
      singleValueConfig.setSelectedFields([]);

      const currentValues = form.getFieldsValue();
      form.setFieldsValue({
        ...currentValues,
        dataSource: dataSourceId,
        compare: false,
        selectedFields: [],
        scalarCalcTimeField: undefined,
      });

      if (selectedSource?.params?.length) {
        const params = (currentValues.params || {}) as Parameters<
          typeof setDefaultParamValues
        >[1];
        setDefaultParamValues(selectedSource.params, params);
        form.setFieldsValue({
          ...currentValues,
          selectedFields: [],
          scalarCalcTimeField: undefined,
          params,
        });
        const previewDefs = computePreviewDefinitions(
          filterDefinitions,
          selectedSource,
        );
        setFilterBindings(
          buildDefaultFilterBindings(selectedSource.params, previewDefs) || {},
        );
      } else {
        setFilterBindings({});
      }
    },
    [
      ensureDataSource,
      setSelectedDataSource,
      form,
      setDefaultParamValues,
      singleValueConfig,
      filterDefinitions,
    ]
  );

  const handleConfirm = useCallback(async () => {
    try {
      const values = normalizeColorFields(
        (await form.validateFields()) as SingleValueFormValues,
        ['textColor', 'backgroundColor', 'borderColor', 'nameColor'],
      );

      if (values.params && selectedDataSource?.params) {
        const processed = processFormParamsForSubmit(
          values.params as Parameters<typeof processFormParamsForSubmit>[0],
          selectedDataSource.params,
        );
        values.dataSourceParams = discardLinkedFilterDrafts(
          processed, catalog?.params ?? [], filterDefinitions, filterBindings,
        );
        const { missing } = resolveWidgetRequest({
          config: { dataSourceParams: values.dataSourceParams, filterBindings },
          dataSource: selectedDataSource,
          filterDefinitions,
          unifiedFilterValues: globalFilterValues,
          t,
        });
        if (missing.length) {
          message.warning(requiredParamsMessage(missing, t, filterDefinitions, filterBindings));
          return;
        }
        delete values.params;
      }

      values.thresholdColors = singleValueConfig.thresholdColors;
      values.compare = !!values.compare;
      if (values.compare) {
        values.compareMode = values.compareMode || 'percent';
      }
      if (filterBindings && Object.keys(filterBindings).length > 0) {
        values.filterBindings = filterBindings;
      }

      onConfirm?.(values);
    } catch (error) {
      console.error('Form validation failed:', error);
    }
  }, [
    form,
    selectedDataSource,
    catalog,
    processFormParamsForSubmit,
    onConfirm,
    singleValueConfig.thresholdColors,
    filterBindings,
    filterDefinitions,
    globalFilterValues,
    t,
  ]);

  const handleCancel = () => {
    if (onCancel) {
      onCancel();
    } else if (onClose) {
      onClose();
    }
  };

  return (
    <Drawer
      title={title || t('topology.nodeTitles.single-value')}
      placement="right"
      width={680}
      open={visible}
      destroyOnHidden
      onClose={onClose}
      footer={
        <div className="flex justify-end space-x-2">
          {!readonly && (
            <Button type="primary" onClick={handleConfirm}>
              {t('topology.nodeConfig.confirm')}
            </Button>
          )}
          <Button onClick={handleCancel}>
            {readonly
              ? t('topology.nodeConfig.close')
              : t('topology.nodeConfig.cancel')}
          </Button>
        </div>
      }
    >
      <Form form={form} layout="vertical">
        {/* 基础设置 */}
        <div className="mb-6">
          <div className="font-bold text-(--color-text-1) mb-4">
            {t('topology.nodeConfig.basicSettings')}
          </div>
          <Form.Item label={t('dashboard.widgetName')} name="name">
            <Input placeholder={t('common.inputMsg')} disabled={readonly} />
          </Form.Item>
          <Form.Item
            label={t('dashboard.dataSource')}
            name="dataSource"
            rules={[{ required: true, message: t('common.selectMsg') }]}
          >
            <DataSourceSelect
              loading={dataSourcesLoading}
              dataSources={filteredDataSources}
              placeholder={t('common.selectMsg')}
              style={{ width: '100%' }}
              showSearch
              className={
                readonly ? undefined : '[&_.ant-select-selector]:cursor-pointer'
              }
              onChange={(value) => {
                void handleDataSourceChange(value);
              }}
              disabled={readonly}
            />
          </Form.Item>
        </div>

        {Boolean(selectedDataSource?.params?.length) && (
          <div className="mb-6">
            <Spin size="small" spinning={dataSourcesLoading}>
              <DataSourceParamsConfig
                key={editingNodeData?.id}
                selectedDataSource={selectedDataSource}
                readonly={readonly || dataSourcesLoading}
                onFilterBindingsChange={setFilterBindings}
                onFilterConfigChange={(param) => setOverrides((prev) => [
                  ...prev.filter((item) => item.name !== param.name), param,
                ])}
                fieldPrefix="params"
                globalFilters={filterDefinitions}
                filterBindings={filterBindings}
                globalFilterValues={globalFilterValues}
                canRepairOptionSource={canRepairOptionSource}
              />
            </Spin>
          </div>
        )}

        {/* 数据配置（字段树 + unit + compare + 换算 + 阈值） */}
        <SingleValueSettingsSection
          t={t}
          selectedDataSource={selectedDataSource}
          singleValueTreeData={singleValueConfig.singleValueTreeData}
          selectedFields={singleValueConfig.selectedFields}
          loadingSingleValueData={singleValueConfig.loadingSingleValueData}
          thresholdColors={singleValueConfig.thresholdColors}
          onFetchSingleValueDataFields={
            singleValueConfig.fetchSingleValueDataFields
          }
          onSingleValueFieldChange={
            singleValueConfig.handleSingleValueFieldChange
          }
          onThresholdChange={singleValueConfig.handleThresholdChange}
          onThresholdBlur={singleValueConfig.handleThresholdBlur}
          onAddThreshold={singleValueConfig.addThreshold}
          onRemoveThreshold={singleValueConfig.removeThreshold}
          readonly={readonly}
          compareAvailable={singleValueConfig.compareAvailable}
        />

        {/* 样式设置 */}
        <div className="mb-6">
          <div className="font-bold text-(--color-text-1) mb-4">
            {t('topology.styleSettings')}
          </div>
          <Form.Item label={t('topology.nodeConfig.fontSize')} name="fontSize">
            <InputNumber
              min={10}
              max={48}
              step={1}
              addonAfter="px"
              disabled={readonly}
              placeholder={t('common.inputMsg')}
              style={{ width: '120px' }}
            />
          </Form.Item>
          <Form.Item
            label={t('topology.nodeConfig.textColor')}
            name="textColor"
          >
            <ColorPicker
              disabled={readonly}
              size="small"
              showText
              allowClear
              format="hex"
            />
          </Form.Item>
          <Form.Item
            label={t('topology.nodeConfig.nameFontSize')}
            name="nameFontSize"
          >
            <InputNumber
              min={10}
              max={40}
              step={1}
              addonAfter="px"
              disabled={readonly}
              placeholder={t('common.inputMsg')}
              style={{ width: '120px' }}
            />
          </Form.Item>
          <Form.Item
            label={t('topology.nodeConfig.nameColor')}
            name="nameColor"
          >
            <ColorPicker
              disabled={readonly}
              size="small"
              showText
              allowClear
              format="hex"
            />
          </Form.Item>
          <Form.Item
            label={t('topology.nodeConfig.backgroundColor')}
            name="backgroundColor"
          >
            <ColorPicker
              disabled={readonly}
              size="small"
              showText
              allowClear
              format="hex"
            />
          </Form.Item>
          <Form.Item
            label={t('topology.nodeConfig.borderColor')}
            name="borderColor"
          >
            <ColorPicker
              disabled={readonly}
              size="small"
              showText
              allowClear
              format="hex"
            />
          </Form.Item>
        </div>
      </Form>
    </Drawer>
  );
};

export default SingleValueNodePanel;
