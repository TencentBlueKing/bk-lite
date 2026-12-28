import { Button, Divider, Select } from 'antd';
import { ExportOutlined, ReloadOutlined } from '@ant-design/icons';

export interface AccountAssociationOption {
  id: number;
  name: string;
  integration_instance_id: number;
  integration_instance_name: string;
}

export default function AccountAssociationField({
  value,
  onChange,
  options,
  loading,
  onRefresh,
  onManage,
  placeholder,
  manageLabel,
}: {
  value?: number | null;
  onChange?: (value: number | null) => void;
  options: AccountAssociationOption[];
  loading?: boolean;
  onRefresh?: () => void;
  onManage?: () => void;
  placeholder?: string;
  manageLabel?: string;
}) {
  return (
    <div className="flex items-start gap-2">
      <Select
        className="min-w-0 flex-1"
        allowClear
        placeholder={placeholder}
        value={value ?? undefined}
        options={options.map((item) => ({
          value: item.id,
          label: `${item.name}（${item.integration_instance_name}）`,
        }))}
        onChange={(next) => onChange?.(next ?? null)}
        dropdownRender={(menu) => (
          <>
            {menu}
            <Divider style={{ margin: '8px 0' }} />
            <div className="px-2 pb-1">
              <Button
                type="link"
                size="small"
                icon={<ExportOutlined />}
                onMouseDown={(event) => event.preventDefault()}
                onClick={onManage}
              >
                {manageLabel}
              </Button>
            </div>
          </>
        )}
      />
      <Button icon={<ReloadOutlined />} loading={loading} onClick={onRefresh} />
    </div>
  );
}
