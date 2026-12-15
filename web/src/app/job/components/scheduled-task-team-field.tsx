'use client';

import React from 'react';
import { Form } from 'antd';
import GroupTreeSelect from '@/components/group-tree-select';
import { useTranslation } from '@/utils/i18n';
import { toSingleScheduledTeam } from '@/app/job/utils/scheduledTaskPayload';

interface SingleTeamSelectProps {
  value?: number;
  onChange?: (value: number | number[] | undefined) => void;
  onUserChange?: () => void;
  placeholder?: string;
}

const SingleTeamSelect: React.FC<SingleTeamSelectProps> = ({
  value,
  onChange,
  onUserChange,
  placeholder,
}) => (
  <GroupTreeSelect
    multiple={false}
    allowClear
    value={value}
    placeholder={placeholder}
    onChange={(next) => {
      onUserChange?.();
      onChange?.(next);
    }}
  />
);

interface ScheduledTaskTeamFieldProps {
  onUserChange?: () => void;
}

const ScheduledTaskTeamField: React.FC<ScheduledTaskTeamFieldProps> = ({ onUserChange }) => {
  const { t } = useTranslation();

  return (
    <Form.Item
      name="team"
      label={t('job.organization')}
      rules={[
        {
          validator: async (_, value) => {
            if (!toSingleScheduledTeam(value)) {
              throw new Error(t('job.scheduledTaskSingleTeamRequired'));
            }
          },
        },
      ]}
    >
      <SingleTeamSelect
        onUserChange={onUserChange}
        placeholder={t('job.organizationPlaceholder')}
      />
    </Form.Item>
  );
};

export default ScheduledTaskTeamField;
