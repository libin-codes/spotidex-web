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

## Overview

**Creative North Star: "The Luminous Pocket Glass"**

Spotidex translates Apple iOS 26 Liquid Glass into a calm, one-handed browser music utility where floating curved optical capsules, a sliding segmented pill switcher, and a Spotlight-inspired search-and-paste dock refract live album artwork and soft mineral-emerald ambient light. Every pixel is tuned for immediate operation: a visitor opens the app onto a radically distilled canvas with one unmistakable action, glides through swipeable Spotify results, cherry-picks collection tracks, and watches real-time WebSocket progress until their tagged MP3 or ZIP saves.

This system replaces opaque grouped card stacks and explicitly refuses two web-utility failures: sketchy downloader clutter (promotional banners, fake bitrate selectors, ad chrome) and bloated AI-generated landing grids (feature-bullet cards, eyebrow kickers, redundant paste buttons). Instead, optical clarity does the framing—layered translucent materials separate floating controls from readable content sheets, concentric radii keep nested elements optically continuous, and calibrated emerald glass actions carry unmistakable contrast in both bright daylight and dark rooms.

Both Light (Mineral Porcelain Glass) and Dark (Obsidian Optical Glass) modes are first-class peers governed by `ThemeProvider` (defaulting to `prefers-color-scheme` with a persistent `spotidex-theme` toggle), alongside full Apple HIG fallbacks for `prefers-reduced-transparency` and `prefers-reduced-motion`.

**Key Characteristics:**
- Four-layer optical Liquid Glass hierarchy: drifting ambient artwork backdrop (`AmbientBackdrop` with `contain: strict`), high-legibility frosted content sheets (`.lg-surface`), curved specular floating chrome (`.lg-glass`, `.lg-dock`, `.lg-segmented-track`), and optical emerald or smoked-obsidian action capsules (`.lg-emerald-btn`, `.lg-capsule`).
- Strict concentric curvature (`innerRadius + padding === outerRadius`) across every glass sheet, hero track card, matched `48px` header capsule, `52px` segmented track, and `56px` search dock.
- Calibrated dual-mode Spotify-inspired emeralds (`#137a3a` to `#0d612d` with `#ffffff` in Light; `#2be46d` to `#1ac756` with `#05160b` in Dark) paired with full-opacity tabular numerals and icon-paired semantic status chips.
- Radically minimal idle centerpiece (`Save Spotify offline.` plus one quiet functional subtitle line) with zero feature-bullet cards, eyebrow labels, or duplicate paste controls.
- Critically damped `motion/react` spring choreography (`LIQUID_FLUID`, `LIQUID_TAB_SLIDE`, `LIQUID_SNAPPY`) that never sets CSS `filter` on parent wrappers so child `backdrop-filter` glass continuously refracts the backdrop.

## Colors

An adaptive optical palette pairing cool porcelain-mist and deep obsidian refractive grounds with dual-calibrated Spotify emeralds and translucent ring-bordered semantic tints across Light (`:root`) and Dark (`.dark`) themes.

### Primary
- **Forest Emerald** (`#127a3b`, `--primary` / `--ring` light): Solid Light-mode brand token for active circular checkboxes, back chevron, focus rings, row-fill liquid progress sweeps, and text caret; calibrated at `>= 5.2:1` contrast with Pure White (`#ffffff`).
- **Optical Emerald Light Gradient** (**Emerald Glass Top** `#137a3a` to **Emerald Glass Bottom** `#0d612d`, `--emerald-glass-bg` light): Vertical glass gradient backing `.lg-emerald-btn` (`DownloadButton`, search dock action pill, error retry CTAs) with Pure White (`#ffffff`) ink and bright top inner bevel.
- **Luminous Emerald** (`#1ed760`, `--primary` / `--ring` dark): Solid Dark-mode brand accent paired with Obsidian Emerald Ink (`#05160b`, `> 10.5:1` contrast) for checkboxes, focus rings, and active accents.
- **Optical Emerald Dark Gradient** (**Emerald Glass Dark Top** `#2be46d` to **Emerald Glass Dark Bottom** `#1ac756`, `--emerald-glass-bg` dark): Luminous Dark-mode `.lg-emerald-btn` fill paired exclusively with Obsidian Emerald Ink (`#05160b`).
- **Emerald Vivid** (`#22e568`, `--primary-vivid` both modes): High-luminance emerald reserved for dark Live Activity interiors—active progress bar, spinning loader, completion check, tabular percentage, and failed-state `Retry` pill (always paired with `#05160b` ink).
- **Obsidian Emerald Ink** (`#05160b`, `--primary-foreground` dark): Deep botanical-black ink used on Dark-mode optical emerald buttons and on the Live Activity `Retry` pill in both themes.
- **Emerald Mist Soft** (`rgba(18, 122, 59, 0.11)`, `--primary-soft` light) & **Emerald Veil Dark** (`rgba(30, 215, 96, 0.16)`, `--primary-soft` dark): Soft emerald glass wash for result count pills, selection badges, selected track rows (`40%`–`55%` alpha), active downloading rows (`65%` alpha), and text selections.
- **Pine Deep** (`#0b5d2b`, `--primary-soft-foreground` light) & **Mint Glow** (`#6cf09c`, `--primary-soft-foreground` dark): High-contrast foreground paired with `--primary-soft` for song counts, selection badges, and inline row download percent readouts.

### Secondary
- **Emerald Success** (`#117036`, `--status-success` light), **Emerald Success Soft** (`rgba(18, 122, 59, 0.12)`, `--status-success-soft` light), **Leaf Success Dark** (`#56eb8d`, `--status-success` dark), & **Leaf Success Soft Dark** (`rgba(74, 222, 128, 0.16)`, `--status-success-soft` dark): Completed MP3/ZIP button states, saved track check circles, batch header `Saved` count, and success toast icons.
- **Amber Queue** (`#854d0e`, `--status-pending` light), **Amber Queue Soft** (`rgba(217, 119, 6, 0.13)`, `--status-pending-soft` light), **Amber Luminous** (`#fbc74d`, `--status-pending` dark), & **Amber Luminous Soft** (`rgba(251, 199, 77, 0.16)`, `--status-pending-soft` dark): Queued track chips, active batch `Queued` counter, and warning toast icons.
- **Crimson Alert** (`#b91c1c`, `--destructive` light), **Crimson Alert Soft** (`rgba(220, 38, 38, 0.11)`, `--destructive-soft` light), **Coral Alert** (`#ff7a7a`, `--destructive` dark), & **Coral Alert Soft** (`rgba(255, 107, 107, 0.16)`, `--destructive-soft` dark): Failed track rows (`45%` alpha), failed `DownloadButton` retry state, error recovery badges, and error toast icons.

### Neutral
- **Porcelain Mist** (`#ebf1f3`, `--background` light) & **Obsidian Ground** (`#070b0a`, `--background` dark): Full-viewport atmospheric canvas, browser `theme-color`, and ambient contrast veil (`bg-background/35` light, `bg-background/52` dark over live artwork).
- **Mineral Ink** (`#0b1310`, `--foreground` light) & **Mist Ink** (`#f2f8f4`, `--foreground` dark): Primary headlines, track names, wordmark, and active segment labels.
- **Glass Sheet Light** (`rgba(255, 255, 255, 0.72)`, `--glass-surface` / `--card` light; hover `0.84`; popover `0.86`) & **Glass Sheet Dark** (`rgba(22, 30, 26, 0.66)`, `--glass-surface` dark; `--card` `rgba(24, 32, 28, 0.68)`; hover `rgba(30, 41, 36, 0.76)`; popover `rgba(26, 35, 30, 0.88)`): High-legibility translucent surfaces for `.lg-surface` content sheets and track detail cards.
- **Glass Chrome Light** (`rgba(255, 255, 255, 0.5)`, `--glass-chrome` light; hover `0.72`) & **Glass Chrome Dark** (`rgba(30, 42, 36, 0.5)`, `--glass-chrome` dark; hover `rgba(42, 56, 49, 0.68)`): Floating curved Liquid Glass fill for matched `48px` header capsules, secondary glass buttons, and pill toasts.
- **Glass Dock Light** (`rgba(255, 255, 255, 0.58)`, `--glass-dock` light) & **Glass Dock Dark** (`rgba(26, 36, 31, 0.58)`, `--glass-dock` dark): Floating `56px` bottom search-and-paste dock and Sonner `--normal-bg`.
- **Glass Track & Thumb** (**Glass Track Light** `rgba(255, 255, 255, 0.46)` / **Glass Thumb Light** `rgba(255, 255, 255, 0.88)`; **Glass Track Dark** `rgba(20, 28, 24, 0.62)` / **Glass Thumb Dark** `rgba(255, 255, 255, 0.16)`): Recessed translucent tray and convex sliding indicator pill in `SearchResultsHeader`.
- **Mineral Well Light** (`rgba(11, 28, 20, 0.06)`, `--secondary` light; `--muted` `0.055`) & **Obsidian Well Dark** (`rgba(255, 255, 255, 0.075)`, `--secondary` dark; `--muted` `0.065`): Artwork placeholders, clear-button inner wells, empty-state icon badges, and locked dock fallback.
- **Moss Slate** (`#3f5248`, `--muted-foreground` light) & **Sage Silver** (`#a3b7ac`, `--muted-foreground` dark): Artist subtitles, durations, inactive tab labels and counts, placeholders, and resting header utility icons.
- **Pure White** (`#ffffff`, `--primary-foreground` light): Ink on Light-mode optical emerald buttons and specular catchlights.
- **Capsule Obsidian** (`rgba(14, 21, 18, 0.8)`, `--capsule` light), **Capsule Forest Dark** (`rgba(26, 36, 31, 0.78)`, `--capsule` dark), **Capsule Mist** (`#f5fbf7`, `--capsule-foreground`), & **Capsule Sage** (`#b4c8bc` light / `#a6bcb0` dark, `--capsule-muted`): Smoked translucent obsidian family for `.lg-capsule` Live Activity footers and active `DownloadButton` progress states.
- **Hairline Light** (`rgba(14, 36, 26, 0.09)`, `--border` light; `--separator` `0.085`; `--input` `0.18`) & **Hairline Dark** (`rgba(255, 255, 255, 0.1)`, `--border` dark; `--separator` `0.085`; `--input` `0.2`): Translucent botanical-and-white strokes for inset row dividers, unselected checkboxes, and slim scrollbars.

### Named Rules

**The Calibrated Dual-Emerald Contrast Rule.** Light mode pairs the calibrated optical emerald gradient (`#137a3a` to `#0d612d`, solid `#127a3b`) with Pure White ink (`#ffffff`, `>= 5.2:1`), while Dark mode elevates to the luminous emerald gradient (`#2be46d` to `#1ac756`, solid `#1ed760`) paired exclusively with Obsidian Emerald Ink (`#05160b`, `> 10.5:1`). Reserve Emerald Vivid (`#22e568`) for dark capsule interiors and progress tracks, and keep segmented tab count numerals at full opacity in `--muted-foreground` or `--foreground`—never dim them with low-alpha opacity classes.

**The Tinted-Status Pairing Rule.** Every download and batch state combines a translucent semantic tint (`--status-success-soft`, `--status-pending-soft`, `--destructive-soft`), a subtle `1px` inset ring, calibrated foreground ink, a Lucide icon, and an explicit text label or tabular numeral so state is never communicated by color alone.

## Typography

**Display & Body Fonts:** `-apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Figtree", system-ui, sans-serif` (headings lead with `SF Pro Display`; UI and body lead with `SF Pro Text`). Apple platforms render native SF Pro with automatic optical sizing; non-Apple platforms fall back cleanly to self-hosted variable `Figtree` (`/fonts/figtree-latin.woff2` and `/fonts/figtree-latin-ext.woff2`, weights `300–900`, `font-display: swap`). Numeric telemetry uses `.tabular` (`font-variant-numeric: tabular-nums`) instead of a separate monospace costume.

### Hierarchy
- **Display** (`700`, `42px` / `2.625rem` on `sm:` and `34px` on compact mobile, line-height `1.06`, tracking `-0.035em`, `max-w-[16ch]`, `text-balance`): Distilled idle centerpiece headline (`Save Spotify offline.`).
- **Headline** (`800`, `22px` / `1.375rem`, line-height `1.18`, tracking `-0.025em`): Single-track title (`line-clamp-2`) and quoted search query header; collection titles sit at `20px` (`1.16`), the header `Spotidex` wordmark sits at `18px` (`700`, `-0.025em`), and error recovery sheet titles sit at `18px` (`700`, `-0.02em`).
- **Title** (`600`, `15px` / `0.9375rem`, line-height `1.25`, tracking `-0.015em`): Track and search result row titles, `Results` back capsule (`15px`), `DownloadButton` label (`15.5px`), and dock/error CTA labels (`14.5px`, `-0.01em`).
- **Body** (`400`, `16px` / `1rem` in inputs and `15.5px` in idle subtitle, line-height `1.48`, tracking `0em`, `max-w-[38ch]` on idle subtitle): Search/paste input text, idle explanatory subtitle, track artist line (`15.5px`, `500`), and error sheet descriptions (`14px`).
- **Label** (`500`–`600`, `13px` / `0.8125rem`, line-height `1.35`, tabular numerals): Row artist subtitles, track durations, collection metadata (`Playlist · 24 songs · 1h 18m`), segmented tab labels (`13.5px`, `600`), select-all toggle (`13.5px`, `600`), and Live Activity headline (`13.5px`, `600`) and percentage (`13px`, `700`).
- **Badge** (`600`–`700`, `12px` / `0.75rem`, line-height `1.25`, tabular numerals): Selection count pill (`12 of 24`), `Queued` and `Failed` status chips, full-opacity tab counts (`12px`), search total pill (`12.5px`), and Live Activity `Now saving:` line (`12px`).

### Named Rules

**The Tabular-Telemetry Rule.** Every duration, track count, tab badge, and WebSocket progress percentage applies `.tabular` (`font-variant-numeric: tabular-nums`) so rows and progress readouts never jitter while numbers tick.

**The Anti-Zoom Input Rule.** The floating dock `<input>` stays at `16px` (`1rem`) minimum across all breakpoints so iOS Safari never triggers involuntary viewport zoom on focus.

**The Distilled Idle Centerpiece Rule.** The idle screen renders only the centered Display headline (`Save Spotify offline.`) and one concise functional subtitle (`Search or paste a Spotify link to download tagged MP3s and ZIPs.`)—never feature-bullet grids, eyebrow kickers, or duplicate paste cards competing with the floating glass dock.

## Layout

Spotidex operates inside a locked `100dvh` viewport shell (`overflow-hidden`, `overscroll-behavior-y: none`) layered above the fixed `AmbientBackdrop` (`z-0`), with interactive content on `z-10` organized into three vertical bands: a sticky `64px` (`h-16`) floating capsule header (`z-30`, `pt-[max(0.5rem,env(safe-area-inset-top))]`), a flexible middle workspace (`min-h-0 flex-1`), and the floating bottom search-and-paste dock (`pb-[max(0.875rem,env(safe-area-inset-bottom))]`).

- **Column width:** One centered `680px` (`max-w-[680px]`) column with `16px` (`px-4`) horizontal gutters aligns header capsules, segmented tabs, content sheets, and search dock across mobile and desktop. Single-track hero cards (`TrackCard`) and error recovery sheets focus inward at `420px` (`max-w-[420px]`).
- **Responsive breakpoints:** At `sm` (`640px`), the idle display headline steps from `34px` to `42px`. At `md` (`768px`), the idle shell vertically centers the minimal centerpiece and floating search dock together (`md:justify-center md:gap-7 md:pb-20`), keeping desktop balanced while mobile anchors the search dock strictly in the lower thumb zone.
- **Scroll masking & swipe isolation:** Scrollable search panels (`SearchResultsCard`) and tracklists (`TrackItemList`) apply a CSS alpha mask (`[mask-image:linear-gradient(to_bottom,black_calc(100%-18px),transparent_100%)]`) so rows dissolve cleanly without opaque bottom gradient bars. Horizontal swipe tab panels use `scroll-snap-type: x mandatory` and `overscroll-behavior-x: contain`, and every inactive `<div role="tabpanel">` sets the native `inert` attribute so keyboard focus and assistive tech stay strictly inside the active tab.
- **Spacing rhythm & touch targets:** Concentric spacing scale (`2px` utility capsule inset, `4px` segmented track padding, `6px` dock inset, `8px` brand mark inset and control gaps, `12px` sheet padding and vertical stack gaps, `14px` hero track card padding, `16px` shell gutters, `20px` card action offset, `24px` error sheet padding). Every primary target meets or exceeds `44px`: utility icons and segmented triggers (`44px`), dock clear and submit buttons (`44px`), header capsules and `DownloadButton` (`48px`), segmented track (`52px`), floating search dock (`56px`), and track/result rows (`68px` minimum height).

### Named Rules

**The Thumb-Zone Anchor Rule.** On mobile, the `56px` Liquid Glass search-and-paste dock remains anchored at the bottom safe area (`max(0.875rem, env(safe-area-inset-bottom))`) for effortless one-handed reach across every state; on desktop idle (`>= 768px`), it centers tightly below the minimal headline (`28px` gap) and drops cleanly to the bottom anchor once results or resources load.

## Elevation & Depth

Depth in Spotidex is optical rather than merely dropped: light refracts through translucent glass layers backed by subtle internal bevels, bright top/left catchlights, dark bottom refractive edges, diagonal specular sheens (`--glass-sheen`), and GPU-only pointer catchlights (`.lg-glare` driven by `useLiquidPointer` updating `--gx`, `--gy`, and `--glare-opacity` without React re-renders).

**Four-Layer Optical Material Stack:**
1. **Layer 0 — Atmospheric Backdrop (`AmbientBackdrop`):** Fixed `inset-0 z-0 overflow-clip [contain:strict]` canvas combining drifting radial mineral-emerald light pools (`.lg-backdrop-mesh`, `20s` alternate drift) with live blurred cover artwork (`opacity: 0.26` light / `0.34` dark, `blur(84px) saturate(1.85–1.9)`, `scale(1.18 -> 1.28)` over `750ms`) veiled by `bg-background/35` light / `bg-background/52` dark to guarantee WCAG legibility.
2. **Layer 1 — Frosted Content Sheets (`.lg-surface`):** High-legibility `blur(26px) saturate(185%)` sheets (`--glass-surface`) for search lists, collection headers, tracklists, hero track cards, and error sheets.
3. **Layer 2 — Curved Floating Liquid Glass Chrome (`.lg-glass`, `.lg-dock`, `.lg-segmented-track` / `.lg-segmented-thumb`):** Higher-refraction convex glass (`blur(28px) saturate(215%) brightness(1.04)` on `.lg-glass`; `blur(30px) saturate(220%) brightness(1.04)` on `.lg-dock`; `blur(22px) saturate(190%)` on `.lg-segmented-track`) topped with `::after` diagonal `--glass-sheen` and pointer-reactive `240px` radial `.lg-glare`.
4. **Layer 3 — Optical Action & Live Activity Capsules (`.lg-emerald-btn`, `.lg-capsule`):** Calibrated emerald glass primary CTAs with specular top bevels, and smoked-obsidian translucent Live Activity pills (`blur(28px) saturate(200%)`, `165deg` subtle sheen).

**Shadow & Optical Rim Vocabulary:**
- **Glass Surface Rim (`--glass-surface-shadow`):** Light `inset 0 1.25px 0 rgba(255, 255, 255, 0.92), inset 0 -1px 0 rgba(12, 32, 22, 0.045), 0 0 0 1px rgba(255, 255, 255, 0.62), 0 12px 32px -14px rgba(10, 26, 19, 0.12), 0 2px 8px -2px rgba(10, 26, 19, 0.05)`; Dark `inset 0 1px 0 rgba(255, 255, 255, 0.16), inset 0 -1px 0 rgba(0, 0, 0, 0.32), 0 0 0 0.75px rgba(255, 255, 255, 0.09), 0 18px 40px -16px rgba(0, 0, 0, 0.62)`.
- **Glass Chrome Catchlight (`--glass-chrome-shadow`):** Light `inset 0 1.5px 0 rgba(255, 255, 255, 0.96), inset 1px 0 0 rgba(255, 255, 255, 0.58), inset 0 -1px 0 rgba(10, 26, 19, 0.085), 0 0 0 0.75px rgba(12, 32, 22, 0.075), 0 12px 28px -10px rgba(10, 26, 19, 0.17), 0 2px 6px -1px rgba(10, 26, 19, 0.06)`; Dark `inset 0 1.25px 0 rgba(255, 255, 255, 0.3), inset 1px 0 0 rgba(255, 255, 255, 0.13), inset 0 -1px 0 rgba(0, 0, 0, 0.44), 0 0 0 0.75px rgba(255, 255, 255, 0.12), 0 12px 30px -10px rgba(0, 0, 0, 0.6)`.
- **Search Dock Lift (`--glass-dock-shadow`):** Light `inset 0 1.5px 0 rgba(255, 255, 255, 0.96), inset 1px 0 0 rgba(255, 255, 255, 0.54), inset 0 -1.5px 0 rgba(10, 26, 19, 0.075), 0 0 0 0.75px rgba(12, 32, 22, 0.08), 0 16px 38px -12px rgba(10, 26, 19, 0.18), 0 4px 12px -2px rgba(10, 26, 19, 0.07)` (plus emerald `0 0 0 2px color-mix(in srgb, var(--primary) 42%, transparent)` on `:focus-within`; Dark upgrades to `48%` emerald ring and deep obsidian ambient lift).
- **Segmented Track & Thumb (`--glass-segmented-track-shadow` / `--glass-segmented-thumb-shadow`):** Recessed outer well paired with raised convex active thumb (`inset 0 1.25px 0 rgba(255, 255, 255, 0.98), inset 0 -1px 0 rgba(10, 26, 19, 0.06), 0 4px 12px -3px rgba(10, 26, 19, 0.14), 0 1px 3px rgba(10, 26, 19, 0.06)` light; `inset 0 1px 0 rgba(255, 255, 255, 0.32), inset 0 -1px 0 rgba(0, 0, 0, 0.3), 0 4px 12px -3px rgba(0, 0, 0, 0.45)` dark).
- **Emerald Action Bevel (`--emerald-glass-shadow`):** Light `inset 0 1.25px 0 rgba(255, 255, 255, 0.36), inset 0 -1px 0 rgba(4, 34, 15, 0.28), 0 8px 20px -6px rgba(13, 97, 45, 0.42)`; Dark `inset 0 1.25px 0 rgba(255, 255, 255, 0.56), inset 0 -1px 0 rgba(4, 34, 15, 0.26), 0 10px 24px -8px rgba(30, 215, 96, 0.45)`.
- **Live Activity Capsule Lift (`--glass-capsule-shadow`):** Light `inset 0 1.25px 0 rgba(255, 255, 255, 0.24), inset 0 -1px 0 rgba(0, 0, 0, 0.35), 0 0 0 0.75px rgba(255, 255, 255, 0.1), 0 16px 36px -10px rgba(8, 18, 13, 0.36)`; Dark deepens bottom edge to `0.46` and drop shadow to `0 18px 40px -12px rgba(0, 0, 0, 0.68)`.
- **Artwork Depth:** Hero `TrackCard` cover uses `0 14px 32px -12px rgba(8, 22, 15, 0.3)` with `1px` edge ring (`ring-black/6` light / `ring-white/12` dark); `68px` collection covers use `0 8px 20px -6px rgba(8, 22, 15, 0.28)`.

**Accessibility Material & Motion Fallbacks:**
- `@media (prefers-reduced-transparency: reduce)` disables `backdrop-filter` across `.lg-surface`, `.lg-glass`, `.lg-dock`, `.lg-segmented-track`, and `.lg-capsule`, substituting crisp solid porcelain (`#ffffff` / `#e1eae5` / `#111915`) and dark obsidian (`#161d19` / `#1b231f` / `#141a17` / `#27322c` / `#1e2923`) tokens.
- `<MotionConfig reducedMotion="user">` wraps the application root alongside `@media (prefers-reduced-motion: reduce)`, halting `.lg-backdrop-mesh` drift, hiding `.lg-glare::before`, and collapsing transitions to `0.01ms`.

### Named Rules

**The Four-Layer Optical Glass Rule.** Keep visual hierarchy crisp by assigning every element to exactly one optical layer: drifting artwork/mesh at Layer 0 (`AmbientBackdrop`), readable content on Layer 1 (`.lg-surface`), navigation and dock controls on Layer 2 (`.lg-glass`, `.lg-dock`, `.lg-segmented-track`), and primary emerald or Live Activity status on Layer 3 (`.lg-emerald-btn`, `.lg-capsule`).

**The Backdrop-Root Prevention Rule.** Never set CSS `filter` on motion wrappers or layout ancestors enclosing `backdrop-filter` glass children—creating a Backdrop Root breaks live refraction of `AmbientBackdrop`. Sheet transitions (`LIQUID_SHEET_VARIANTS`) animate `opacity`, `y`, and `scale` only.

## Shapes

Every nested radius obeys exact concentric geometry (`innerRadius + padding === outerRadius`) so borders, covers, and pills trace parallel arcs from outer shell to inner artwork:
- **Hero Track Card (`TrackCard`):** `28px` outer radius (`rounded-[28px]`), `14px` padding (`p-3.5`), `14px` cover artwork (`rounded-[14px]`) → `14 + 14 = 28px`.
- **Content Sheets & Live Activity Capsule (`.lg-surface`, `TrackContainerFooter`):** `24px` outer radius (`1.5rem` / `rounded-[24px]`), `12px` padding (`p-3`), `12px` nested cover thumbnails (`rounded-[12px]` on `44px` row covers, `68px` collection covers, and `40px` capsule covers) → `12 + 12 = 24px`.
- **Matched Header Capsules (`AppHeader`):** Uniform `48px` height (`24px` pill radius). Left brand capsule uses `8px` inset around the `32px` circular `SpotidexMark` (`16 + 8 = 24px`); right utility capsule uses `2px` (`px-0.5`) inset around `44px` circular buttons (`22 + 2 = 24px`).
- **Segmented Resource Switcher (`SearchResultsHeader`):** `52px` outer pill track (`26px` radius), `4px` padding (`p-1`), `44px` triggers and sliding `.lg-segmented-thumb` (`22px` radius) → `22 + 4 = 26px`.
- **Floating Search & Paste Dock (`SearchBar`):** `56px` outer pill dock (`28px` radius), `6px` vertical and trailing inset (`pr-1.5`), `44px` inner emerald action pill (`22px` radius) → `22 + 6 = 28px`.
- **Full Pills (`9999px`):** `DownloadButton` (`48px`), error CTA buttons (`44px`), circular selection checkboxes (`20px` select-all / `22px` row), status chips, count badges, progress tracks, and Sonner pill toasts.

Row dividers inside `.lg-surface` sheets are `1px` top pseudo-elements colored with `--separator`, aligned directly under track titles and inset `12px` (`0.75rem`) from the trailing edge:
- `.lg-inset-divider`: `left: 4.25rem` (`68px` = `12px` pad + `44px` cover + `12px` gap).
- `.lg-inset-divider-wide`: `left: 6.375rem` (`102px` = `12px` pad + `22px` checkbox + `12px` gap + `44px` cover + `12px` gap).

Motion grammar uses critically damped springs (`frontend/src/lib/motion.ts`, zero bouncy overshoot): `LIQUID_FLUID` (`stiffness: 420, damping: 36, mass: 0.86`) for sheet arrivals and Live Activity swaps, `LIQUID_TAB_SLIDE` (`stiffness: 440, damping: 36, mass: 0.82`) for the `layoutId="spotidex-segmented-glass"` pill glide, `LIQUID_SNAPPY` (`stiffness: 520, damping: 38, mass: 0.7`) for button tap detents (`whileTap={{ scale: 0.9–0.975 }}`), checkboxes, and header pill swaps, plus CSS easing `--ease-ios` (`cubic-bezier(0.22, 1, 0.36, 1)`) and `--ease-glass` (`cubic-bezier(0.32, 0.72, 0, 1)`).

### Named Rules

**The Concentric Nesting Rule.** Every nested rounded element inside a glass sheet, card, track, or capsule must satisfy `innerRadius + padding === outerRadius` (`12 + 12 = 24px` sheets, `14 + 14 = 28px` hero track card, `16 + 8 = 24px` brand capsule, `22 + 2 = 24px` utility capsule, `22 + 4 = 26px` segmented track, `22 + 6 = 28px` search dock).

**The Aligned-Inset Hairline Rule.** List separators begin at the exact leading edge of track titles (`68px` / `4.25rem` beside `44px` covers; `102px` / `6.375rem` when `22px` selection circles precede covers) and stop `12px` (`0.75rem`) from the trailing edge so dividers never slice across artwork.

## Components

### Ambient Artwork Backdrop (`AmbientBackdrop`)
*Fixed refractive atmosphere behind the entire shell that shifts softly from mineral-emerald light pools to live blurred album cover art.*
- **Anatomy & performance:** `fixed inset-0 z-0 overflow-clip pointer-events-none select-none [contain:strict]` isolating layout/paint from the interactive app. Houses `.lg-backdrop-mesh` (`20s` GPU drift), an `AnimatePresence` crossfading cover image (`blur(84px) saturate(1.85–1.9)`, `opacity: 0.26` light / `0.34` dark, `750ms` optical bloom), and a calibrated `bg-background/35` light / `bg-background/52` dark contrast veil.

### Floating Glass Header Capsules (`AppHeader`, `SpotidexMark`)
*Matched `48px` optical glass pills keeping home, results back-navigation, theme toggle, and GitHub one thumb tap away.*
- **Shape & color:** Sticky `64px` transparent bar over the backdrop (`max-w-[680px]`, `px-4`). Left side swaps smoothly (`LIQUID_PILL_SWAP`) between the brand capsule (`.lg-glass h-12 rounded-full pl-2 pr-4`, circular `32px` glossy emerald `SpotidexMark` with specular rim + `18px` bold `Spotidex` wordmark) and the `Results` back capsule (`.lg-glass h-12 pl-3 pr-4`, `18px` `--primary` `ChevronLeft`). Right side pairs an optional `48px` circular Home capsule (when `canGoBack`) with a unified `48px` utility capsule (`.lg-glass h-12 rounded-full px-0.5 gap-2`) housing `44px` circular Light/Dark (animated rotating `Sun`/`Moon`) and GitHub buttons.
- **States:** Capsule hover transitions to `--glass-chrome-hover`; utility icon hover adds `bg-foreground/[0.06]` light / `bg-white/[0.08]` dark and lifts ink to `--foreground`; tap scales via `LIQUID_SNAPPY`; navigation capsules disable at `opacity-45` during active downloads; focus displays `2px solid var(--ring)` (`2px` offset).

### Floating Liquid Glass Search & Paste Dock (`SearchBar`)
*Spotlight-inspired `56px` convex glass pill with pointer-tracked specular glare, instant Spotify URL parsing, and morphing emerald action trigger.*
- **Shape & color:** `.lg-dock .lg-glare` `56px` full pill (`pl-4 pr-1.5 gap-2`), leading `18px` `Search` icon, transparent `16px` `<input type="search">`, spring-mounted `44px` clear target housing a `28px` `--secondary` circle (`ring-1 ring-inset ring-border`), and a concentric `44px` `.lg-emerald-btn` pill (`px-4`, `14.5px` SemiBold) morphing between `Paste`, `Search`, `Open`, and spinning `Finding`.
- **States:** `:focus-within` wraps the entire dock in a `2px` emerald glass ring (`42%` light / `48%` dark); desktop pointer movement updates `--gx`/`--gy` catchlight via `useLiquidPointer`; active button brightens `brightness-105` on hover and scales `0.94` on tap; locked loading/downloading state dims dock to `opacity-75` and switches action pill to `--secondary` / `--muted-foreground`.

### Segmented Liquid Glass Resource Tabs (`SearchResultsHeader`, `SearchResultsCard`)
*iOS 26 `52px` translucent pill track with a spring-gliding convex glass thumb synchronized to horizontal scroll-snap panels (`Tracks`, `Playlists`, `Albums`).*
- **Shape & color:** `.lg-segmented-track` `52px` full-pill 3-column grid (`p-1`), containing three `44px` (`h-full`) `TabsTrigger` buttons (`13.5px` SemiBold) with full-opacity `12px` tabular counts (`ml-1`). The active tab mounts `<motion.span layoutId="spotidex-segmented-glass" transition={LIQUID_TAB_SLIDE} className="lg-segmented-thumb" />` behind the label.
- **States & accessibility:** Hover lifts inactive text from `--muted-foreground` to `--foreground`; active text sits in `--foreground`; swiping the `.lg-surface` container updates the active segment automatically via `useSwipeTabs`; inactive panels carry `inert` so focus stays trapped on the visible list.

### Optical Emerald Download Button (`DownloadButton`)
*Full-width `48px` pill CTA morphing cleanly from emerald glass through smoked-obsidian live progress to confirmation or retry.*
- **Shape & padding:** `h-12 w-full rounded-full px-5`, `15.5px` SemiBold tabular label paired with an `18px` Lucide icon, swapping label states smoothly via `AnimatePresence`.
- **States:**
  - *Idle:* `.lg-emerald-btn` optical gradient with `--primary-foreground` (`#ffffff` light / `#05160b` dark), `hover:brightness-105`, tap `scale: 0.975`.
  - *Disabled (0 tracks selected):* `.lg-glass text-muted-foreground opacity-65`, `cursor-not-allowed`.
  - *Preparing / Downloading:* Transitions to `.lg-capsule` smoked obsidian with spinning `Emerald Vivid` loader and a `motion.span` `scaleX` progress sweep (`bg-primary-vivid/28`).
  - *Completed:* `bg-status-success-soft text-status-success ring-1 ring-inset ring-status-success/20 backdrop-blur-md` with `Check` and `Saved to device`.
  - *Failed:* `bg-destructive-soft text-destructive ring-1 ring-inset ring-destructive/22 backdrop-blur-md hover:brightness-95` with `RotateCcw` and `Couldn't save — Try again`.

### Hero Track Detail & Collection Sheets (`TrackCard`, `TrackContainerHeader`, `TrackItemList`)
*Concentric frosted glass sheets framing single-track artwork, collection headers, and selectable tracklists.*
- **Hero Track Card (`TrackCard`):** Centered `max-w-[420px]` `.lg-surface .lg-glare` card (`rounded-[28px] p-3.5`) framing full-width square artwork (`rounded-[14px]`), `22px` title, `15.5px` artists, metadata row (`Disc3` album, year, tabular duration), and full-width `DownloadButton`.
- **Collection Header (`TrackContainerHeader`):** `.lg-surface p-3` (`24px` radius) pairing a `68px` cover (`rounded-[12px]`) with `20px` title, `14px` creator/artist, and `13px` tabular metadata (`Playlist · 24 songs · 1h 18m`).
- **Tracklist Header & Indeterminate Select-All (`TrackItemList`):** Inside the scrollable `.lg-surface` sheet, idle mode shows a native `role="checkbox"` `Select all` button (`min-h-11`) supporting `aria-checked={true | "mixed" | false}` with animated `Check` (all selected) or `Minus` (partial selection) inside a `20px` emerald circle, opposite a ringed `--primary-soft` tabular `X of Y` pill. During active jobs, this header switches to live `Saved`, `Queued`, and optional `Failed` icon-paired counters.

### Track & Search Result Rows (`TrackItem`, `TrackResultItem`, `PlaylistResultItem`, `AlbumResultItem`)
*High-scannability `68px` rows uniting `44px` concentric thumbnails, crisp two-line metadata, and selection or WebSocket status tails.*
- **Shape & padding:** `min-h-[68px] w-full flex items-center gap-3 p-3 overflow-hidden`, `44px` `rounded-[12px]` cover artwork (`ring-1 ring-black/6 dark:ring-white/10`), truncated `15px` title over `13px` artist/metadata line, and trailing duration, chevron, liquid percent indicator, or status chip. Divided by `.lg-inset-divider` (`68px` left) or `.lg-inset-divider-wide` (`102px` left when `22px` selection circles appear).
- **States:** Hover `bg-foreground/[0.04]` light / `bg-white/[0.055]` dark; active `bg-foreground/[0.08]` / `bg-white/[0.1]`; selected idle row washes `bg-primary-soft/40` (`hover:bg-primary-soft/55`); downloading row rests on `bg-primary-soft/15`, appends `· Saving MP3…` in `text-foreground/80`, sweeps a full-row GPU `scaleX` translucent emerald liquid fill (`from-primary/12 via-primary/18 to-primary/24`, `origin-left`), and displays a spinning `14px` `Loader2` + bold tabular `%` in `--primary-soft-foreground` (`role="progressbar"`); queued row washes `bg-status-pending-soft/55`, appends `· Queued`, and displays an `18px` amber `Clock` icon; completed row washes `bg-status-success-soft/35` at `opacity-85` with a `24px` ringed `--status-success-soft` check; failed row washes `bg-destructive-soft/50`, appends `· Couldn't save`, and displays an `18px` crimson `AlertCircle` icon.

### Live Activity Glass Capsule (`TrackContainerFooter`) — *Signature Component*
*Smoked-obsidian Liquid Glass batch status pill modeled after iOS Live Activities, replacing the idle `DownloadButton` while a playlist or album ZIP builds.*
- **Shape & color:** `.lg-capsule rounded-[24px] p-3` (`role="status"`, `aria-live="polite"`) holding a concentric `40px` `rounded-[12px]` cover, live status headline (`Preparing…`, `Saving X of Y songs`, `Saved X of Y songs`, or failure count) with spinning `Emerald Vivid` loader or spring-in check, optional `Now saving: <track>` line in `--capsule-muted`, right-aligned tabular `Emerald Vivid` percent (or `44px` `Emerald Vivid` pill `Retry` button with `#05160b` ink on failure), and a `6px` full-pill `scaleX` progress bar (`bg-white/16` track, `bg-primary-vivid` fill).

### Liquid Row-Fill Progress (`TrackItem` Downloading State) — *Signature Component*
*Full-row translucent emerald liquid wash sweeping left-to-right across the active track row alongside a spinning loader and tabular percentage.*
- **Geometry & color:** `origin-left` `motion.span` animating GPU `scaleX(percent / 100)` over `320ms cubic-bezier(0.22, 1, 0.36, 1)` with a translucent emerald gradient (`from-primary/14 via-primary/22 to-primary/30` light; `to-primary/32` dark) beneath `relative z-10` row content, paired with a trailing `role="progressbar"` indicator showing a `14px` spinning `Loader2` (`text-primary`) and `13.5px` bold tabular percent (`text-primary-soft-foreground`).

### Glass Pill Toasts (`Toaster`)
*Quiet top-center Liquid Glass feedback pills for clipboard guidance and download notices.*
- **Shape & color:** Full-pill `.lg-glass rounded-full border-0 px-4 py-3 text-sm font-medium` using `--glass-dock` and `--popover-foreground`, pairing `16px` Lucide semantic icons (`--status-success`, `--primary`, `--status-pending`, `--destructive`).

## Do's and Don'ts

### Do:
- **Do** assign every surface to the four-layer Liquid Glass hierarchy (`AmbientBackdrop` with `[contain:strict]`, `.lg-surface` sheets, `.lg-glass`/`.lg-dock`/`.lg-segmented-track` chrome, `.lg-emerald-btn`/`.lg-capsule` actions) and keep `prefers-reduced-transparency` solid overrides synchronized.
- **Do** enforce the exact concentric nesting equation (`innerRadius + padding === outerRadius`): `24px` sheets with `12px` pad and `12px` thumbs, `28px` hero track card with `14px` pad and `14px` artwork, `48px` matched header capsules, `52px` segmented track (`4px` pad / `44px` triggers), and `56px` search dock (`6px` inset / `44px` pill).
- **Do** pair Light optical emerald (`#137a3a` to `#0d612d`, solid `#127a3b`) with Pure White (`#ffffff`) and Dark optical emerald (`#2be46d` to `#1ac756`, solid `#1ed760`) with Obsidian Emerald Ink (`#05160b`), keeping tab counts at full opacity.
- **Do** align row dividers inside `.lg-surface` sheets with `.lg-inset-divider` (`68px` left, `12px` right) or `.lg-inset-divider-wide` (`102px` left, `12px` right when selection checkboxes are present).
- **Do** wrap motion trees in `<MotionConfig reducedMotion="user">`, keep `inert` on inactive swipe panels, keep the select-all checkbox supporting `aria-checked="mixed"`, and apply `.tabular` to every duration, count, and live progress readout.
- **Do** keep the idle state distilled to the single Display headline (`Save Spotify offline.`) and one quiet functional subtitle line above the floating search-and-paste dock.

### Don't:
- **Don't** place white text on Luminous Emerald (`#1ed760`), Emerald Vivid (`#22e568`), or the Dark emerald gradient (`#2be46d` to `#1ac756`)—always use Obsidian Emerald Ink (`#05160b`).
- **Don't** apply CSS `filter` to ancestor containers or motion wrappers holding `backdrop-filter` glass layers, which creates a Backdrop Root and breaks live `AmbientBackdrop` refraction.
- **Don't** dim segmented tab result counts with reduced-opacity utility classes or break the `48px` matched height across header capsules.
- **Don't** add marketing cards, feature-bullet rows, eyebrow kickers, duplicate paste buttons, or UI controls for nonexistent backend features (audio previews, bitrate selectors, accounts, download history).
- **Don't** drop search or form input text below `16px` (`1rem`), omit `prefers-reduced-transparency` / `prefers-reduced-motion` fallbacks on new glass primitives, or convey queued, completed, or failed status by color alone.
- **Don't** run full-bleed `0px`-inset dividers beneath album thumbnails or bypass concentric radius math when nesting artwork inside glass cards.
