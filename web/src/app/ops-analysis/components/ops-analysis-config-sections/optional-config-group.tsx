import React, { useEffect } from 'react';
import { DownOutlined } from '@ant-design/icons';
import { Form } from 'antd';
import type { NamePath } from 'antd/es/form/interface';

export const OptionalGroup = ({
  title,
  summary,
  open,
  testId,
  onToggle,
  children,
}: {
  title: string;
  summary: string;
  open: boolean;
  testId: string;
  onToggle: () => void;
  children: React.ReactNode;
}) => (
  <section>
    <button
      type="button"
      aria-expanded={open}
      data-testid={testId}
      className="flex w-full cursor-pointer items-center gap-2 rounded-md py-3 text-left transition-colors duration-150 hover:bg-(--color-fill-1) focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-primary)]"
      onClick={onToggle}
    >
      <DownOutlined
        aria-hidden
        data-testid={`${testId}-chevron`}
        className={`shrink-0 text-xs text-(--color-text-3) transition-transform duration-150 ${open ? '' : '-rotate-90'}`}
      />
      <span className="min-w-0 flex-1 truncate text-sm font-medium leading-5 text-(--color-text-1)">
        {title}
      </span>
      <span
        data-testid={`${testId}-summary`}
        hidden={open}
        className="max-w-[45%] shrink-0 truncate text-xs leading-5 text-(--color-text-3)"
      >
        {summary}
      </span>
    </button>
    <div
      data-testid={`${testId}-body`}
      className={open ? 'pb-3 pl-5' : 'hidden'}
      hidden={!open}
    >
      {children}
    </div>
  </section>
);

/** 收起时字段仍挂在表单上。校验失败后展开并滚到出错项。 */
export const ConfigFieldErrorReveal = ({
  name,
  open,
  onInvalid,
}: {
  name: NamePath;
  open: boolean;
  onInvalid: () => void;
}) => {
  const { status } = Form.Item.useStatus();
  const form = Form.useFormInstance();
  useEffect(() => {
    if (status !== 'error') return;
    if (!open) onInvalid();
    form.scrollToField(name, { block: 'center' });
  }, [form, name, onInvalid, open, status]);
  return null;
};

export const FieldControl = ({
  reveal,
  children,
  ...controlProps
}: {
  reveal: {
    name: NamePath;
    open: boolean;
    onInvalid: () => void;
  };
  children: React.ReactElement;
} & Record<string, unknown>) => (
  <>
    <ConfigFieldErrorReveal
      name={reveal.name}
      open={reveal.open}
      onInvalid={reveal.onInvalid}
    />
    {React.cloneElement(children, controlProps)}
  </>
);
