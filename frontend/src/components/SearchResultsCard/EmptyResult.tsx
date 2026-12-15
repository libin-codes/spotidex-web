import { SearchX } from "lucide-react";

type EmptyResultProps = {
  message: string;
};

export function EmptyResult({ message }: EmptyResultProps) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-2.5 p-8 text-center">
      <span className="inline-flex size-12 items-center justify-center rounded-full bg-secondary text-muted-foreground ring-1 ring-inset ring-border">
        <SearchX className="size-5" strokeWidth={1.9} aria-hidden="true" />
      </span>
      <p className="text-[15px] font-semibold text-foreground">{message}</p>
      <p className="text-[13.5px] text-muted-foreground">
        Try another keyword or paste a direct Spotify link below.
      </p>
    </div>
  );
}
