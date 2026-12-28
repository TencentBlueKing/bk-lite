import { getPluginConfig, type LogCollectType } from '../catalog';
import { cloneDeep } from 'lodash';
import type { TableDataItem } from '@/app/log/types';
import type { IntegrationLogInstance } from '@/app/log/types/integration';
import { useTranslation } from '@/utils/i18n';
import { filebeatFormSections, type FilebeatSection, type FormOptions } from './filebeatFormSections';
import { getAutoParams, getEditParams, getManualConfig } from '../config';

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
            getParams: (row: IntegrationLogInstance, config: TableDataItem) =>
              getAutoParams(pluginConfig, flatten(row, true), config)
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
            getParams: (formData: TableDataItem, configForm: TableDataItem) =>
              getEditParams(formData, configForm, (form) => flatten(form, false))
          },
          manual: getManualConfig(getCommonFormItems())
        };
        return { ...pluginConfig, ...configs[extra.mode] };
      }
    };
  };
}
