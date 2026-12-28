'use client';

import React, { useEffect } from 'react';
import { Form, Input, type FormInstance } from 'antd';
import GroupTreeSelect from '@/components/group-tree-select';
import { useUserInfoContext } from '@/context/userInfo';
import { required } from '@/utils/formRules';
import { useTranslation } from '@/utils/i18n';

interface OrganizationFormProps {
  form: FormInstance;
  formType: 'skill' | 'studio';
  initialValues?: { team?: number[]; usage_team?: (number | string)[]; skill_type?: number };
  visible: boolean;
}

const DEFAULT_SKILL_TYPE = 1;
const DEFAULT_BOT_TYPE = 3;
const numericIds = (ids: unknown[]) => ids.map(Number).filter(id => !Number.isNaN(id));

export default function OrganizationForm({ form, formType, initialValues, visible }: OrganizationFormProps) {
  const { t } = useTranslation();
  const { selectedGroup } = useUserInfoContext();
  const manageTeam: number[] = Form.useWatch('team', form) || [];
  const isSkill = formType === 'skill';

  useEffect(() => {
    if (!visible) return;
    // 弹窗复用同一表单实例，先清空上一次未保存的编辑。
    form.resetFields();
    if (!initialValues) {
      form.setFieldsValue(isSkill ? { skill_type: DEFAULT_SKILL_TYPE } : { bot_type: DEFAULT_BOT_TYPE });
    } else if (isSkill) {
      const usage = initialValues.usage_team;
      form.setFieldsValue({
        ...initialValues,
        skill_type: initialValues.skill_type ?? DEFAULT_SKILL_TYPE,
        usage_team: Array.isArray(usage) && usage.length ? usage : (initialValues.team ?? []),
      });
    } else {
      form.setFieldsValue({
        ...initialValues,
        usage_team: initialValues.usage_team ?? initialValues.team ?? [],
      });
    }
  }, [form, initialValues, visible, isSkill]);

  // 管理组织自动并入使用组织并锁定。只有技能需要把组织 ID 转为数字。
  useEffect(() => {
    if (!visible) return;
    const usage = form.getFieldValue('usage_team') || [];
    const current = isSkill ? numericIds(usage) : usage;
    const manage = isSkill ? numericIds(manageTeam) : manageTeam;
    const merged = Array.from(new Set([...manage, ...current]));
    if (JSON.stringify(merged) !== JSON.stringify(current)) {
      form.setFieldsValue({ usage_team: merged });
    }
  }, [JSON.stringify(manageTeam), visible, isSkill, form]);

  const name = t(`${formType}.form.name`);
  const introduction = t(`${formType}.form.introduction`);
  const manageGroup = t(`${formType}.form.manageGroup`);
  const usageGroup = t(`${formType}.form.usageGroup`);
  const input = t('common.inputMsg');
  const select = t('common.selectMsg');

  return (
    <Form form={form} layout="vertical" name={`${formType}_form`}>
      <Form.Item name={isSkill ? 'skill_type' : 'bot_type'} initialValue={isSkill ? DEFAULT_SKILL_TYPE : DEFAULT_BOT_TYPE} hidden>
        <Input type="hidden" />
      </Form.Item>
      <Form.Item name="name" label={name} rules={required(`${input}${name}!`)}>
        <Input placeholder={`${input}${name}`} />
      </Form.Item>
      <Form.Item
        name="team"
        label={manageGroup}
        rules={required(`${select}${manageGroup}`)}
        initialValue={selectedGroup ? [selectedGroup.id] : []}
      >
        <GroupTreeSelect placeholder={`${select}${manageGroup}`} />
      </Form.Item>
      <Form.Item
        name="usage_team"
        label={usageGroup}
        tooltip={t(`${formType}.form.usageGroupTip`)}
        rules={required(`${select}${usageGroup}`)}
        initialValue={selectedGroup ? [selectedGroup.id] : []}
      >
        <GroupTreeSelect placeholder={`${select}${usageGroup}`} lockedValues={manageTeam} />
      </Form.Item>
      <Form.Item name="introduction" label={introduction} rules={required(`${input}${introduction}!`)}>
        <Input.TextArea rows={4} placeholder={`${input}${introduction}`} />
      </Form.Item>
    </Form>
  );
}
