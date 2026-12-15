import { useState } from "react";

export function useTrackSelection(ids: string[]) {
  const uniqueIds = Array.from(new Set(ids));

  const [selectedIds, setSelectedIds] = useState(
    () => new Set(uniqueIds),
  );

  function toggle(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);

      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }

      return next;
    });
  }

  function toggleAll() {
    setSelectedIds((prev) => {
      const next =
        prev.size === uniqueIds.length ? new Set<string>() : new Set(uniqueIds);

      return next;
    });
  }

  return {
    selectedIds,
    selectedCount: selectedIds.size,
    isAllSelected: uniqueIds.length > 0 && selectedIds.size === uniqueIds.length,
    toggle,
    toggleAll,
  };
}
