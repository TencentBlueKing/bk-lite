export const USER_PRIMARY_CHIP =
  'rounded border border-[color-mix(in_srgb,var(--color-primary)_24%,transparent)] bg-[color-mix(in_srgb,var(--color-primary)_12%,var(--color-bg))] px-2 py-0.5 text-xs font-medium text-[var(--color-primary)]';

export const USER_NEUTRAL_CHIP =
  'rounded bg-[var(--color-fill-2)] px-2 py-0.5 text-xs font-medium text-[var(--color-text-2)]';

export const USER_INHERIT_CHIP =
  'inline-block max-w-full truncate rounded border border-[var(--color-border-3)] bg-[var(--color-fill-1)] px-2 py-0.5 text-xs font-medium text-[var(--color-text-2)]';

export const USER_SECTION_TITLE =
  'mb-2 text-[14.5px] font-semibold leading-[22px] text-[var(--color-text-1)]';

/** 编辑抽屉里的同步说明：同一套底、字号和行高。 */
export const USER_FORM_NOTICE =
  'mb-3 flex shrink-0 items-start gap-1.5 rounded-md bg-[var(--color-fill-1)] px-3 py-2 text-xs leading-5 text-[var(--color-text-2)]';

/** 提示前的圈叹号：线框、与正文同级字色，避免实心灰块。 */
export const USER_FORM_NOTICE_ICON =
  'mt-0.5 shrink-0 text-[13px] leading-none text-[var(--color-text-2)]';

export const USER_LOCK_CHIP =
  'rounded border border-[color-mix(in_srgb,var(--color-warning)_42%,transparent)] bg-[color-mix(in_srgb,var(--color-warning)_22%,transparent)] px-2 py-0.5 text-xs font-medium text-[var(--color-warning)]';

export const USER_IDLE_CHIP =
  'rounded border border-[var(--color-border-1)] bg-[var(--color-bg)] px-2 py-0.5 text-xs font-medium text-[var(--color-text-1)]';

export const USER_ROLE_PILL_IDLE =
  'inline-flex max-w-full items-center gap-1.5 py-0.5 text-xs';

export const USER_ROLE_PILL_PERSONAL =
  'inline-flex max-w-full items-center gap-1.5 py-0.5 text-xs';

export const USER_ROLE_PILL_INHERITED =
  'inline-flex max-w-full items-center gap-1.5 rounded bg-[color-mix(in_srgb,var(--color-warning)_12%,var(--color-bg))] px-1.5 py-0.5 text-xs';

export const USER_EDIT_DRAWER_WIDTH = 850;
export const USER_ROLE_PREVIEW_WIDTH = 530;
export const USER_ROLE_APP_COL_WIDTH = 130;
export const USER_ROLE_TABLE_BODY_HEIGHT = 'calc(100vh - 360px)';

export type OrgKind = 'normal' | 'virtual' | 'synced';

export function orgKindOf(syncSource: number | null | undefined, isVirtual?: boolean): OrgKind {
  if (syncSource != null) {
    return 'synced';
  }
  if (isVirtual) {
    return 'virtual';
  }
  return 'normal';
}

const ORG_KIND_COLOR: Record<OrgKind, string> = {
  normal: 'bg-[var(--color-fill-4)] text-[var(--color-text-2)]',
  virtual: 'bg-[var(--color-category-virtual-bg)] text-[var(--color-category-virtual)]',
  synced: 'bg-[var(--color-primary-bg-active)] text-[var(--color-primary)]',
};

export function orgKindChipClass(kind: OrgKind, size: 'compact' | 'field' = 'compact'): string {
  const box = size === 'field'
    ? 'inline-flex items-center rounded px-2 py-0.5 text-xs font-medium'
    : 'inline-flex shrink-0 items-center whitespace-nowrap rounded px-1.5 py-px text-[11px] font-normal leading-4';
  return `${box} ${ORG_KIND_COLOR[kind]}`;
}
export const ROLE_MANAGE_PERMISSION_PATH = '/system-manager/application/manage/role';
export const USER_ROLE_CREATE_DRAWER_WIDTH = 720;
export const USER_RULE_FORM_DRAWER_WIDTH = 830;
export const USER_MERGED_MENUS_TABLE_BODY_HEIGHT = 360;
export const USER_INSTANCE_APP_COL_WIDTH = 128;
export const USER_INSTANCE_RULE_COL_WIDTH = 160;
export const USER_INSTANCE_RANGE_COL_WIDTH = 360;
export const USER_INSTANCE_ACTION_COL_WIDTH = 128;
export const USER_INSTANCE_TABLE_BODY_HEIGHT = 280;

/** 未配置规则的组织：比 fill-2 浅一档的 fill-1。表头也用这个色，靠结构分开。 */
export const USER_INSTANCE_EMPTY =
  'm-0 mt-2 rounded-md bg-[var(--color-fill-1)] px-3 py-3 text-center text-[13px] leading-5 text-[var(--color-text-3)]';
