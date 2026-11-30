import type { ReactNode } from "react";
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
  return (
    <details
      className="money-more-filters"
      onToggle={(event) => {
        if (event.currentTarget.open) onOpen?.();
      }}
    >
      <summary>More filters{activeCount > 0 && ` · ${activeCount} active`}</summary>
      <div className="money-filter-details">{children}</div>
    </details>
  );
}
