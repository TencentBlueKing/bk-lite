import UserAvatar from '@/components/user-avatar';

/** 表格里的人员。空间够就全部展开，空值与共享表格一致。 */
export function UserNames({ names }: { names: string[] }) {
  const list = names.filter(Boolean);
  if (!list.length) return '--';
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {list.map(name => <UserAvatar key={name} userName={name} size="small" className="shrink-0" />)}
    </div>
  );
}
