// Builds the extension into ./dist  (load that folder via chrome://extensions > "Load unpacked")
import * as esbuild from "esbuild";
import { cpSync, existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { deflateSync } from "node:zlib";

const watch = process.argv.includes("--watch");

rmSync("dist", { recursive: true, force: true });
mkdirSync("dist/icons", { recursive: true });

for (const f of ["manifest.json", "popup.html", "popup.css"]) cpSync(`src/${f}`, `dist/${f}`);
cpSync("node_modules/pdfjs-dist/build/pdf.worker.min.mjs", "dist/pdf.worker.min.mjs");

// ---- generate simple PNG icons (blue rounded square with a white down arrow) ----
const crcTable = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
const crc32 = (buf) => {
  let c = 0xffffffff;
  for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
};
const chunk = (type, data) => {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(td));
  return Buffer.concat([len, td, crc]);
};
function icon(s) {
  const raw = Buffer.alloc((s * 4 + 1) * s);
  const r = s * 0.22;
  for (let y = 0; y < s; y++) {
    raw[y * (s * 4 + 1)] = 0;
    for (let x = 0; x < s; x++) {
      const cx = Math.min(Math.max(x + 0.5, r), s - r);
      const cy = Math.min(Math.max(y + 0.5, r), s - r);
      const inside = (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r;
      const u = (x + 0.5) / s, v = (y + 0.5) / s;
      const shaft = Math.abs(u - 0.5) < 0.09 && v > 0.2 && v < 0.56;
      const head = v >= 0.5 && v < 0.8 && Math.abs(u - 0.5) < (0.8 - v) * 0.95;
      const white = shaft || head;
      const o = y * (s * 4 + 1) + 1 + x * 4;
      if (inside) {
        raw[o] = white ? 255 : 31; raw[o + 1] = white ? 255 : 111; raw[o + 2] = white ? 255 : 235; raw[o + 3] = 255;
      }
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(s, 0); ihdr.writeUInt32BE(s, 4);
  ihdr[8] = 8; ihdr[9] = 6; // 8-bit RGBA
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr), chunk("IDAT", deflateSync(raw)), chunk("IEND", Buffer.alloc(0)),
  ]);
}
for (const s of [16, 32, 48, 128]) writeFileSync(`dist/icons/icon${s}.png`, icon(s));

// ---- bundle scripts ----
const common = {
  bundle: true,
  minify: !watch,
  sourcemap: watch ? "inline" : false,
  target: "chrome120",
  platform: "browser",
  logLevel: "info",
  define: { "process.env.NODE_ENV": '"production"' },
  // pdf.js / mammoth reference Node modules only in code paths that never run in the browser
  external: ["fs", "path", "url", "module", "canvas", "zlib", "http", "https", "stream", "crypto", "os"],
};
const builds = [
  { ...common, entryPoints: ["src/popup.js"], outfile: "dist/popup.js", format: "esm" },
  { ...common, entryPoints: ["src/background.js"], outfile: "dist/background.js", format: "esm" },
  { ...common, entryPoints: ["src/content.js"], outfile: "dist/content.js", format: "iife" },
];

if (watch) {
  for (const b of builds) await (await esbuild.context(b)).watch();
  console.log("watching for changes…");
} else {
  await Promise.all(builds.map((b) => esbuild.build(b)));
  if (!existsSync("dist/popup.js")) process.exit(1);
  console.log("built -> dist/");
}
