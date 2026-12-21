'use client';

import React, { useState } from 'react';
import { Button } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';
import OperateDrawer from '@/components/operate-drawer';
import { useTranslation } from '@/utils/i18n';

export const INTEGRATION_DEPENDENCY_HELP_DRAWER_WIDTH = 420;

export const INTEGRATION_DEPENDENCY_HELP_SECTIONS = [
  {
    id: 'telegraf',
    title: 'Telegraf',
    bodyKey: 'monitor.integrations.dependencyHelpTelegraf',
  },
  {
    id: 'exporter',
    title: 'Exporter',
    bodyKey: 'monitor.integrations.dependencyHelpExporter',
  },
  {
    id: 'stargazer',
    title: 'StarGazer',
    bodyKey: 'monitor.integrations.dependencyHelpStarGazer',
  },
  {
    id: 'selfBuilt',
    titleKey: 'monitor.integrations.selfBuilt',
    bodyKey: 'monitor.integrations.dependencyHelpSelfBuilt',
  },
] as const;

const IntegrationDependencyHelp: React.FC = () => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const title = t('monitor.integrations.dependencyHelp');

  return (
    <>
      <Button
        type="text"
        icon={<QuestionCircleOutlined />}
        aria-label={title}
        onClick={() => setOpen(true)}
      />
      <OperateDrawer
        title={title}
        open={open}
        onClose={() => setOpen(false)}
        width={INTEGRATION_DEPENDENCY_HELP_DRAWER_WIDTH}
        destroyOnClose
      >
        <div className="space-y-5 text-sm leading-6 text-[var(--color-text-2)]">
          {INTEGRATION_DEPENDENCY_HELP_SECTIONS.map((section) => (
            <section key={section.id}>
              <h3 className="mb-1 text-sm font-medium text-[var(--color-text-1)]">
                {'title' in section ? section.title : t(section.titleKey)}
              </h3>
              <p className="mb-0">{t(section.bodyKey)}</p>
            </section>
          ))}
        </div>
      </OperateDrawer>
    </>
  );
};

export default IntegrationDependencyHelp;
