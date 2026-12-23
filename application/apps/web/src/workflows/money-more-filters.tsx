import { useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

export function MoneyMoreFilters({
  fields,
  children,
  onOpen,
  open: controlledOpen,
  onOpenChange,
}: {
  fields: readonly string[];
  children: ReactNode;
  onOpen?: () => void;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const [params] = useSearchParams();
  const activeCount = fields.filter((key) => params.get(key)).length;
  const [uncontrolledOpen, setUncontrolledOpen] = useState(activeCount > 0);
  const open = controlledOpen ?? uncontrolledOpen;
  return (
    <details
      className="money-more-filters"
      open={open}
      onToggle={(event) => {
        const nextOpen = event.currentTarget.open;
        if (controlledOpen === undefined) setUncontrolledOpen(nextOpen);
        onOpenChange?.(nextOpen);
        if (nextOpen) onOpen?.();
      }}
    >
      <summary>More filters{activeCount > 0 && ` · ${activeCount} active`}</summary>
      <div className="money-filter-details">{children}</div>
    </details>
  );
}
