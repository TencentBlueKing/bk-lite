import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const root = dirname(fileURLToPath(import.meta.url));
const alertList = readFileSync(resolve(root, '../../../../../hooks/useAlertList.ts'), 'utf8');
const fingerprint = readFileSync(
  resolve(root, '../../assetManage/autoDiscovery/featureLibrary/FingerprintPage.tsx'),
  'utf8',
);
const metricViewsRoot = resolve(root, '../../../../monitor/components/metric-views');
const metricCatalog = readFileSync(resolve(metricViewsRoot, 'useMetricCatalog.ts'), 'utf8');
const directoryCards = readFileSync(resolve(metricViewsRoot, 'useMetricDirectoryCards.tsx'), 'utf8');
const page = readFileSync(resolve(root, '../page.tsx'), 'utf8');
const integrationList = readFileSync(
  resolve(root, '../../../../monitor/(pages)/integration/list/page.tsx'),
  'utf8',
);
const groupPage = readFileSync(
  resolve(root, '../../../../monitor/(pages)/integration/group/page.tsx'),
  'utf8',
);
const managementPage = readFileSync(
  resolve(root, '../../assetManage/management/page.tsx'),
  'utf8',
);
const monitorView = readFileSync(
  resolve(root, '../../../../monitor/(pages)/view/page.tsx'),
  'utf8',
);
const monitorTemplate = readFileSync(
  resolve(root, '../../../../monitor/(pages)/event/template/page.tsx'),
  'utf8',
);
const monitorAlert = readFileSync(
  resolve(root, '../../../../monitor/(pages)/event/alert/page.tsx'),
  'utf8',
);
const monitorStrategy = readFileSync(
  resolve(root, '../../../../monitor/(pages)/event/strategy/page.tsx'),
  'utf8',
);
const policyGroup = readFileSync(
  resolve(root, '../../../../monitor/(pages)/event/policy-group/page.tsx'),
  'utf8',
);
const integrationObject = readFileSync(
  resolve(root, '../../../../monitor/(pages)/integration/object/page.tsx'),
  'utf8',
);
const scanPage = readFileSync(
  resolve(root, '../../assetManage/autoDiscovery/scan/page.tsx'),
  'utf8',
);
const featureProcess = readFileSync(
  resolve(root, '../../assetManage/autoDiscovery/featureLibrary/process/page.tsx'),
  'utf8',
);
const featurePort = readFileSync(
  resolve(root, '../../assetManage/autoDiscovery/featureLibrary/port/page.tsx'),
  'utf8',
);
const featureSoid = readFileSync(
  resolve(root, '../../assetManage/autoDiscovery/featureLibrary/soid/page.tsx'),
  'utf8',
);
const professPage = readFileSync(
  resolve(root, '../../assetManage/autoDiscovery/collection/profess/page.tsx'),
  'utf8',
);
const assetSearchPage = readFileSync(
  resolve(root, '../../assetSearch/page.tsx'),
  'utf8',
);
const assetSearchLanding = readFileSync(
  resolve(root, '../../assetSearch/landing.tsx'),
  'utf8',
);
const integrationAsset = readFileSync(
  resolve(root, '../../../../monitor/(pages)/integration/asset/page.tsx'),
  'utf8',
);
const integrationListTree = readFileSync(
  resolve(root, '../../../../monitor/(pages)/integration/list/page.tsx'),
  'utf8',
);
const logAlert = readFileSync(
  resolve(root, '../../../../log/(pages)/event/alert/page.tsx'),
  'utf8',
);
const logStrategy = readFileSync(
  resolve(root, '../../../../log/(pages)/event/strategy/page.tsx'),
  'utf8',
);
const pluginManager = readFileSync(
  resolve(root, '../../assetManage/autoDiscovery/customPlugin/PluginManager.tsx'),
  'utf8',
);
const logGrouping = readFileSync(
  resolve(root, '../../../../log/(pages)/integration/grouping/page.tsx'),
  'utf8',
);
const logIntegrationList = readFileSync(
  resolve(root, '../../../../log/(pages)/integration/list/page.tsx'),
  'utf8',
);
const logSourceDevice = readFileSync(
  resolve(root, '../../../../log/(pages)/integration/source-device/page.tsx'),
  'utf8',
);
const logAnalysis = readFileSync(
  resolve(root, '../../../../log/(pages)/analysis/page.tsx'),
  'utf8',
);
const logReceive = readFileSync(
  resolve(root, '../../../../log/(pages)/integration/receive/page.tsx'),
  'utf8',
);
const associationsPage = readFileSync(
  resolve(root, '../../assetManage/management/detail/associations/page.tsx'),
  'utf8',
);
const attributesPage = readFileSync(
  resolve(root, '../../assetManage/management/detail/attributes/page.tsx'),
  'utf8',
);
const autoAssociationRulesPage = readFileSync(
  resolve(root, '../../assetManage/management/detail/autoAssociationRules/page.tsx'),
  'utf8',
);
const uniqueRulesPage = readFileSync(
  resolve(root, '../../assetManage/management/detail/uniqueRules/page.tsx'),
  'utf8',
);
const duplicateRulesPage = readFileSync(
  resolve(root, '../../assetManage/management/detail/duplicateRules/page.tsx'),
  'utf8',
);
const configFilesPage = readFileSync(
  resolve(root, '../detail/configFiles/page.tsx'),
  'utf8',
);
const metricCatalogPage = readFileSync(
  resolve(root, '../../../../monitor/(pages)/integration/list/detail/metric/page.tsx'),
  'utf8',
);
const monitorViewMetrics = readFileSync(
  resolve(root, '../../../../monitor/(pages)/view/monitorView.tsx'),
  'utf8',
);
const metricViews = readFileSync(
  resolve(root, '../../../../monitor/components/metric-views/index.tsx'),
  'utf8',
);
const monitorAlarm = readFileSync(
  resolve(root, '../../../../monitor/(pages)/view/monitorAlarm.tsx'),
  'utf8',
);
const searchPage = readFileSync(
  resolve(root, '../../../../monitor/(pages)/search/page.tsx'),
  'utf8',
);
const searchResultCard = readFileSync(
  resolve(root, '../../../../monitor/(pages)/search/searchResultCard.tsx'),
  'utf8',
);

describe('pilot list load failure contracts', () => {
  it('keeps asset rows on refresh failure and clears them when the model scope reloads', () => {
    expect(page).toContain('setTableLoadError(true)');
    expect(page).toContain("t('common.loadListFailed')");
    expect(page).toContain('setTableData([])');
    expect(page).toContain('tableLoadError ? (');
  });

  it('does not treat integration catalog, group, or view failures as empty data', () => {
    expect(integrationList).toContain('setListLoadError(true)');
    expect(integrationList).toContain("t('common.loadListFailed')");
    expect(integrationList).toContain("appliedSearch ? t('common.noResult') : t('common.noData')");
    expect(groupPage).toContain('setListLoadError(true)');
    expect(groupPage).toContain('listLoadError && !ruleList.length ? null');
  });

  it('does not treat CMDB model management or monitor tree/list failures as empty data', () => {
    expect(managementPage).toContain('setLoadError(true)');
    expect(managementPage).toContain("t('common.loadFailed')");
    expect(monitorView).toContain('setTreeLoadError(true)');
    expect(monitorTemplate).toContain('setListLoadError(true)');
    expect(monitorTemplate).toContain('setAppliedSearchKeyword(\'\')');
    expect(monitorAlert).toContain('setTreeLoadError(true)');
    expect(monitorAlert).toContain('useAlertList<');
    expect(alertList).toContain('setLoadError(true)');
    expect(monitorAlert).toContain('{listLoadError ? (');
    expect(monitorAlert).toContain('listLoadError && !tableData.length ? null');
    expect(monitorStrategy).toContain('setTreeLoadError(true)');
    expect(monitorStrategy).toContain('setListLoadError(true)');
    expect(monitorStrategy).toContain('{listLoadError ? (');
    expect(monitorStrategy).toContain('listLoadError && !tableData.length ? null');
    expect(monitorTemplate).toContain('{listLoadError ? (');
    expect(monitorTemplate).toContain('listLoadError && !templateGroups.length ? null');
    expect(policyGroup).toContain('setListLoadError(true)');
    expect(policyGroup).toContain('setTreeLoadError(true)');
    expect(integrationObject).toContain('setObjectLoadError(true)');
    expect(integrationObject).toContain('setTypeLoadError(true)');
    expect(scanPage).toContain('setLoadError(true)');
    expect(featureProcess).toContain('<FingerprintPage');
    expect(featurePort).toContain('<FingerprintPage');
    expect(fingerprint).toContain('setLoadError(true)');
    expect(featureSoid).toContain('setLoadError(true)');
    expect(professPage).toContain('setListLoadError(true)');
    expect(professPage).toContain('setCategoryLoadError(true)');
    expect(assetSearchPage).toContain('setRecentChangeLoadError(true)');
    expect(assetSearchPage).toContain('setFollowedLoadError(true)');
    expect(assetSearchPage).toContain('setCategoryLoadError(true)');
    expect(assetSearchLanding).toContain('recentChangeLoadError && !recentChanges.length');
    expect(integrationAsset).toContain('setListLoadError(true)');
    expect(integrationAsset).toContain('setTreeLoadError(true)');
    expect(integrationListTree).toContain('setTreeLoadError(true)');
    expect(groupPage).toContain('setTreeLoadError(true)');
  });

  it('clears applied log alert search when switching tabs', () => {
    expect(logAlert).toContain("setSearchText('')");
    expect(logAlert).toContain("setAppliedSearch('')");
    expect(logAlert).toContain('useAlertList<');
    expect(logAlert).toContain('{listLoadError ? (');
    expect(logStrategy).toContain('setListLoadError(true)');
    expect(pluginManager).toContain('setLoadError(true)');
    expect(logGrouping).toContain('setListLoadError(true)');
    expect(logIntegrationList).toContain('setListLoadError(true)');
    expect(logSourceDevice).toContain('setListLoadError(true)');
    expect(logAnalysis).toContain('setTreeLoadError(true)');
    expect(logReceive).toContain('setListLoadError(true)');
    expect(logReceive).toContain('setTreeLoadError(true)');
  });

  it('does not treat remaining CMDB and monitor catalog failures as empty data', () => {
    expect(associationsPage).toContain('setLoadError(true)');
    expect(attributesPage).toContain('setLoadError(true)');
    expect(autoAssociationRulesPage).toContain('setLoadError(true)');
    expect(uniqueRulesPage).toContain('setLoadError(true)');
    expect(duplicateRulesPage).toContain('setLoadError(true)');
    expect(configFilesPage).toContain('setFileListLoadError(true)');
    expect(metricCatalogPage).toContain('setCatalogLoadError(true)');
    for (const view of [monitorViewMetrics, metricViews]) {
      expect(view).toContain('useMetricCatalog(');
      expect(view).toContain('useMetricDirectoryCards(');
    }
    expect(metricCatalog).toContain('setCatalogLoadFailed(true)');
    expect(directoryCards).toContain('loadFailed: catalogLoadFailed');
    expect(directoryCards).toContain('onRetry={retryCatalog}');
    expect(monitorAlarm).toContain('setListLoadError(true)');
    expect(searchPage).toContain('loadError: true');
    expect(searchResultCard).toContain('{item.loadError ? (');
    expect(searchResultCard).toContain('item.loadError && !item.data.length ? null');
  });
});
