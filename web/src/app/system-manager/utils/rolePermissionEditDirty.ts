let rolePermissionEditDirty = false;
let revertRolePermissionEdit: (() => void) | null = null;

export function setRolePermissionEditDirty(dirty: boolean) {
  rolePermissionEditDirty = dirty;
}

export function isRolePermissionEditDirty() {
  return rolePermissionEditDirty;
}

export function registerRolePermissionRevert(revert: (() => void) | null) {
  revertRolePermissionEdit = revert;
}

export function revertRolePermissionEditIfDirty() {
  revertRolePermissionEdit?.();
  rolePermissionEditDirty = false;
}
