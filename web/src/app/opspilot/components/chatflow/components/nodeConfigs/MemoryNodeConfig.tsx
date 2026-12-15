import React, {useCallback, useEffect} from 'react';
import {Button, Form, InputNumber, Select} from 'antd';
import {PlusOutlined} from '@ant-design/icons';
import Link from 'next/link';
import {filterModelOption, getLlmModelOptions, isSelectableLlmModel} from '@/app/opspilot/utils/modelOption';
import type {MemoryNodeConfigProps} from './types';

const { Option } = Select;

export const MemoryNodeConfig: React.FC<MemoryNodeConfigProps> = ({
  t,
  memorySpaces,
  loadingMemorySpaces,
  form,
  nodeType,
  llmModels,
  loadingLlmModels = false,
}) => {
  const isWriteNode = nodeType === 'memory_write';
  const selectedMemorySpaceId = Form.useWatch('memorySpace', form);
  const llmModelId = Form.useWatch('llmModel', form);
  const llmModelName = Form.useWatch('llmModelName', form);
  const modelChoices = getLlmModelOptions(
    llmModels,
    llmModelId,
    t,
    typeof llmModelName === 'string' && llmModelName ? [{ id: Number(llmModelId), name: llmModelName }] : [],
  );
  const selectedSpace = memorySpaces.find((s) => s.id === selectedMemorySpaceId);

  const applyDefaultModel = useCallback((id?: string) => {
    if (!isWriteNode || !id) return;
    const model = llmModels?.find((m) => m.id === Number(id));
    if (model && isSelectableLlmModel(model)) {
      form.setFieldsValue({ llmModel: model.id, llmModelName: model.name });
    }
  }, [form, isWriteNode, llmModels]);

  useEffect(() => {
    if (!form.getFieldValue('llmModel')) {
      applyDefaultModel(selectedSpace?.default_model);
    }
  }, [selectedSpace, applyDefaultModel, form]);

  return (
    <>
      <div className="relative">
        <Form.Item
          name="memorySpace"
          label={t('chatflow.nodeConfig.selectMemorySpace')}
          rules={[{ required: true, message: t('chatflow.nodeConfig.pleaseSelectMemorySpace') }]}
        >
          <Select
            placeholder={t('chatflow.nodeConfig.pleaseSelectMemorySpace')}
            loading={loadingMemorySpaces}
            showSearch
            onChange={(memorySpaceId) => {
              const space = memorySpaces.find((s) => s.id === memorySpaceId);
              if (space) {
                form.setFieldsValue({ memorySpaceName: space.name });
                applyDefaultModel(space.default_model);
              }
            }}
            filterOption={(input, option) =>
              option?.label?.toString().toLowerCase().includes(input.toLowerCase()) ?? false
            }
          >
            {memorySpaces.map((space) => (
              <Option key={space.id} value={space.id} label={space.name}>
                <div className="flex items-center justify-between">
                  <span>{space.name}</span>
                  <span className="text-xs text-gray-400 ml-2">
                    {space.scope === 'personal' ? t('memory.personal') : t('memory.team')}
                  </span>
                </div>
              </Option>
            ))}
          </Select>
        </Form.Item>
        <Link href="/opspilot/memory" target="_blank" className="absolute right-0 top-0">
          <Button
            type="link"
            size="small"
            icon={<PlusOutlined />}
            className="text-blue-500 hover:text-blue-600 text-xs"
          >
            {t('chatflow.nodeConfig.addMemorySpace')}
          </Button>
        </Link>
      </div>
      <Form.Item name="memorySpaceName" className="hidden">
        <input type="hidden" />
      </Form.Item>

      {/* 写入节点显示模型选择器 */}
      {isWriteNode && (
        <>
          <Form.Item
            name="llmModel"
            label={t('chatflow.nodeConfig.llmModel')}
            tooltip={t('chatflow.nodeConfig.memoryWriteModelTooltip')}
            rules={[{ required: true, message: t('chatflow.nodeConfig.pleaseSelectLlmModel') }]}
          >
            <Select
              placeholder={t('chatflow.nodeConfig.pleaseSelectLlmModel')}
              loading={loadingLlmModels}
              showSearch
              filterOption={filterModelOption}
              options={modelChoices}
              onChange={(modelId) => {
                const model = llmModels?.find((m) => m.id === modelId);
                form.setFieldsValue({ llmModelName: model?.name || '' });
              }}
            />
          </Form.Item>
          <Form.Item name="llmModelName" className="hidden">
            <input type="hidden" />
          </Form.Item>

          <Form.Item
            name="writeBatchSize"
            label={t('chatflow.nodeConfig.memoryWriteBatchSize')}
            tooltip={t('chatflow.nodeConfig.memoryWriteBatchSizeTooltip')}
            rules={[{ required: true, message: t('chatflow.nodeConfig.pleaseEnterMemoryWriteBatchSize') }]}
          >
            <InputNumber min={1} max={500} precision={0} className="w-full" />
          </Form.Item>
        </>
      )}
    </>
  );
};
