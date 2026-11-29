// Runs ShopLoop's Python backend inside the page, for the no-server live demo.
// The same .py files the API uses are bundled as text, loaded into Pyodide
// (Python compiled to WebAssembly), and called directly.

import schema from "../../backend/app/schema.sql?raw";

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/";
const sources = import.meta.glob("../../backend/app/{__init__,db,seed,metrics,pricing,quotes,browser}.py", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

type Handle = (method: string, path: string, body: string | null, token: string | null) => string;
let booting: Promise<Handle> | null = null;

async function boot(): Promise<Handle> {
  const { loadPyodide } = await import(/* @vite-ignore */ `${PYODIDE}pyodide.mjs`);
  const py = await loadPyodide({ indexURL: PYODIDE });
  await py.loadPackage("sqlite3");
  py.FS.mkdirTree("/shoploop/app");
  for (const [path, text] of Object.entries(sources)) py.FS.writeFile(`/shoploop/app/${path.split("/").pop()}`, text);
  py.FS.writeFile("/shoploop/app/schema.sql", schema);
  py.runPython("import sys\nsys.path.insert(0, '/shoploop')\nfrom app import browser\nbrowser.boot()");
  return py.pyimport("app.browser").handle as Handle;
}

/** Start loading Python. Safe to call more than once. */
export function ready(): Promise<unknown> {
  booting ??= boot();
  return booting;
}

export async function call(method: string, path: string, body: unknown, token: string | null): Promise<{ status: number; data: unknown }> {
  const handle = (await ready()) as Handle;
  return JSON.parse(handle(method, path, body === undefined ? null : JSON.stringify(body), token));
}
