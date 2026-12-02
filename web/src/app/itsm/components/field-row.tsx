/** 与系统管理弹窗一致：标签在控件上方，不占固定横排宽度。 */
export function FieldRow({
  label,
  required = false,
  error,
  children,
}: {
  label: string;
  required?: boolean;
  error?: string;
  children: React.ReactNode;
  align?: 'center' | 'start';
}) {
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      <span className="leading-5 text-[var(--color-text-2)]">
        {required && <span className="mr-1 text-[var(--color-fail)]" aria-hidden="true">*</span>}
        {label}
      </span>
      <div className="min-w-0">{children}</div>
      {error && <p role="alert" className="m-0 text-xs leading-5 text-[var(--color-fail)]">{error}</p>}
    </div>
  );
}
