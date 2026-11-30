import React from 'react';
import { Loader2 } from 'lucide-react';

interface ProgressBannerProps {
  title: string;
  percent: number;
  processed: number;
  total: number;
  currentItem?: string;
  accentClass?: string;
}

export const ProgressBanner: React.FC<ProgressBannerProps> = ({
  title,
  percent,
  processed,
  total,
  currentItem,
  accentClass = 'bg-serato-cyan',
}) => {
  const clamped = Math.min(100, Math.max(0, Math.round(percent)));
  return (
    <div className="p-3 bg-slate-900/90 border border-slate-800 rounded-xl space-y-1.5 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 font-semibold text-slate-200 truncate">
          <Loader2 className="w-3.5 h-3.5 animate-spin text-serato-cyan shrink-0" />
          <span className="truncate">{title}</span>
        </span>
        <span className="font-mono text-[11px] text-slate-300 shrink-0">
          {clamped}% ({processed.toLocaleString()}/{total.toLocaleString()})
        </span>
      </div>
      <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
        <div
          className={`h-full transition-all duration-200 ${accentClass}`}
          style={{ width: `${Math.max(2, clamped)}%` }}
        />
      </div>
      {currentItem && (
        <div className="text-[11px] text-slate-400 font-mono truncate">
          {currentItem}
        </div>
      )}
    </div>
  );
};
