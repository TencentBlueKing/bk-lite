import { CopyOutlined, DeleteOutlined } from '@ant-design/icons';
import { Tooltip } from 'antd';
import { useTranslation } from '@/utils/i18n';

function ToolButton({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <Tooltip title={label}>
      <button
        type="button"
        aria-label={label}
        className="flex h-7 w-7 cursor-pointer items-center justify-center text-sm text-white hover:bg-white/20"
        onClick={onClick}
      >
        {children}
      </button>
    </Tooltip>
  );
}

function QuietToolButton({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <Tooltip title={label}>
      <button
        type="button"
        aria-label={label}
        className="flex h-5 w-5 cursor-pointer items-center justify-center rounded text-sm text-[var(--color-primary)] hover:bg-[var(--color-primary-bg-active)]"
        onClick={onClick}
      >
        {children}
      </button>
    </Tooltip>
  );
}

function QuietTools({ onCopy, onDelete, className }: { onCopy?: () => void; onDelete: () => void; className: string }) {
  const { t } = useTranslation();
  return (
    <div
      className={className}
      onPointerDown={(event) => event.stopPropagation()}
      onClick={(event) => event.stopPropagation()}
    >
      {onCopy ? <QuietToolButton label={t('itsm.common.copy')} onClick={onCopy}><CopyOutlined /></QuietToolButton> : null}
      <QuietToolButton label={t('itsm.common.delete')} onClick={onDelete}><DeleteOutlined /></QuietToolButton>
    </div>
  );
}

/** 表单字段和流程节点共用的角标：蓝色小图标，贴在载体上。 */
export function FieldCardTools({ onCopy, onDelete }: { onCopy: () => void; onDelete: () => void }) {
  return <QuietTools onCopy={onCopy} onDelete={onDelete} className="nodrag nopan absolute top-1 right-1.5 z-20 flex items-center gap-0.5" />;
}

export function NodeTools({ onCopy, onDelete }: { onCopy: () => void; onDelete: () => void }) {
  return <QuietTools onCopy={onCopy} onDelete={onDelete} className="nodrag nopan flex items-center gap-0.5" />;
}

export function CanvasTools({ onCopy, onDelete }: { onCopy?: () => void; onDelete: () => void }) {
  const { t } = useTranslation();
  return (
    <div
      className="nodrag nopan flex overflow-hidden rounded-md bg-[var(--color-primary)] shadow-xs"
      onPointerDown={(event) => event.stopPropagation()}
      onClick={(event) => event.stopPropagation()}
    >
      {onCopy ? <ToolButton label={t('itsm.common.copy')} onClick={onCopy}><CopyOutlined /></ToolButton> : null}
      <ToolButton label={t('itsm.common.delete')} onClick={onDelete}><DeleteOutlined /></ToolButton>
    </div>
  );
}
