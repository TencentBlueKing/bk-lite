import React, { useEffect, useState } from 'react';
import { ExportOutlined } from '@ant-design/icons';
import type { MenuItem } from '@/types';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';

function canViewApiDocs(menus: MenuItem[]): boolean {
  return menus.some((item) =>
    (item.name === 'openapi_docs' && item.operation?.includes('View')) ||
    canViewApiDocs(item.children || []),
  );
}

export default function PlatformActionHelp() {
  const { t } = useTranslation();
  const { get } = useApiClient();
  const [showDocs, setShowDocs] = useState(false);

  useEffect(() => {
    let active = true;
    get<MenuItem[]>('/core/api/get_user_menus/', {
      params: { name: 'system-manager' },
      suppressErrorNotification: true,
    }).then((menus) => {
      if (active) setShowDocs(canViewApiDocs(menus));
    }).catch(() => {
      if (active) setShowDocs(false);
    });
    return () => { active = false; };
  }, [get]);

  return (
    <div className="space-y-4 text-sm leading-relaxed text-[var(--color-text-2)]">
      <div>
        <h3 className="mb-2 font-semibold text-[var(--color-text-1)]">{t('tool.usageExample')}</h3>
        <div>{t('tool.platformActionExample')}</div>
        <div className="mt-2 text-[var(--color-text-3)]">{t('tool.platformActionScope')}</div>
      </div>
      {showDocs && (
        <div>
          <a
            href="/system-manager/settings/openapi-docs"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-[var(--color-primary)] hover:underline"
          >
            {t('tool.viewApiDocs')} <ExportOutlined />
          </a>
          <div className="mt-1 text-xs text-[var(--color-text-3)]">{t('tool.apiDocsScope')}</div>
        </div>
      )}
    </div>
  );
}
