import { AnimatePresence, motion } from "motion/react";

type AmbientBackdropProps = {
  coverUrl?: string | null;
};

export function AmbientBackdrop({ coverUrl }: AmbientBackdropProps) {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 overflow-clip select-none [contain:strict]"
    >
      {/* Subtle atmospheric mineral-emerald light pools for resting Liquid Glass refraction */}
      <div className="lg-backdrop-mesh absolute inset-0" />

      {/* Live artwork color refraction layer with smooth optical bloom crossfade */}
      <AnimatePresence>
        {coverUrl && (
          <motion.div
            key={coverUrl}
            initial={{ opacity: 0, scale: 1.18 }}
            animate={{ opacity: 1, scale: 1.28 }}
            exit={{ opacity: 0, scale: 1.2 }}
            transition={{ duration: 0.75, ease: [0.22, 1, 0.36, 1] }}
            className="absolute inset-0"
          >
            <img
              src={coverUrl}
              alt=""
              decoding="async"
              className="h-full w-full object-cover opacity-[0.26] blur-[84px] saturate-[1.85] dark:opacity-[0.34] dark:saturate-[1.9]"
            />
          </motion.div>
        )}
      </AnimatePresence>

      {/* Calibrated optical veil preserving WCAG contrast over vibrant artwork */}
      <motion.div
        animate={{ opacity: coverUrl ? 1 : 0 }}
        transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
        className="absolute inset-0 bg-background/35 dark:bg-background/52"
      />
    </div>
  );
}
