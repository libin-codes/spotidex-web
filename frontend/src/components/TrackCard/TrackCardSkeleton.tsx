import { Skeleton } from "@/components/ui/skeleton";

export function TrackCardSkeleton() {
  return (
    <div className="flex min-h-0 flex-1 flex-col items-center justify-center py-2">
      <div className="lg-surface w-full max-w-[420px] rounded-[28px] p-3.5">
        <Skeleton className="aspect-square w-full rounded-[14px]" />
        <div className="mt-4 space-y-2.5 px-0.5">
          <Skeleton className="h-6 w-3/4 rounded-lg" />
          <Skeleton className="h-4 w-1/2 rounded-lg" />
          <Skeleton className="h-4 w-2/3 rounded-lg" />
        </div>
        <div className="mt-5">
          <Skeleton className="h-12 w-full rounded-full" />
        </div>
      </div>
    </div>
  );
}
