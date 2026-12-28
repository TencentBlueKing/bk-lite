'use client';

import { ApartmentOutlined } from '@ant-design/icons';
import { Button, Checkbox, Tooltip } from 'antd';
import { useUserInfoContext } from '@/context/userInfo';
import { useTranslation } from '@/utils/i18n';

export interface CatalogScopeSegmentedProps {
  unassignedOnly: boolean;
  onChange: (unassignedOnly: boolean) => void;
  count?: number;
  resourceName?: string;
  className?: string;
  appearance?: 'button' | 'checkbox';
}

const joinClassNames = (...values: Array<string | false | undefined>) =>
  values.filter(Boolean).join(' ');

const CatalogScopeSegmented = ({
  unassignedOnly,
  onChange,
  count,
  resourceName,
  className = '',
  appearance = 'checkbox',
}: CatalogScopeSegmentedProps) => {
  const { t } = useTranslation();
  const { isSuperUser, loading } = useUserInfoContext();

  if (loading || !isSuperUser) {
    return null;
  }

  const resource = resourceName || t('common.instance', '实例');
  const hasCount = typeof count === 'number' && count > 0;
  const notice = unassignedOnly
    ? t('common.unassignedViewingNotice', '正在查看未归属{resource}', { resource })
    : t('common.unassignedDetectedNotice', '有未归属{resource}，普通成员不可见', { resource });

  if (appearance === 'checkbox') {
    return (
      <Tooltip title={notice}>
        <Checkbox
          checked={unassignedOnly}
          className={joinClassNames('shrink-0', className)}
          onChange={(event) => onChange(event.target.checked)}
        >
          {hasCount ? (
            <span className="tabular-nums">
              {t('common.viewUnassignedOnlyCount', '仅看未归属（{count}）', { count })}
            </span>
          ) : t('common.viewUnassignedOnly', '仅看未归属')}
        </Checkbox>
      </Tooltip>
    );
  }

  return (
    <Button
      type={unassignedOnly ? 'primary' : 'default'}
      icon={<ApartmentOutlined aria-hidden="true" />}
      aria-pressed={unassignedOnly}
      aria-label={notice}
      className={joinClassNames('shrink-0', className)}
      onClick={() => onChange(!unassignedOnly)}
    >
      {hasCount ? (
        <span className="tabular-nums">
          {t('common.unassignedCount', '未归属（{count}）', { count })}
        </span>
      ) : t('common.unassigned', '未归属')}
    </Button>
  );
};

export default CatalogScopeSegmented;
export { CatalogScopeSegmented };
