'use client';

import React from 'react';
import { Tooltip } from 'antd';
import { ATTR_TYPE_LIST } from '@/app/cmdb/constants/asset';

type Translate = (key: string) => string;

interface AttrFieldHintProps {
  name: string;
  attrType: string;
  userPrompt?: string | null;
  showType?: boolean;
  placement?: 'topLeft' | 'bottomLeft';
  t?: Translate;
}

function attrTypeLabel(attrType: string, t?: Translate) {
  const key = ATTR_TYPE_LIST.find((item) => item.id === attrType)?.name;
  if (!key) return attrType;
  return t ? t(key) : key;
}

function visibleUserPrompt(userPrompt?: string | null) {
  const text = userPrompt ?? '';
  return text.trim() ? text : '';
}

const AttrFieldHint: React.FC<AttrFieldHintProps> = ({
  name,
  attrType,
  userPrompt,
  showType = false,
  placement = 'topLeft',
  t,
}) => {
  const prompt = visibleUserPrompt(userPrompt);
  if (!showType && !prompt) {
    return <span>{name}</span>;
  }
  return (
    <Tooltip
      placement={placement}
      mouseEnterDelay={0.15}
      title={(
        <div className="max-w-[220px] text-xs leading-5">
          {showType ? <div className="opacity-80">{attrTypeLabel(attrType, t)}</div> : null}
          {prompt ? <div className={showType ? 'mt-1 whitespace-pre-wrap' : 'whitespace-pre-wrap'}>{prompt}</div> : null}
        </div>
      )}
    >
      <span className="cursor-help border-b border-dotted border-[var(--color-text-4)]">
        {name}
      </span>
    </Tooltip>
  );
};

export default AttrFieldHint;
