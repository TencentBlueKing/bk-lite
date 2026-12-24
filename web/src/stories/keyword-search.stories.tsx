import type { Meta, StoryObj } from '@storybook/nextjs';
import { useState } from 'react';
import KeywordSearch from '@/components/keyword-search';

const meta: Meta<typeof KeywordSearch> = {
  title: 'Components/Interaction/KeywordSearch',
  component: KeywordSearch,
};

export default meta;

type Story = StoryObj<typeof KeywordSearch>;

function KeywordSearchDemo({ disabled = false }: { disabled?: boolean }) {
  const [value, setValue] = useState('');
  const [applied, setApplied] = useState('');
  return (
    <div className="flex flex-col gap-2">
      <KeywordSearch
        allowClear
        disabled={disabled}
        className="w-60"
        placeholder="搜索名称"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        onSearch={(next) => setApplied(next)}
      />
      <div className="text-xs text-[var(--color-text-3)]">
        已提交：{applied || '（空）'}
      </div>
    </div>
  );
}

export const Default: Story = {
  render: () => <KeywordSearchDemo />,
};

export const Disabled: Story = {
  render: () => <KeywordSearchDemo disabled />,
};

export const LiveFilter: Story = {
  render: () => {
    const [value, setValue] = useState('');
    return (
      <KeywordSearch
        live
        allowClear
        className="w-60"
        placeholder="过滤候选项"
        value={value}
        onChange={(event) => setValue(event.target.value)}
      />
    );
  },
};
