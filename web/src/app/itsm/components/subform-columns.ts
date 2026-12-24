import type { FormFieldSchema } from '../types';

type Translate = (id: string, defaultMessage?: string) => string;

export function subformColumns(field: FormFieldSchema, t?: Translate): FormFieldSchema[] {
  const defaultColumns = t
    ? `${t('itsm.design.jobSettings.defaultColumnName', '名称')}:name\n${t('itsm.design.jobSettings.defaultColumnQuantity', '数量')}:quantity:number`
    : '名称:name\n数量:quantity:number';
  return field.children && (field.children.length || !field.props?.columns) ? field.children
    : String(field.props?.columns || defaultColumns).split('\n').filter(Boolean).map((line) => {
      const [label, key = label, type = 'input'] = line.split(':');
      return { key: key.trim(), label: label.trim(), type };
    });
}
