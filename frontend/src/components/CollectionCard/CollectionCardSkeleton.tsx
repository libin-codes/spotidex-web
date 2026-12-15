import { Skeleton } from "@/components/ui/skeleton";

export function CollectionCardSkeleton() {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="lg-surface flex shrink-0 items-center gap-3.5 p-3">
        <Skeleton className="size-[68px] shrink-0 rounded-[12px]" />
        <div className="flex-1 space-y-2">
          <Skeleton className="h-5 w-3/4 rounded-lg" />
          <Skeleton className="h-4 w-1/2 rounded-lg" />
          <Skeleton className="h-3.5 w-1/3 rounded-lg" />
        </div>
      </div>

      <div className="lg-surface flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className="flex items-center justify-between border-b border-separator px-3 py-3">
          <Skeleton className="h-4 w-24 rounded-md" />
          <Skeleton className="h-5 w-16 rounded-full" />
        </div>
        <div className="flex-1 space-y-0 overflow-hidden">
          {Array.from({ length: 6 }).map((_, index) => (
            <div
              key={index}
              className="flex min-h-[68px] items-center gap-3 p-3"
            >
              <Skeleton className="size-[22px] shrink-0 rounded-full" />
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

      <Skeleton className="h-12 w-full shrink-0 rounded-full" />
    </div>
  );
}
