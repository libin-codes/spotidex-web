import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { inflateSync } from "node:zlib";
import { build as viteBuild } from "vite";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

const THIS_DIR = dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = resolve(THIS_DIR, "..");

const PNG_SIGNATURE = Buffer.from([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a,
]);

type DecodedPng = {
  width: number;
  height: number;
  bitDepth: number;
  colorType: number;
  rgba: Uint8Array;
};

function paethPredictor(a: number, b: number, c: number): number {
  const p = a + b - c;
  const pa = Math.abs(p - a);
  const pb = Math.abs(p - b);
  const pc = Math.abs(p - c);
  if (pa <= pb && pa <= pc) return a;
  if (pb <= pc) return b;
  return c;
}

function decodePng(filePath: string): DecodedPng {
  const buf = readFileSync(filePath);
  if (buf.length < 33 || !buf.subarray(0, 8).equals(PNG_SIGNATURE)) {
    throw new Error(`Invalid PNG signature in ${filePath}`);
  }

  let offset = 8;
  let width = 0;
  let height = 0;
  let bitDepth = 0;
  let colorType = 0;
  let interlace = 0;
  let foundIhdr = false;
  const idatChunks: Buffer[] = [];

  while (offset + 12 <= buf.length) {
    const length = buf.readUInt32BE(offset);
    const type = buf.subarray(offset + 4, offset + 8).toString("ascii");
    const dataStart = offset + 8;
    const dataEnd = dataStart + length;
    if (dataEnd + 4 > buf.length) {
      throw new Error(`Truncated PNG chunk ${type} in ${filePath}`);
    }

    const chunkData = buf.subarray(dataStart, dataEnd);
    if (type === "IHDR") {
      if (length !== 13) {
        throw new Error(`Invalid IHDR length ${length} in ${filePath}`);
      }
      width = chunkData.readUInt32BE(0);
      height = chunkData.readUInt32BE(4);
      bitDepth = chunkData[8];
      colorType = chunkData[9];
      interlace = chunkData[12];
      foundIhdr = true;
    } else if (type === "IDAT") {
      idatChunks.push(chunkData);
    } else if (type === "IEND") {
      break;
    }

    offset = dataEnd + 4;
  }

  if (!foundIhdr) {
    throw new Error(`Missing IHDR chunk in ${filePath}`);
  }
  if (bitDepth !== 8 || interlace !== 0 || (colorType !== 2 && colorType !== 6)) {
    throw new Error(
      `Unsupported PNG format (bitDepth=${bitDepth}, colorType=${colorType}, interlace=${interlace}) in ${filePath}`
    );
  }

  const bpp = colorType === 6 ? 4 : 3;
  const stride = width * bpp;
  const raw = inflateSync(Buffer.concat(idatChunks));
  const rgba = new Uint8Array(width * height * 4);
  const prevRow = new Uint8Array(stride);
  const currRow = new Uint8Array(stride);

  for (let y = 0; y < height; y++) {
    const rowStart = y * (1 + stride);
    const filter = raw[rowStart];

    for (let i = 0; i < stride; i++) {
      const x = raw[rowStart + 1 + i];
      const a = i >= bpp ? currRow[i - bpp] : 0;
      const b = y > 0 ? prevRow[i] : 0;
      const c = y > 0 && i >= bpp ? prevRow[i - bpp] : 0;

      let recon: number;
      if (filter === 0) {
        recon = x;
      } else if (filter === 1) {
        recon = (x + a) & 0xff;
      } else if (filter === 2) {
        recon = (x + b) & 0xff;
      } else if (filter === 3) {
        recon = (x + ((a + b) >> 1)) & 0xff;
      } else if (filter === 4) {
        recon = (x + paethPredictor(a, b, c)) & 0xff;
      } else {
        throw new Error(`Unsupported PNG filter ${filter} in ${filePath}`);
      }
      currRow[i] = recon;
    }

    for (let x = 0; x < width; x++) {
      const srcIdx = x * bpp;
      const dstIdx = (y * width + x) * 4;
      rgba[dstIdx] = currRow[srcIdx];
      rgba[dstIdx + 1] = currRow[srcIdx + 1];
      rgba[dstIdx + 2] = currRow[srcIdx + 2];
      rgba[dstIdx + 3] = bpp === 4 ? currRow[srcIdx + 3] : 255;
    }

    prevRow.set(currRow);
  }

  return { width, height, bitDepth, colorType, rgba };
}

function getPixel(png: DecodedPng, x: number, y: number): [number, number, number, number] {
  const idx = (y * png.width + x) * 4;
  return [png.rgba[idx], png.rgba[idx + 1], png.rgba[idx + 2], png.rgba[idx + 3]];
}

function assertFullyOpaque(png: DecodedPng): void {
  const corners: Array<[number, number]> = [
    [0, 0],
    [png.width - 1, 0],
    [0, png.height - 1],
    [png.width - 1, png.height - 1],
  ];

  for (const [cx, cy] of corners) {
    const [, , , alpha] = getPixel(png, cx, cy);
    expect(alpha, `corner (${cx}, ${cy}) must be opaque`).toBe(255);
  }

  let minAlpha = 255;
  for (let i = 3; i < png.rgba.length; i += 4) {
    if (png.rgba[i] < minAlpha) {
      minAlpha = png.rgba[i];
    }
  }
  expect(minAlpha, "entire icon surface must be fully opaque").toBe(255);
}

type WebManifestIcon = {
  src: string;
  sizes: string;
  type: string;
  purpose?: string;
};

type WebManifest = {
  name: string;
  short_name: string;
  description: string;
  start_url: string;
  scope: string;
  display: string;
  background_color: string;
  theme_color: string;
  icons: WebManifestIcon[];
};

describe("Built production bundle PWA manifest, HTML metadata, and binary PNG icons", () => {
  let builtOutDir = "";

  beforeAll(async () => {
    builtOutDir = mkdtempSync(join(tmpdir(), "spotidex-pwa-assets-build-"));
    await viteBuild({
      root: FRONTEND_DIR,
      configFile: resolve(FRONTEND_DIR, "vite.config.ts"),
      logLevel: "silent",
      build: {
        outDir: builtOutDir,
        emptyOutDir: true,
      },
    });
  }, 20_000);

  afterAll(() => {
    if (builtOutDir) {
      rmSync(builtOutDir, { recursive: true, force: true });
    }
  });

  it("emits a valid standalone manifest.webmanifest with standard and maskable PNG icons", () => {
    const manifestPath = resolve(builtOutDir, "manifest.webmanifest");
    expect(existsSync(manifestPath)).toBe(true);

    const manifest = JSON.parse(
      readFileSync(manifestPath, "utf-8")
    ) as WebManifest;

    expect(manifest.name).toBe("Spotidex");
    expect(manifest.short_name).toBe("Spotidex");
    expect(manifest.description.trim().length).toBeGreaterThan(10);
    expect(manifest.start_url).toBe("/");
    expect(manifest.scope).toBe("/");
    expect(manifest.display).toBe("standalone");
    expect(manifest.background_color).toBe("#070b0a");
    expect(manifest.theme_color).toBe("#070b0a");

    expect(manifest.icons).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          src: "/icons/icon-192.png",
          sizes: "192x192",
          type: "image/png",
          purpose: "any",
        }),
        expect.objectContaining({
          src: "/icons/icon-512.png",
          sizes: "512x512",
          type: "image/png",
          purpose: "any",
        }),
        expect.objectContaining({
          src: "/icons/icon-maskable-512.png",
          sizes: "512x512",
          type: "image/png",
          purpose: "maskable",
        }),
      ])
    );

    // Every icon declared in the emitted manifest must exist in the built bundle with matching IHDR dimensions
    for (const icon of manifest.icons) {
      expect(icon.src.startsWith("/")).toBe(true);
      const filePath = resolve(builtOutDir, icon.src.slice(1));
      expect(existsSync(filePath), `missing built manifest icon ${icon.src}`).toBe(true);

      const png = decodePng(filePath);
      expect(`${png.width}x${png.height}`).toBe(icon.sizes);
    }
  });

  it("emits index.html linking manifest, 180x180 apple-touch-icon, app title, and theme-color metadata", () => {
    const html = readFileSync(resolve(builtOutDir, "index.html"), "utf-8");
    const doc = new DOMParser().parseFromString(html, "text/html");

    const manifestLink = doc.querySelector('link[rel="manifest"]');
    expect(manifestLink?.getAttribute("href")).toBe("/manifest.webmanifest");

    const appleTouchIcon = doc.querySelector('link[rel="apple-touch-icon"]');
    expect(appleTouchIcon?.getAttribute("href")).toBe("/apple-touch-icon.png");
    expect(appleTouchIcon?.getAttribute("sizes")).toBe("180x180");

    const appleTitle = doc.querySelector('meta[name="apple-mobile-web-app-title"]');
    expect(appleTitle?.getAttribute("content")).toBe("Spotidex");

    const viewport = doc.querySelector('meta[name="viewport"]');
    expect(viewport?.getAttribute("content")).toContain("viewport-fit=cover");

    const lightThemeColor = doc.querySelector(
      'meta[name="theme-color"][media="(prefers-color-scheme: light)"]'
    );
    const darkThemeColor = doc.querySelector(
      'meta[name="theme-color"][media="(prefers-color-scheme: dark)"]'
    );
    expect(lightThemeColor?.getAttribute("content")).toBe("#ebf1f3");
    expect(darkThemeColor?.getAttribute("content")).toBe("#070b0a");
  });

  it("emits valid 192x192 and 512x512 standard PNG icons", () => {
    const icon192 = decodePng(resolve(builtOutDir, "icons/icon-192.png"));
    expect(icon192.width).toBe(192);
    expect(icon192.height).toBe(192);

    const icon512 = decodePng(resolve(builtOutDir, "icons/icon-512.png"));
    expect(icon512.width).toBe(512);
    expect(icon512.height).toBe(512);
  });

  it("emits a full-bleed opaque 512x512 maskable PNG icon with emblem inside the 80% safe zone", () => {
    const maskable = decodePng(resolve(builtOutDir, "icons/icon-maskable-512.png"));
    expect(maskable.width).toBe(512);
    expect(maskable.height).toBe(512);
    assertFullyOpaque(maskable);

    // Verify bright emblem pixels appear inside the inner 80% safe circle (radius <= 204.8px)
    // and never bleed outside the safe zone into the outer masked rim
    const center = (maskable.width - 1) / 2;
    const safeRadius = maskable.width * 0.4;
    let brightPixelsInside = 0;
    let brightPixelsOutside = 0;

    for (let y = 0; y < maskable.height; y++) {
      for (let x = 0; x < maskable.width; x++) {
        const [r, g, b] = getPixel(maskable, x, y);
        const isBrightEmblem = g > 215 && (r > 140 || b > 170);
        if (!isBrightEmblem) continue;

        const dist = Math.hypot(x - center, y - center);
        if (dist <= safeRadius) {
          brightPixelsInside++;
        } else {
          brightPixelsOutside++;
        }
      }
    }

    expect(brightPixelsInside).toBeGreaterThan(2000);
    expect(brightPixelsOutside).toBe(0);
  });

  it("emits a full-bleed opaque 180x180 apple-touch-icon.png", () => {
    const appleIcon = decodePng(resolve(builtOutDir, "apple-touch-icon.png"));
    expect(appleIcon.width).toBe(180);
    expect(appleIcon.height).toBe(180);
    assertFullyOpaque(appleIcon);

    // Corners must show the emerald brand gradient (green dominant), never black or transparent
    const [r, g, b, a] = getPixel(appleIcon, 0, 0);
    expect(a).toBe(255);
    expect(g).toBeGreaterThan(r);
    expect(g).toBeGreaterThan(b);
  });
});
