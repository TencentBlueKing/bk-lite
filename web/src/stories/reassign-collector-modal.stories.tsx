import React, { useState } from 'react';
import type { Meta, StoryObj } from '@storybook/nextjs';
import { Button } from 'antd';
import ReassignCollectorModal from '@/components/reassign-collector-modal';

const meta: Meta<typeof ReassignCollectorModal> = {
  title: 'Shared/ReassignCollectorModal',
  component: ReassignCollectorModal,
};

export default meta;

export const SelectNode: StoryObj<typeof ReassignCollectorModal> = {
  render: function Demo() {
    const [open, setOpen] = useState(false);
    const [node, setNode] = useState('');
    return (
      <>
        <Button onClick={() => setOpen(true)}>更换采集节点</Button>
        <output>{node}</output>
        <ReassignCollectorModal
          open={open}
          title="更换采集节点"
          placeholder="选择采集节点"
          confirmText="确认"
          cancelText="取消"
          onCancel={() => setOpen(false)}
          onConfirm={async (id) => {
            setNode(id);
            setOpen(false);
          }}
        />
      </>
    );
  },
};
