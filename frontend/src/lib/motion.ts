import { useCallback, useRef } from "react";
import type { Transition, Variants } from "motion/react";

/**
 * Apple iOS 26 Liquid Glass motion tokens.
 * Critically damped fluid curves (zero bouncy overshoot) tuned for Operate mode.
 * Never sets CSS `filter` on containers so child `backdrop-filter` glass layers
 * continuously refract AmbientBackdrop without creating a Backdrop Root.
 */
export const LIQUID_FLUID: Transition = {
  type: "spring",
  stiffness: 420,
  damping: 36,
  mass: 0.86,
};

export const LIQUID_TAB_SLIDE: Transition = {
  type: "spring",
  stiffness: 440,
  damping: 36,
  mass: 0.82,
};

export const LIQUID_SNAPPY: Transition = {
  type: "spring",
  stiffness: 520,
  damping: 38,
  mass: 0.7,
};

export const LIQUID_EXIT: Transition = {
  duration: 0.16,
  ease: [0.32, 0.72, 0, 1],
};

export const LIQUID_SHEET_VARIANTS: Variants = {
  initial: {
    opacity: 0,
    y: 10,
    scale: 0.988,
  },
  animate: {
    opacity: 1,
    y: 0,
    scale: 1,
    transition: {
      opacity: { duration: 0.22, ease: [0.22, 1, 0.36, 1] },
      y: LIQUID_FLUID,
      scale: LIQUID_FLUID,
    },
  },
  exit: {
    opacity: 0,
    y: -6,
    scale: 0.992,
    transition: LIQUID_EXIT,
  },
};

export const LIQUID_PILL_SWAP: Variants = {
  initial: {
    opacity: 0,
    scale: 0.92,
  },
  animate: {
    opacity: 1,
    scale: 1,
    transition: {
      opacity: { duration: 0.18, ease: [0.22, 1, 0.36, 1] },
      scale: LIQUID_SNAPPY,
    },
  },
  exit: {
    opacity: 0,
    scale: 0.92,
    transition: { duration: 0.14, ease: [0.32, 0.72, 0, 1] },
  },
};

/**
 * Lightweight GPU-only pointer catchlight tracker for curved Liquid Glass surfaces.
 * Updates CSS custom properties (--gx, --gy, --glare-opacity) without React re-renders.
 */
export function useLiquidPointer<T extends HTMLElement>() {
  const rafRef = useRef<number | null>(null);

  const onPointerMove = useCallback((e: React.PointerEvent<T>) => {
    if (e.pointerType === "touch") return;
    const el = e.currentTarget;
    const clientX = e.clientX;
    const clientY = e.clientY;

    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
    }

    rafRef.current = requestAnimationFrame(() => {
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) return;
      const x = ((clientX - rect.left) / rect.width) * 100;
      const y = ((clientY - rect.top) / rect.height) * 100;
      el.style.setProperty("--gx", `${x.toFixed(1)}%`);
      el.style.setProperty("--gy", `${y.toFixed(1)}%`);
      el.style.setProperty("--glare-opacity", "1");
    });
  }, []);

  const onPointerLeave = useCallback((e: React.PointerEvent<T>) => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    e.currentTarget.style.setProperty("--glare-opacity", "0");
  }, []);

  return { onPointerMove, onPointerLeave };
}
