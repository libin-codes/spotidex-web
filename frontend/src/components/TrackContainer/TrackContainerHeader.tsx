import { formatDuration } from "@/lib/utils";

type TrackContainerHeaderProps = {
  cover_url: string;
  title: string;
  subtitle: string;
  totalTracks: number;
  durationSeconds?: number;
  kindLabel?: "Playlist" | "Album";
};

export default function TrackContainerHeader({
  cover_url,
  title,
  subtitle,
  totalTracks,
  durationSeconds,
  kindLabel,
}: TrackContainerHeaderProps) {
  const songLabel = `${totalTracks} ${totalTracks === 1 ? "song" : "songs"}`;
  const durationLabel =
    durationSeconds && durationSeconds > 0
      ? formatDuration(durationSeconds)
      : null;

  return (
    <section className="lg-surface flex shrink-0 items-center gap-3.5 p-3">
      <img
        src={cover_url}
        alt={`${title} cover artwork`}
        className="size-[68px] shrink-0 rounded-[12px] bg-secondary object-cover shadow-[0_8px_20px_-6px_rgba(8,22,15,0.28)] ring-1 ring-black/6 dark:ring-white/12"
      />

      <div className="min-w-0 flex-1">
        <h2 className="line-clamp-2 text-[20px] font-extrabold tracking-[-0.025em] leading-[1.16] text-foreground">
          {title}
        </h2>
        <p className="mt-1 truncate text-[14px] font-medium text-muted-foreground">
          {subtitle}
        </p>
        <p className="tabular mt-0.5 flex flex-wrap items-center gap-1.5 text-[13px] text-muted-foreground">
          {kindLabel && (
            <>
              <span className="font-semibold text-foreground/85">
                {kindLabel}
              </span>
              <span aria-hidden="true">·</span>
            </>
          )}
          <span className="font-semibold text-primary-soft-foreground">
            {songLabel}
          </span>
          {durationLabel && (
            <>
              <span aria-hidden="true">·</span>
              <span>{durationLabel}</span>
            </>
          )}
        </p>
      </div>
    </section>
  );
}
