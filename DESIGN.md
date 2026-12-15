---
name: Spotidex Web
description: An Apple iOS 26 Liquid Glass pocket music utility uniting optical refractive chrome, live album-artwork backdrops, concentric geometry, and calibrated dual-mode Spotify emeralds.
colors:
  forest-emerald: "#127a3b"
  emerald-glass-top: "#137a3a"
  emerald-glass-bottom: "#0d612d"
  luminous-emerald: "#1ed760"
  emerald-vivid: "#22e568"
  emerald-glass-dark-top: "#2be46d"
  emerald-glass-dark-bottom: "#1ac756"
  obsidian-emerald-ink: "#05160b"
  emerald-mist-soft: "rgba(18, 122, 59, 0.11)"
  pine-deep: "#0b5d2b"
  emerald-veil-dark: "rgba(30, 215, 96, 0.16)"
  mint-glow: "#6cf09c"
  emerald-success: "#117036"
  emerald-success-soft: "rgba(18, 122, 59, 0.12)"
  leaf-success-dark: "#56eb8d"
  leaf-success-soft-dark: "rgba(74, 222, 128, 0.16)"
  amber-queue: "#854d0e"
  amber-queue-soft: "rgba(217, 119, 6, 0.13)"
  amber-luminous: "#fbc74d"
  amber-luminous-soft: "rgba(251, 199, 77, 0.16)"
  crimson-alert: "#b91c1c"
  crimson-alert-soft: "rgba(220, 38, 38, 0.11)"
  coral-alert: "#ff7a7a"
  coral-alert-soft: "rgba(255, 107, 107, 0.16)"
  porcelain-mist: "#ebf1f3"
  mineral-ink: "#0b1310"
  glass-sheet-light: "rgba(255, 255, 255, 0.72)"
  glass-chrome-light: "rgba(255, 255, 255, 0.5)"
  glass-dock-light: "rgba(255, 255, 255, 0.58)"
  glass-track-light: "rgba(255, 255, 255, 0.46)"
  glass-thumb-light: "rgba(255, 255, 255, 0.88)"
  mineral-well-light: "rgba(11, 28, 20, 0.06)"
  moss-slate: "#3f5248"
  pure-white: "#ffffff"
  obsidian-ground: "#070b0a"
  mist-ink: "#f2f8f4"
  glass-sheet-dark: "rgba(22, 30, 26, 0.66)"
  glass-chrome-dark: "rgba(30, 42, 36, 0.5)"
  glass-dock-dark: "rgba(26, 36, 31, 0.58)"
  glass-track-dark: "rgba(20, 28, 24, 0.62)"
  glass-thumb-dark: "rgba(255, 255, 255, 0.16)"
  obsidian-well-dark: "rgba(255, 255, 255, 0.075)"
  sage-silver: "#a3b7ac"
  capsule-obsidian: "rgba(14, 21, 18, 0.8)"
  capsule-forest-dark: "rgba(26, 36, 31, 0.78)"
  capsule-mist: "#f5fbf7"
  capsule-sage: "#b4c8bc"
  hairline-light: "rgba(14, 36, 26, 0.09)"
  hairline-dark: "rgba(255, 255, 255, 0.1)"
typography:
  display:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Display\", \"SF Pro Text\", \"Figtree\", system-ui, sans-serif"
    fontSize: "2.625rem"
    fontWeight: 700
    lineHeight: 1.06
    letterSpacing: "-0.035em"
  headline:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Display\", \"SF Pro Text\", \"Figtree\", system-ui, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 800
    lineHeight: 1.18
    letterSpacing: "-0.025em"
  title:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"SF Pro Display\", \"Figtree\", system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.015em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"SF Pro Display\", \"Figtree\", system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.48
    letterSpacing: "0em"
  label:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"SF Pro Display\", \"Figtree\", system-ui, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 500
    lineHeight: 1.35
    letterSpacing: "0em"
    fontFeature: "\"tnum\" 1"
  badge:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"SF Pro Display\", \"Figtree\", system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "0em"
    fontFeature: "\"tnum\" 1"
rounded:
  sm: "8px"
  thumb: "12px"
  artwork: "14px"
  lg: "16px"
  xl: "20px"
  sheet: "24px"
  card-hero: "28px"
  pill: "9999px"
spacing:
  hairline-pad: "2px"
  xs: "4px"
  dock-inset: "6px"
  sm: "8px"
  md: "12px"
  card-pad: "14px"
  base: "16px"
  lg: "20px"
  xl: "24px"
  divider-inset: "68px"
  divider-inset-wide: "102px"
components:
  button-download:
    backgroundColor: "{colors.emerald-glass-top}"
    textColor: "{colors.pure-white}"
    typography: "{typography.title}"
    rounded: "{rounded.pill}"
    padding: "0 20px"
    height: "48px"
  button-download-dark:
    backgroundColor: "{colors.emerald-glass-dark-top}"
    textColor: "{colors.obsidian-emerald-ink}"
  button-download-active:
    backgroundColor: "{colors.capsule-obsidian}"
    textColor: "{colors.capsule-mist}"
  button-download-completed:
    backgroundColor: "{colors.emerald-success-soft}"
    textColor: "{colors.emerald-success}"
  button-download-failed:
    backgroundColor: "{colors.crimson-alert-soft}"
    textColor: "{colors.crimson-alert}"
  button-download-disabled:
    backgroundColor: "{colors.glass-chrome-light}"
    textColor: "{colors.moss-slate}"
  capsule-header-brand:
    backgroundColor: "{colors.glass-chrome-light}"
    textColor: "{colors.mineral-ink}"
    rounded: "{rounded.pill}"
    padding: "0 16px 0 8px"
    height: "48px"
  capsule-header-back:
    backgroundColor: "{colors.glass-chrome-light}"
    textColor: "{colors.mineral-ink}"
    typography: "{typography.title}"
    rounded: "{rounded.pill}"
    padding: "0 16px 0 12px"
    height: "48px"
  capsule-header-utility:
    backgroundColor: "{colors.glass-chrome-light}"
    textColor: "{colors.moss-slate}"
    rounded: "{rounded.pill}"
    padding: "0 2px"
    height: "48px"
  button-header-utility-item:
    textColor: "{colors.moss-slate}"
    rounded: "{rounded.pill}"
    size: "44px"
  dock-search:
    backgroundColor: "{colors.glass-dock-light}"
    textColor: "{colors.mineral-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.pill}"
    padding: "0 6px 0 16px"
    height: "56px"
  dock-search-dark:
    backgroundColor: "{colors.glass-dock-dark}"
    textColor: "{colors.mist-ink}"
  dock-action-pill:
    backgroundColor: "{colors.emerald-glass-top}"
    textColor: "{colors.pure-white}"
    typography: "{typography.title}"
    rounded: "{rounded.pill}"
    padding: "0 16px"
    height: "44px"
  dock-action-pill-dark:
    backgroundColor: "{colors.emerald-glass-dark-top}"
    textColor: "{colors.obsidian-emerald-ink}"
  sheet-glass:
    backgroundColor: "{colors.glass-sheet-light}"
    textColor: "{colors.mineral-ink}"
    rounded: "{rounded.sheet}"
    padding: "12px"
  sheet-glass-dark:
    backgroundColor: "{colors.glass-sheet-dark}"
    textColor: "{colors.mist-ink}"
  card-track-hero:
    backgroundColor: "{colors.glass-sheet-light}"
    textColor: "{colors.mineral-ink}"
    rounded: "{rounded.card-hero}"
    padding: "14px"
  tabs-segmented-track:
    backgroundColor: "{colors.glass-track-light}"
    textColor: "{colors.moss-slate}"
    rounded: "{rounded.pill}"
    padding: "4px"
    height: "52px"
  tabs-segmented-track-dark:
    backgroundColor: "{colors.glass-track-dark}"
    textColor: "{colors.sage-silver}"
  tabs-segmented-thumb:
    backgroundColor: "{colors.glass-thumb-light}"
    textColor: "{colors.mineral-ink}"
    rounded: "{rounded.pill}"
    height: "44px"
  tabs-segmented-thumb-dark:
    backgroundColor: "{colors.glass-thumb-dark}"
    textColor: "{colors.mist-ink}"
  row-track:
    textColor: "{colors.mineral-ink}"
    typography: "{typography.title}"
    padding: "12px"
    height: "68px"
  capsule-live-activity:
    backgroundColor: "{colors.capsule-obsidian}"
    textColor: "{colors.capsule-mist}"
    rounded: "{rounded.sheet}"
    padding: "12px"
  capsule-live-activity-dark:
    backgroundColor: "{colors.capsule-forest-dark}"
    textColor: "{colors.capsule-mist}"
  chip-status-queued:
    backgroundColor: "{colors.amber-queue-soft}"
    textColor: "{colors.amber-queue}"
    typography: "{typography.badge}"
    rounded: "{rounded.pill}"
    padding: "4px 10px"
  chip-status-failed:
    backgroundColor: "{colors.crimson-alert-soft}"
    textColor: "{colors.crimson-alert}"
    typography: "{typography.badge}"
    rounded: "{rounded.pill}"
    padding: "4px 10px"
  chip-count-selection:
    backgroundColor: "{colors.emerald-mist-soft}"
    textColor: "{colors.pine-deep}"
    typography: "{typography.badge}"
    rounded: "{rounded.pill}"
    padding: "4px 10px"
---

# Design System: Spotidex Web

<!-- impeccable:design-map -->
Name: Spotidex Web
Colors: primary: forest-emerald #127a3b; secondary: emerald-success #117036; neutral: porcelain-mist #ebf1f3; primary: emerald-glass-top #137a3a; primary: emerald-glass-bottom #0d612d (+44 more in the sidecar)
Fonts: -apple-system (display, headline, title, body, label, badge)
Type sizes: display 2.625rem, headline 1.375rem, title 0.9375rem, body 1rem, label 0.8125rem, badge 0.75rem
Spacing: hairline-pad 2px, xs 4px, dock-inset 6px, sm 8px, md 12px, card-pad 14px, base 16px, lg 20px, xl 24px, divider-inset 68px, divider-inset-wide 102px
Radius: sm 8px, thumb 12px, artwork 14px, lg 16px, xl 20px, sheet 24px, card-hero 28px, pill 9999px
North Star: "The Luminous Pocket Glass"
Rules:
- The Calibrated Dual-Emerald Contrast Rule. Light mode pairs the calibrated optical emerald gradient (`#137a3a` to `#0d612d`, solid `#127a3b`) with Pure White ink (`#ffffff`, `>= 5.2:1`), while Dark mode elevates to the luminous emerald gradient (`#2be46d` to `#1ac756`, solid...
- The Tinted-Status Pairing Rule. Every download and batch state combines a translucent semantic tint (`--status-success-soft`, `--status-pending-soft`, `--destructive-soft`), a subtle `1px` inset ring, calibrated foreground ink, a Lucide icon, and an explicit text label or ta...
- (+8 more)
Elevation:
- Glass Surface Rim (--glass-surface-shadow): Light inset 0 1.25px 0 rgba(255, 255, 255, 0.92), inset 0 -1px 0 rgba(12, 32, 22, 0.045), 0 0 0 1px rgba(255, 255, 255, 0.62), 0 12px 32px -14px rgba(10, 26, 19, 0.12), 0 2px 8px -2px rgba(10, 26, 19, 0.05); Dark inset 0 1px 0 rgba...
- (+6 more)
Don't:
- Don't place white text on Luminous Emerald (`#1ed760`), Emerald Vivid (`#22e568`), or the Dark emerald gradient (`#2be46d` to `#1ac756`)—always use Obsidian Emerald Ink (`#05160b`).
- Don't apply CSS `filter` to ancestor containers or motion wrappers holding `backdrop-filter` glass layers, which creates a Backdrop Root and breaks live `AmbientBackdrop` refraction.
- Don't dim segmented tab result counts with reduced-opacity utility classes or break the `48px` matched height across header capsules.
- Don't add marketing cards, feature-bullet rows, eyebrow kickers, duplicate paste buttons, or UI controls for nonexistent backend features (audio previews, bitrate selectors, accounts, download history).
- Don't drop search or form input text below `16px` (`1rem`), omit `prefers-reduced-transparency` / `prefers-reduced-motion` fallbacks on new glass primitives, or convey queued, completed, or failed status by color alone.
- Don't run full-bleed `0px`-inset dividers beneath album thumbnails or bypass concentric radius math when nesting artwork inside glass cards.
Map: frontend/src/lib/motion.ts
Full: .impeccable/design-full.md (read a section when you need its detail)
