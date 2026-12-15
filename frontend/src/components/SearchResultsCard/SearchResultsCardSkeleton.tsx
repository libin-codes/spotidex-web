import { Skeleton } from "@/components/ui/skeleton";

export function SearchResultsCardSkeleton() {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex shrink-0 flex-col gap-2.5">
        <div className="flex items-center justify-between px-1.5">
          <Skeleton className="h-6 w-40 rounded-lg" />
          <Skeleton className="h-5 w-16 rounded-full" />
        </div>
        <div className="lg-segmented-track h-[52px] w-full rounded-full p-1">
          <Skeleton className="h-11 w-1/3 rounded-full" />
        </div>
      </div>

      <div className="lg-surface min-h-0 flex-1 overflow-hidden">
        {Array.from({ length: 7 }).map((_, index) => (
          <div
            key={index}
            className="flex min-h-[68px] items-center gap-3 p-3"
          >
            <Skeleton className="size-11 shrink-0 rounded-[12px]" />
            <div className="flex-1 space-y-1.5">
              <Skeleton className="h-4 w-3/5 rounded-md" />
              <Skeleton className="h-3.5 w-2/5 rounded-md" />
            </div>
            <Skeleton className="h-3.5 w-9 shrink-0 rounded-md" />
          </div>
        ))}
      </div>
    </div>
  );
}
