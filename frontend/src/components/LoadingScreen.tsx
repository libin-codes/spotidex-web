import { Loader2 } from "lucide-react";

export default function LoadingScreen() {
  return (
    <div className="flex h-full w-full items-center justify-center">
      <Loader2
        data-slot="spinner"
        aria-label="Loading"
        className="size-7 animate-spin text-primary"
      />
    </div>
  );
}
