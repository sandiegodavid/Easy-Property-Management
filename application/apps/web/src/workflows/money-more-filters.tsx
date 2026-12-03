import { useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

export function MoneyMoreFilters({
  fields,
  children,
  onOpen,
}: {
  fields: readonly string[];
  children: ReactNode;
  onOpen?: () => void;
}) {
  const [params] = useSearchParams();
  const activeCount = fields.filter((key) => params.get(key)).length;
  const [open, setOpen] = useState(activeCount > 0);
  return (
    <details
      className="money-more-filters"
      open={open}
      onToggle={(event) => {
        const nextOpen = event.currentTarget.open;
        setOpen(nextOpen);
        if (nextOpen) onOpen?.();
      }}
    >
      <summary>More filters{activeCount > 0 && ` · ${activeCount} active`}</summary>
      <div className="money-filter-details">{children}</div>
    </details>
  );
}
