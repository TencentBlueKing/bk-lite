import type { Meta, StoryObj } from '@storybook/nextjs';
import AutoAssociationMatchPairGroup from '@/components/auto-association-match-pair-group';
import ChartEmptyState from '@/components/chart-empty-state';
import CmdbConfigFileCompareDrawer from '@/app/cmdb/components/cmdb-config-file-compare-drawer';
import CmdbCredentialPoolEditor from '@/app/cmdb/(pages)/assetManage/autoDiscovery/collection/profess/components/credentialPoolEditor';
import CompactEmptyState from '@/components/compact-empty-state';
import DetailListPanel from '@/components/detail-list-panel';
import SectionHeader from '@/components/section-header';
import StructuredDataPreview from '@/components/structured-data-preview';
import SubscriptionDrawer from '@/app/cmdb/components/subscription/subscriptionDrawer';
import { UserInfoContext } from '@/context/userInfo';

const configFileVersions = [
  {
    id: 101,
    collect_task_id: 8,
    instance_id: 'host-001',
    model_id: 'bk_host',
    version: 'v3',
    file_path: '/etc/nginx/nginx.conf',
    file_name: 'nginx.conf',
    content_hash: 'hash-3',
    content_key: 'content-3',
    file_size: 2048,
    status: 'success',
    error_message: '',
    created_at: '2026-06-30T08:40:00Z',
  },
  {
    id: 102,
    collect_task_id: 8,
    instance_id: 'host-001',
    model_id: 'bk_host',
    version: 'v2',
    file_path: '/etc/nginx/nginx.conf',
    file_name: 'nginx.conf',
    content_hash: 'hash-2',
    content_key: 'content-2',
    file_size: 1880,
    status: 'success',
    error_message: '',
    created_at: '2026-06-28T07:10:00Z',
  },
];

const FamilyOverview = () => {
  return (
    <div className="space-y-6">

      <section className="space-y-4 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-1)] p-4">
        <SectionHeader
          spacing="flush"
          title="Auto-association rule semantics"
          titleClassName="text-sm font-semibold"
          description="AutoAssociationMatchPairGroup provides the shared compact display for CMDB field-match pairs across rule detail and rule editing surfaces."
        />

        <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-2)] p-4">
          <AutoAssociationMatchPairGroup
            items={[
              { key: 'hostname-ip', label: 'hostname = ip' },
              { key: 'name-instance_id', label: 'name = instance_id' },
            ]}
          />
        </div>
      </section>

      <section className="space-y-4 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-1)] p-4">
        <SectionHeader
          spacing="flush"
          title="Discovery credential workflow"
          titleClassName="text-sm font-semibold"
          description="CMDB auto-discovery tasks now share one governed credential-pool editor across SSH, SQL, SNMP, cloud, VM, config-file, and IPMI collection flows instead of carrying page-local card layouts."
        />

        <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-2)] p-4">
          <div className="space-y-4">
            <div className="space-y-2">
              <div className="text-sm font-medium text-[var(--color-text-1)]">SSH fallback order</div>
              <CmdbCredentialPoolEditor
                credentialShape="ssh"
                editMode
                credentialHelp={{
                  protocol: 'SSH',
                  credentialKind: 'Target host operating-system account',
                  instruction: 'Use an account that can sign in over SSH and run read-only collection commands.',
                  defaultPort: '22',
                }}
                value={[
                  { username: 'root', password: '******', port: '22' },
                  { username: 'ops-runner', password: '******', port: '2222' },
                ]}
                onChange={() => undefined}
              />
            </div>

            <div className="space-y-2">
              <div className="text-sm font-medium text-[var(--color-text-1)]">SNMP v3 secure credentials</div>
              <CmdbCredentialPoolEditor
                credentialShape="snmp"
                editMode
                credentialHelp={{
                  protocol: 'SNMP V2/V2C/V3',
                  credentialKind: 'SNMP authentication parameters',
                  instruction: 'V3 authPriv requires separate authentication and privacy algorithms and secrets.',
                  defaultPort: 'UDP 161',
                  fields: [
                    { name: 'Authentication algorithm', description: 'Must match the device user.', defaultValue: 'SHA-1' },
                    { name: 'Authentication password', description: 'Secret used to authenticate the V3 user.' },
                    { name: 'Privacy algorithm', description: 'Required for authPriv.', defaultValue: 'AES-128' },
                    { name: 'Privacy key', description: 'Secret used to encrypt authPriv traffic.' },
                  ],
                }}
                value={[
                  {
                    version: 'v3',
                    snmp_port: '161',
                    level: 'authPriv',
                    username: 'snmp-admin',
                    authkey: '******',
                    integrity: 'sha',
                    privacy: 'aes',
                    privkey: '******',
                  },
                ]}
                onChange={() => undefined}
              />
            </div>

            <div className="space-y-2">
              <div className="text-sm font-medium text-[var(--color-text-1)]">Cloud credential single entry</div>
              <CmdbCredentialPoolEditor
                credentialShape="cloud"
                editMode
                showCount={false}
                credentialHelp={{
                  protocol: 'Alibaba Cloud SDK / API',
                  credentialKind: 'AccessKey credentials',
                  instruction: 'Use a read-only or least-privilege RAM identity.',
                  fields: [
                    { name: 'AccessKey ID', description: 'Identifier from RAM access control.' },
                    { name: 'AccessKey Secret', description: 'Sensitive secret paired with the ID.' },
                    { name: 'Region', description: 'Loaded after the credentials are validated.' },
                  ],
                }}
                value={[
                  {
                    accessKey: 'AKIDEXAMPLE001',
                    accessSecret: '******',
                    regionId: 'cn-shanghai',
                    regionName: 'cn-shanghai',
                  },
                ]}
                onChange={() => undefined}
                cloudRegionOptions={[
                  { label: 'cn-shanghai', value: 'cn-shanghai' },
                  { label: 'cn-beijing', value: 'cn-beijing' },
                ]}
              />
            </div>

            <div className="grid gap-4 xl:grid-cols-2">
              <div className="space-y-2">
                <div className="text-sm font-medium text-[var(--color-text-1)]">InfluxDB optional Operator Token</div>
                <CmdbCredentialPoolEditor
                  credentialShape="influxdb"
                  editMode
                  allowAdd={false}
                  allowRemove={false}
                  showCount={false}
                  credentialHelp={{
                    protocol: 'HTTP / HTTPS',
                    credentialKind: 'Optional Operator Token',
                    instruction: 'Leave Token empty for basic identification. Providing it enables full configuration collection and carries instance-wide privilege risk.',
                    defaultPort: '8086',
                    fields: [
                      { name: 'Protocol', description: 'HTTPS is recommended for production.', defaultValue: 'HTTP', recommendedValue: 'HTTPS' },
                      { name: 'Port', description: 'InfluxDB HTTP API listening port.', defaultValue: '8086' },
                      { name: 'Operator Token', description: 'Optional elevated-privilege token.' },
                    ],
                  }}
                  value={[{ scheme: 'https', port: 8086, token: '', verify_tls: true }]}
                  onChange={() => undefined}
                />
              </div>

              <div className="space-y-2">
                <div className="text-sm font-medium text-[var(--color-text-1)]">Platform HTTPS API</div>
                <CmdbCredentialPoolEditor
                  credentialShape="platform_api"
                  editMode
                  allowAdd={false}
                  allowRemove={false}
                  showCount={false}
                  credentialHelp={{
                    protocol: 'HTTPS API',
                    credentialKind: 'OceanStor DeviceManager account',
                    instruction: 'Use a read-only or least-privilege DeviceManager account.',
                    defaultPort: '8088',
                    fields: [
                      { name: 'User', description: 'DeviceManager API username.' },
                      { name: 'Password', description: 'Password for the API account.' },
                      { name: 'Port', description: 'DeviceManager HTTPS API port.', defaultValue: '8088' },
                      { name: 'Verify certificate', description: 'Keep enabled outside trusted self-signed environments.', defaultValue: 'Enabled', recommendedValue: 'Enabled' },
                    ],
                  }}
                  value={[{ username: 'readonly-api', password: '******', port: 8088, verify_tls: true }]}
                  onChange={() => undefined}
                />
              </div>
            </div>

            <div className="max-w-[360px] space-y-2">
              <div className="text-sm font-medium text-[var(--color-text-1)]">Narrow drawer boundary</div>
              <CmdbCredentialPoolEditor
                credentialShape="sql"
                defaultPort={5432}
                credentialHelp={{
                  protocol: 'PostgreSQL',
                  credentialKind: 'Database account',
                  instruction: 'Use an account that can read configuration and metadata.',
                  defaultPort: '5432',
                  fields: [
                    { name: 'Port', description: 'PostgreSQL service port.', defaultValue: '5432' },
                  ],
                }}
                value={[{ user: 'collector', password: '******', port: 5432 }]}
                onChange={() => undefined}
              />
            </div>
          </div>
        </div>
      </section>

      <section className="space-y-4 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-1)] p-4">
        <SectionHeader
          spacing="flush"
          title="Discovery detail empty-state contract"
          titleClassName="text-sm font-semibold"
          description="CMDB collection detail and visualization views now expose governed business empties for no raw data, no topology facts, and missing topology canvases instead of carrying page-local fallback markup."
        />

        <div className="grid gap-4 xl:grid-cols-3">
          <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-2)] p-4">
            <SectionHeader spacing="compact" title="Collection raw data" titleClassName="text-sm font-medium" />
            <div className="space-y-3">
              <DetailListPanel
                labelWidthClassName="w-32"
                items={[
                  { label: 'instance_id', value: 'host-01', copyable: false },
                  { label: 'source_protocol', value: 'snmp', copyable: false },
                  {
                    label: 'payload',
                    copyable: false,
                    displayValue: (
                      <StructuredDataPreview
                        value={{
                          sysName: 'prod-host-01',
                          sysLocation: 'hangzhou-a',
                          cpu: 92.4,
                        }}
                        maxHeight="10rem"
                        className="rounded-md"
                      />
                    ),
                  },
                ]}
              />
              <CompactEmptyState description="No raw collection data is available for this task yet." className="py-6" />
            </div>
          </div>

          <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-2)] p-4">
            <SectionHeader spacing="compact" title="Topology facts" titleClassName="text-sm font-medium" />
            <CompactEmptyState description="No topology facts were generated for the selected collection task." className="py-8" />
          </div>

          <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-2)] p-4">
            <SectionHeader spacing="compact" title="Visualization canvas" titleClassName="text-sm font-medium" />
            <ChartEmptyState description="No topology links are available for this asset." compact style={{ height: '100%' }} />
          </div>
        </div>
      </section>

      <section className="space-y-4 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-1)] p-4">
        <SectionHeader
          spacing="flush"
          title="Subscription workflow"
          titleClassName="text-sm font-semibold"
          description="Asset list and asset detail pages already share one subscription-management drawer. Storybook now exposes that rule-management contract directly instead of leaving it implicit behind page actions."
        />

        <UserInfoContext.Provider
          value={{
            loading: false,
            roles: [],
            groups: [],
            groupTree: [],
            selectedGroup: { id: '1', name: 'Frontend Ops' },
            flatGroups: [
              { id: '1', name: 'Frontend Ops' },
              { id: '2', name: 'Cloud Platform' },
            ],
            isSuperUser: true,
            isFirstLogin: false,
            userId: '1001',
            username: 'ops-admin',
            displayName: 'Ops Admin',
            setSelectedGroup: () => undefined,
            refreshUserInfo: async () => undefined,
            includeChildren: false,
            setIncludeChildren: () => undefined,
            scopeKey: 'stable',
            beginOrgSwitch: () => undefined,
          }}
        >
          <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-2)] p-4">
            <SubscriptionDrawer
              open
              onClose={() => undefined}
              modelId="bk_host"
              modelName="Host"
            />
          </div>
        </UserInfoContext.Provider>
      </section>

      <section className="space-y-4 rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-1)] p-4">
        <SectionHeader
          spacing="flush"
          title="Config-file compare workflow"
          titleClassName="text-sm font-semibold"
          description="The config-file version compare drawer is now treated as a governed CMDB business workbench. Thin view wrappers stay page-local, while the synchronized diff contract is centralized in Storybook."
        />

        <div className="overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-bg-2)]">
          <div className="space-y-4 p-4">
            <div style={{ height: 700 }}>
              <CmdbConfigFileCompareDrawer
                open
                loading={false}
                compareTarget={{
                  latest_version_id: 101,
                  file_path: '/etc/nginx/nginx.conf',
                  file_name: 'nginx.conf',
                  collect_task_id: 8,
                  latest_version: 'v3',
                  latest_status: 'success',
                  latest_created_at: '2026-06-30T08:40:00Z',
                }}
                versionList={configFileVersions}
                leftVersionId={101}
                rightVersionId={102}
                leftContent={[
                  'http {',
                  '  include       mime.types;',
                  '  default_type  application/octet-stream;',
                  '  sendfile      on;',
                  '  keepalive_timeout  75;',
                  '}',
                ].join('\n')}
                rightContent={[
                  'http {',
                  '  include       mime.types;',
                  '  default_type  text/plain;',
                  '  sendfile      on;',
                  '  client_max_body_size 20m;',
                  '}',
                ].join('\n')}
                onClose={() => undefined}
                onLeftVersionChange={() => undefined}
                onRightVersionChange={() => undefined}
              />
            </div>

            <div style={{ height: 700 }}>
              <CmdbConfigFileCompareDrawer
                open
                loading={false}
                compareTarget={{
                  latest_version_id: 101,
                  file_path: '/etc/nginx/nginx.conf',
                  file_name: 'nginx.conf',
                  collect_task_id: 8,
                  latest_version: 'v3',
                  latest_status: 'success',
                  latest_created_at: '2026-06-30T08:40:00Z',
                }}
                versionList={configFileVersions}
                leftVersionId={101}
                rightVersionId={undefined}
                leftContent={[
                  'http {',
                  '  include       mime.types;',
                  '  default_type  application/octet-stream;',
                  '  sendfile      on;',
                  '  keepalive_timeout  75;',
                  '}',
                ].join('\n')}
                rightContent=""
                onClose={() => undefined}
                onLeftVersionChange={() => undefined}
                onRightVersionChange={() => undefined}
              />
            </div>
          </div>
        </div>
      </section>
    </div>
  );
};

const meta = {
  title: 'Business/CMDB/FamilyOverview',
  component: FamilyOverview,
  decorators: [
    (Story) => (
      <div style={{ maxWidth: 1120, padding: 24, background: 'var(--color-bg-2)' }}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof FamilyOverview>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Overview: Story = {};
