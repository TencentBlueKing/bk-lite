'use client';

import { Button, Input, message } from 'antd';
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import type { FormChoice } from '../types';
import { useTranslation } from '@/utils/i18n';

interface Props {
  options: FormChoice[];
  tree: boolean;
  onChange: (options: FormChoice[]) => void;
}

export function SubformOptions({ options, tree, onChange }: Props) {
  const { t } = useTranslation();
  const values = new Set<string>();
  function collect(choices: FormChoice[]) {
    for (const choice of choices) {
      values.add(String(choice.value));
      if (choice.children) collect(choice.children);
    }
  }
  collect(options);
  function newChoice(): FormChoice {
    let n = 1;
    while (values.has(String(n))) n++;
    return { label: t('itsm.subformOptions.option') + n, value: String(n) };
  }
  function rows(items: FormChoice[], update: Props['onChange']) {
    return items.map((item, index) => {
      const patch = (next: Partial<FormChoice>) => update(items.map((entry, i) => i === index ? { ...entry, ...next } : entry));
      return <div key={item.value} className="flex flex-col gap-1">
        <div className="flex items-center gap-1">
          <Input aria-label={t('itsm.subformOptions.name')} value={item.label} onChange={e => patch({ label: e.target.value })} />
          <Input aria-label={t('itsm.subformOptions.value')} defaultValue={item.value} onBlur={e => {
            const value = e.target.value.trim();
            if (value === String(item.value)) return;
            if (!value || values.has(value)) {
              e.target.value = String(item.value);
              message.warning(t('itsm.subformOptions.invalidValue'));
              return;
            }
            patch({ value });
          }} />
          {tree && <Button aria-label={t('itsm.subformOptions.addChild') + ' ' + item.label} icon={<PlusOutlined />} onClick={() => patch({ children: [...(item.children || []), newChoice()] })} />}
          <Button type="text" size="small" className="shrink-0 px-1" aria-label={t('itsm.subformOptions.delete') + ' ' + item.label} icon={<DeleteOutlined />} onClick={() => update(items.filter((_, i) => i !== index))} />
        </div>
        {!!item.children?.length && <div className="ml-3 flex flex-col gap-1 border-l pl-2">
          {rows(item.children, children => patch({ children }))}
        </div>}
      </div>;
    });
  }
  return <div className="flex flex-col gap-2">
    <div className="flex min-h-8 items-center justify-between gap-3">
      <span className="text-sm font-medium leading-5 text-[var(--color-text-2)]">{t('itsm.subformOptions.custom')}</span>
      <Button type="text" size="small" className="shrink-0 px-1" icon={<PlusOutlined />} aria-label={t('itsm.subformOptions.add')} onClick={() => onChange([...options, newChoice()])}>{t('itsm.subformOptions.add')}</Button>
    </div>
    {rows(options, onChange)}
  </div>;
}
