'use client';

import type { RumViewMom } from '@/app/rum/api';
import Sparkline from '@/app/apm/components/home/sparkline';

export default function MomCell({ mom }: { mom: RumViewMom }) {
  const spark = mom.spark || [];
  if (spark.length < 2 || spark.every((value) => value <= 0)) {
    return <span className="text-[var(--color-text-3)]">—</span>;
  }
  const delta = spark[spark.length - 1] - spark[0];
  const text = delta > 0 ? `+${delta}` : String(delta);
  return (
    <div className="flex items-center gap-1">
      <Sparkline data={spark} width={56} height={14} color="var(--color-text-3)" fit="fixed" kind="area" />
      <span className="font-mono text-[11px] tabular-nums text-[var(--color-text-2)]">{text}</span>
    </div>
  );
}
