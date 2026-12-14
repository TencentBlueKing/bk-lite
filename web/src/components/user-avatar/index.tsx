import { FC, useEffect, useState } from 'react';
import type { CSSProperties } from 'react';
import styles from './index.module.scss';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import { userAvatarInitial, userAvatarTone, userAvatarToneKey } from './tone';

interface UserAvatarProps {
  userName: string;
  /** 稳定配色键。同一 ID 在各页颜色一致。缺省时用名称。 */
  userId?: string | number;
  avatarUrl?: string;
  className?: string;
  /** 表格人员头像固定 22px，此参数只保留给已有调用。 */
  size?: 'small' | 'default';
  /** 名称本身可点时使用，例如用户名打开详情。头像不响应这次点击。 */
  onNameClick?: () => void;
}

const UserAvatar: FC<UserAvatarProps> = ({
  userName,
  userId,
  avatarUrl,
  className = '',
  onNameClick,
}) => {
  const [photoFailed, setPhotoFailed] = useState(false);

  useEffect(() => {
    setPhotoFailed(false);
  }, [avatarUrl]);

  if (!userName) return null;

  const tone = userAvatarTone(userAvatarToneKey(userId, userName));
  const showPhoto = Boolean(avatarUrl) && !photoFailed;
  const circleStyle = {
    '--user-avatar-bg': tone.lightBg,
    '--user-avatar-fg': tone.lightText,
    '--user-avatar-bg-dark': tone.darkBg,
    '--user-avatar-fg-dark': tone.darkText,
  } as CSSProperties;
  const name = (
    <EllipsisWithTooltip text={userName} className={styles['member-name']} />
  );

  return (
    <div className={`${styles['user-avatar-wrapper']} ${className}`.trim()}>
      <span className={styles['member-circle']} style={circleStyle} aria-hidden="true">
        {showPhoto ? (
          <img
            src={avatarUrl}
            alt=""
            className={styles.photo}
            onError={() => setPhotoFailed(true)}
          />
        ) : (
          userAvatarInitial(userName)
        )}
      </span>
      {onNameClick ? (
        <div
          className={styles['name-action']}
          role="button"
          tabIndex={0}
          onClick={onNameClick}
          onKeyDown={(event) => {
            if (event.key === 'Enter') onNameClick();
          }}
        >
          {name}
        </div>
      ) : (
        name
      )}
    </div>
  );
};

export default UserAvatar;

export type { UserAvatarProps };
