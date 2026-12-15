import { AlertCircle, RotateCcw } from "lucide-react";

type ResourceErrorCardProps = {
  title: string;
  description: string;
  onRetry: () => void;
  onHome?: () => void;
};

export function ResourceErrorCard({
  title,
  description,
  onRetry,
  onHome,
}: ResourceErrorCardProps) {
  return (
    <div className="my-auto mx-auto w-full max-w-[420px]">
      <div className="lg-surface flex flex-col items-center gap-3 p-6 text-center">
        <span className="inline-flex size-12 items-center justify-center rounded-full bg-destructive-soft text-destructive">
          <AlertCircle className="size-6" aria-hidden="true" />
        </span>
        <div>
          <h2 className="text-[18px] font-bold tracking-[-0.02em] text-foreground">
            {title}
          </h2>
          <p className="mt-1 text-[14px] text-muted-foreground">
            {description}
          </p>
        </div>
        <div className="mt-2 flex w-full gap-2.5">
          <button
            type="button"
            onClick={onRetry}
            className="lg-emerald-btn lg-press inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-full text-[14.5px] font-semibold cursor-pointer"
          >
            <RotateCcw className="size-4" aria-hidden="true" />
            Try again
          </button>
          {onHome && (
            <button
              type="button"
              onClick={onHome}
              className="lg-glass lg-press inline-flex h-11 flex-1 items-center justify-center rounded-full text-[14.5px] font-semibold text-foreground hover:bg-(--glass-chrome-hover) cursor-pointer"
            >
              <span className="relative z-10">Home</span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
