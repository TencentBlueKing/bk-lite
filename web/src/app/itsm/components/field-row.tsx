import { QuestionCircleOutlined } from '@ant-design/icons';
import { Tooltip } from 'antd';

/** 说明放在标签旁的问号里，避免灰字备注铺在控件下面。 */
export function FieldTip({ tip, width }: { tip: string; width?: number }) {
  return <Tooltip title={<span className="whitespace-pre-line">{tip}</span>} styles={width ? { root: { maxWidth: width } } : undefined}>
    <button type="button" aria-label={tip} className="ms-1 inline-flex items-center cursor-help border-0 bg-transparent p-0 text-sm leading-none text-[var(--color-text-3)]" onClick={event => event.preventDefault()}>
      <QuestionCircleOutlined />
    </button>
  </Tooltip>;
}

/** 与系统管理弹窗一致：标签在控件上方，不占固定横排宽度。 */
export function FieldRow({
  label,
  required = false,
  error,
  tip,
  extra,
  children,
}: {
  label: string;
  required?: boolean;
  error?: string;
  tip?: string;
  extra?: React.ReactNode;
  children: React.ReactNode;
  align?: 'center' | 'start';
}) {
  const labelNode = (
    <span className="inline-flex items-center leading-5 text-[var(--color-text-2)]">
      {required && <span className="mr-1 text-[var(--color-fail)]" aria-hidden="true">*</span>}
      {label}
      {tip ? <FieldTip tip={tip} /> : null}
    </span>
  );
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      {extra ? <div className="flex min-h-8 items-center justify-between gap-3">{labelNode}{extra}</div> : labelNode}
      <div className="min-w-0">{children}</div>
      {error && <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{error}</p>}
    </div>
  );
}
