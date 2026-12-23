import { getPluginConfig, type LogCollectType } from '../catalog';
import { cloneDeep } from 'lodash';
import type { TableDataItem } from '@/app/log/types';
import type { IntegrationLogInstance } from '@/app/log/types/integration';
import { useTranslation } from '@/utils/i18n';
import { filebeatFormSections, type FilebeatSection, type FormOptions } from './filebeatFormSections';

interface Definition {
  collectType: LogCollectType;
  sections: readonly FilebeatSection[];
  editFormItems?: boolean;
  normalizePassword?: (value: unknown) => string;
}

export function createFlatFilebeatConfig(definition: Definition) {
  const { collectType, sections, editFormItems, normalizePassword } = definition;
  const pluginConfig = getPluginConfig(collectType);

  const flatten = (form: TableDataItem, normalize: boolean) => {
    const content: Record<string, unknown> = {};
    sections.forEach(({ form: formKey, flat = formKey, fields }) => {
      const section = form[formKey];
      content[`${flat}_enabled`] = !!section?.enabled;
      fields.forEach(({ name: value }) => {
        const raw = section?.[value];
        content[`${flat}_${value}`] = normalize && value === 'password' && normalizePassword
          ? normalizePassword(raw)
          : raw || (value === 'password' ? '' : []);
      });
    });
    return content;
  };

  return function useConfig() {
    const { t } = useTranslation();
    const getCommonFormItems = (options: FormOptions = {}) => filebeatFormSections(sections, options, t);
    return {
      getConfig: <Mode extends 'manual' | 'auto' | 'edit'>(extra: {
        dataSource?: IntegrationLogInstance[];
        mode: Mode;
        onTableDataChange?: (data: IntegrationLogInstance[]) => void;
      }) => {
        const configs = {
          auto: {
            formItems: getCommonFormItems({ disabledFormItems: {}, hiddenFormItems: {} }),
            initTableItems: {},
            defaultForm: Object.fromEntries(sections.map(({ form, initialEnabled, fields }) => [
              form,
              {
                enabled: initialEnabled,
                ...Object.fromEntries(fields.map(({ name, initial }) => [name, cloneDeep(initial)]))
              }
            ])),
            columns: [],
            getParams: (row: IntegrationLogInstance, config: TableDataItem) => ({
              collector: pluginConfig.collector,
              collect_type: pluginConfig.collect_type,
              configs: [flatten(row, true)],
              instances: cloneDeep(config.dataSource || []).map((item: TableDataItem) => ({
                ...item,
                node_ids: [item.node_ids].flat()
              }))
            })
          },
          edit: {
            getFormItems: () => getCommonFormItems({
              disabledFormItems: {},
              hiddenFormItems: {},
              ...(editFormItems && { isEdit: true })
            }),
            getDefaultForm: (formData: TableDataItem) => {
              const moduleData = (formData?.child?.content || []).find(
                (item: TableDataItem) => item.module === collectType
              ) || {};
              const form: Record<string, unknown> = {};
              sections.forEach(({ form: formKey, module = formKey, fields }) => {
                const source = moduleData[module];
                const section: Record<string, unknown> = { enabled: !!source?.enabled };
                fields.forEach(({ name: value }) => {
                  section[value] = source?.[`var.${value}`] || (value === 'password' ? '' : []);
                });
                form[formKey] = section;
              });
              return form;
            },
            getParams: (formData: TableDataItem, configForm: TableDataItem) => ({
              child: { ...cloneDeep(configForm?.child || {}), content: flatten(formData, false) }
            })
          },
          manual: {
            defaultForm: {},
            formItems: getCommonFormItems(),
            getParams: (row: TableDataItem) => ({
              instance_name: row.instance_name,
              instance_id: row.instance_id
            }),
            getConfigText: () => '--'
          }
        };
        return { ...pluginConfig, ...configs[extra.mode] };
      }
    };
  };
}
