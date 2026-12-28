import type { UploadFile } from 'antd';

import type { Patch } from '@/app/patch-manager/types';

export interface WindowsPackageUploadState {
  visible: boolean;
  disabled: boolean;
  showRemoveIcon: boolean;
  fileList: UploadFile[];
}

/** Windows 手工补丁编辑时的文件展示与替换权限。 */
export function getWindowsPackageUploadState(patch: Patch | null): WindowsPackageUploadState {
  const visible = !!patch && patch.os_type === 'windows' && (patch.sources.length === 0 || !patch.package_info);
  if (!visible || !patch) {
    return { visible: false, disabled: true, showRemoveIcon: false, fileList: [] };
  }

  const canReplace = patch.pkg_status === 'download_failed' || !patch.package_info;
  const fileList: UploadFile[] = patch.package_info ? [{
    uid: `windows-package-${patch.id}`,
    name: patch.package_info.file_name,
    status: canReplace ? 'error' : 'done',
    size: patch.package_info.file_size,
  }] : [];

  return {
    visible: true,
    disabled: !canReplace,
    showRemoveIcon: canReplace,
    fileList,
  };
}

/** 编辑时是否已经选了尚未保存的新补丁文件。 */
export function windowsPackageReplacementSelected(files: unknown): boolean {
  if (!Array.isArray(files)) return false;
  return files.some((file) => {
    if (!file || typeof file !== 'object') return false;
    return Boolean((file as { originFileObj?: unknown }).originFileObj);
  });
}
