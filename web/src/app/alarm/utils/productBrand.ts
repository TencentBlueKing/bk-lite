const PRODUCT_NAME_PATTERN = /BlueKing Lite|BK-Lite|Bk-Lite|BKLite|BkLite/g;

const EmptyLicenseReminder = () => null;

const loadLicenseReminder = () => {
  try {
    // 与顶栏同一判断：企业包在时能加载许可提醒，社区版没有这个模块。
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const mod = require('@/app/system-manager/(enterprise)/components/license-reminder');
    return mod.LicenseReminder || EmptyLicenseReminder;
  } catch {
    return EmptyLicenseReminder;
  }
};

export const isEnterpriseEdition = () => loadLicenseReminder() !== EmptyLicenseReminder;

export const productBrandName = () => (isEnterpriseEdition() ? 'WeOps X' : 'BkLite');

export const withProductBrand = (value: string) => value.replace(PRODUCT_NAME_PATTERN, productBrandName());
