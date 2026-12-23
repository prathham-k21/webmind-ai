interface StatusBadgeProps {
  status: string;
}

const STATUS_META: Record<string, { label: string; classes: string }> = {
  pending: {
    label: "Pending",
    classes: "border-slate-700 bg-slate-800/80 text-slate-300",
  },
  registered: {
    label: "Pending",
    classes: "border-slate-700 bg-slate-800/80 text-slate-300",
  },
  queued: {
    label: "Queued",
    classes: "border-amber-500/30 bg-amber-950/40 text-amber-200",
  },
  crawling: {
    label: "Crawling",
    classes: "border-indigo-500/40 bg-indigo-950/50 text-indigo-200",
  },
  processing: {
    label: "Processing",
    classes: "border-sky-500/40 bg-sky-950/50 text-sky-200",
  },
  indexing: {
    label: "Processing",
    classes: "border-sky-500/40 bg-sky-950/50 text-sky-200",
  },
  completed: {
    label: "Completed",
    classes: "border-emerald-500/40 bg-emerald-950/40 text-emerald-200",
  },
  indexed: {
    label: "Completed",
    classes: "border-emerald-500/40 bg-emerald-950/40 text-emerald-200",
  },
  failed: {
    label: "Failed",
    classes: "border-rose-500/40 bg-rose-950/40 text-rose-200",
  },
  cancelled: {
    label: "Cancelled",
    classes: "border-amber-600/40 bg-amber-950/30 text-amber-300",
  },
};

export function formatStatusLabel(status: string): string {
  const normalized = status.trim().toLowerCase();
  return STATUS_META[normalized]?.label ?? status;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const normalized = status.trim().toLowerCase();
  const meta = STATUS_META[normalized] ?? {
    label: status,
    classes: "border-slate-700 bg-slate-800/70 text-slate-300",
  };

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${meta.classes}`}
    >
      {meta.label}
    </span>
  );
}
