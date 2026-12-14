// olmuse's Walzer render entry: one song file to one WAV, bundled sounds only.
//   node --permission ... olmuse-render.mjs SONG OUT LOOPS TAIL
// tools/setup_walzer.py copies this into the Walzer checkout's scripts/ and bundles it there, so the bundle's
// own folder is under the checkout (program.ts finds public/ from it). On failure it writes one JSON line to
// stderr, {"error": "...", "line": N}, and ends 2.
import { readFile, writeFile } from "node:fs/promises";
import { compileSong, missingText, nodePrepared } from "./program.ts";
import { renderWasmScore } from "../src/backends/wasm-runtime.ts";
import { wavBytes } from "../src/backends/assets.ts";

const [song, out, loopsText, tailText] = process.argv.slice(2);
const fail = (error: string, line = 0) => {
  process.stderr.write(JSON.stringify({ error: error.slice(0, 600), line }) + "\n");
  process.exit(2);
};
try {
  const compiled = await compileSong(await readFile(song, "utf8"));
  const prepared = await nodePrepared(compiled);
  const missing = missingText(prepared, compiled, false);
  if (missing.length) fail("sounds that are not bundled: " + missing.join(" "));
  const module = await WebAssembly.compile(
    await readFile(new URL("../public/engine/music-engine.wasm", import.meta.url)),
  );
  const channels = await renderWasmScore(new TextEncoder().encode(JSON.stringify(prepared.score)), module, {
    samples: prepared.samples,
    intensity: 1,
    loops: Number(loopsText) || 1,
    tail: tailText === "auto" ? undefined : Number(tailText) || 0,
  });
  await writeFile(out, Buffer.from(wavBytes(channels, 48000)));
  process.stdout.write(JSON.stringify({ seconds: (prepared.score as { seconds: number }).seconds }) + "\n");
} catch (exc) {
  const e = exc as { message?: string; line?: number };
  fail(String(e?.message ?? exc), Number(e?.line) || 0);
}
