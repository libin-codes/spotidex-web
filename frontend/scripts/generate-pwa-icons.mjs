#!/usr/bin/env node
/**
 * Deterministically generates all Spotidex PWA & Apple Touch PNG icons
 * from `frontend/public/favicon.svg`.
 *
 * Usage:
 *   pnpm run generate:icons
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Resvg } from "@resvg/resvg-js";

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));
const PUBLIC_DIR = resolve(SCRIPT_DIR, "..", "public");
const SOURCE_SVG_PATH = resolve(PUBLIC_DIR, "favicon.svg");

const sourceSvg = readFileSync(SOURCE_SVG_PATH, "utf-8");

const defsMatch = sourceSvg.match(/<defs>[\s\S]*?<\/defs>/);
if (!defsMatch) {
  throw new Error(`Expected <defs> block in ${SOURCE_SVG_PATH}`);
}

const pathMatches = sourceSvg.match(/<path\b[^>]*\/>/g);
if (!pathMatches || pathMatches.length === 0) {
  throw new Error(`Expected <path /> emblem elements in ${SOURCE_SVG_PATH}`);
}

const defsBlock = defsMatch[0];
const emblemPaths = pathMatches.join("\n    ");

/**
 * Builds a full-bleed, 100% opaque SVG variant from favicon.svg gradients and
 * emblem paths. Used for Android adaptive maskable icons (with safe-zone
 * scaling) and iOS apple-touch-icon (so iOS squircle masking never shows dark
 * transparent corners).
 */
function buildFullBleedSvg({ scale, offsetY }) {
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  ${defsBlock}
  <rect width="64" height="64" fill="url(#bg)"/>
  <rect width="64" height="64" fill="url(#sheen)"/>
  <g transform="translate(32 32) scale(${scale}) translate(-32 ${-32 + offsetY})">
    ${emblemPaths}
  </g>
</svg>
`;
}

function renderSvgToPng(svg, size) {
  const resvg = new Resvg(svg, {
    fitTo: {
      mode: "width",
      value: size,
    },
  });
  return resvg.render().asPng();
}

// In favicon.svg (64x64 viewBox), the wave+arrow emblem spans y ~ [17.9, 49.6]
// (optical vertical center ~ 33.75). Shifting by -1.75 centers the mark cleanly
// inside circular/squircle platform masks.
const maskableSvg = buildFullBleedSvg({ scale: 0.78, offsetY: -1.75 });
const appleTouchSvg = buildFullBleedSvg({ scale: 0.96, offsetY: -1.5 });

const targets = [
  {
    outputPath: resolve(PUBLIC_DIR, "icons/icon-192.png"),
    svg: sourceSvg,
    size: 192,
  },
  {
    outputPath: resolve(PUBLIC_DIR, "icons/icon-512.png"),
    svg: sourceSvg,
    size: 512,
  },
  {
    outputPath: resolve(PUBLIC_DIR, "icons/icon-maskable-512.png"),
    svg: maskableSvg,
    size: 512,
  },
  {
    outputPath: resolve(PUBLIC_DIR, "apple-touch-icon.png"),
    svg: appleTouchSvg,
    size: 180,
  },
];

for (const { outputPath, svg, size } of targets) {
  mkdirSync(dirname(outputPath), { recursive: true });
  const png = renderSvgToPng(svg, size);
  writeFileSync(outputPath, png);
  console.log(`Generated ${outputPath} (${size}x${size}, ${png.length} bytes)`);
}
