import React from 'react';
import { AlertOutlined } from '@ant-design/icons';
import { levelTagColorVars } from '@/app/alarm/utils/levelTagColor';
import styles from './index.module.scss';

interface EventLevelTagProps {
  label: React.ReactNode;
  color?: string;
  withIcon?: boolean;
  icon?: React.ReactNode;
  compact?: boolean;
}

const EventLevelTag: React.FC<EventLevelTagProps> = ({
  label,
  color,
  withIcon = true,
  icon,
  compact = false,
}) => {
  const palette = levelTagColorVars(color);
  const mark = icon ?? (withIcon ? <AlertOutlined /> : null);

  return (
    <span
      className={`${styles.tag} ${compact ? styles.compact : ''}`}
      style={{
        ['--level-foreground' as string]: palette.foreground,
        ['--level-background' as string]: palette.background,
      }}
    >
      {mark ? <span className={styles.icon}>{mark}</span> : null}
      <span className={styles.label}>{label}</span>
    </span>
  );
};

export default EventLevelTag;