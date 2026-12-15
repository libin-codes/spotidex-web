export function EmptyOutline() {
  return (
    <div className="flex h-full flex-col items-center justify-center px-2 py-8 text-center md:py-0">
      <h1 className="max-w-[16ch] text-[34px] sm:text-[42px] font-bold tracking-[-0.035em] leading-[1.06] text-balance text-foreground">
        Save Spotify offline.
      </h1>
      <p className="mt-3 max-w-[38ch] text-[15.5px] leading-[1.48] text-balance text-muted-foreground">
        Search or paste a Spotify link to download tagged MP3s and ZIPs.
      </p>
    </div>
  );
}
