// The L4 evaluator compiled to WebAssembly, loaded in Node: the findings'
// traces (tools/edge_traces.mjs) and the evaluator's tests
// (tests/wasm_eval.mjs) run it. It computes nothing itself: every value is
// one the L4 evaluator printed. (It was the salary calculator's core until
// the calculator page left the site, 19.12.2026.)

// ---------------------------------------------------------------- the module

// The options GHC's runtime starts with, which it reads from the WASI
// arguments as `l4 +RTS … -RTS` (MMS-622). They change how the heap is
// collected, never what the evaluator computes:
// - `-c` compacts the oldest generation in place instead of copying it, so
//   a major collection needs no second copy of the live heap. Loading the
//   law keeps most of a gigabyte live, and copying it took the evaluator's
//   memory past 1 GB, where Node 22's V8 answers every 64 KB the runtime
//   grows its memory by with a full collection of its own ("external memory
//   pressure"): 9,717 of them in one load, and V8 collecting took 288 s of
//   its 623 (MMS-622, a four-core container). Chromium and later Nodes do
//   not, and compacting costs them nothing measurable.
// - `-A64m`, a 64 MB allocation area in place of 4 MB: a sixteenth of the
//   minor collections.
// - `-F1.5`, a full collection once the old generation is half again its
//   live data, in place of twice it (MMS-888). A wasm memory never shrinks
//   and stops at 4 GiB, so what the heap grows to between collections is
//   what the evaluator holds from then on, and a keeping call adds to it
//   click after click. The calculator's test of twelve cases (MMS-888)
//   peaked near the ceiling at the default (~4.2 GB of the process's ~4.5);
//   at 1.5 it peaked at ~3.6 GB in the same time, and at 1.2 at ~3.0 GB
//   with each later call about twice as slow.
export const RTS_OPTIONS = ["-c", "-A64m", "-F1.5"];

// GHC's WASM backend builds a WASI "reactor". The evaluator needs no files,
// clock or environment of its own, so WASI is a set of stubs; the clock is
// real so that the RTS's timers work, and the arguments are the RTS's
// options. (legalese/l4-ide jl4-wasm/README.md.)
function wasiStubs(exp, argv) {
  const view = () => new DataView(exp.memory.buffer);
  const args = argv.map((a) => new TextEncoder().encode(a + "\0"));
  return {
    clock_time_get: (_id, _prec, out) => { view().setBigUint64(out >>> 0, BigInt(Date.now()) * 1000000n, true); return 0; },
    clock_res_get: (_id, out) => { view().setBigUint64(out >>> 0, 1000n, true); return 0; },
    fd_write: () => 0, fd_read: () => 0, fd_close: () => 0, fd_seek: () => 0,
    fd_fdstat_get: () => 0, fd_fdstat_set_flags: () => 0, fd_filestat_get: () => 0,
    fd_filestat_set_size: () => 0, fd_prestat_get: () => 8, fd_prestat_dir_name: () => 8,
    path_create_directory: () => 63, path_filestat_get: () => 63, path_open: () => 63,
    poll_oneoff: () => 0, sched_yield: () => 0, random_get: (buf, len) => {
      const b = new Uint8Array(exp.memory.buffer, buf >>> 0, len >>> 0);
      for (let i = 0; i < b.length; i++) b[i] = Math.floor(Math.random() * 256);
      return 0;
    },
    proc_exit: (code) => { throw new Error("proc_exit " + code); },
    args_sizes_get: (c, s) => {
      view().setUint32(c >>> 0, args.length, true);
      view().setUint32(s >>> 0, args.reduce((n, a) => n + a.length, 0), true);
      return 0;
    },
    args_get: (ptrs, buf) => {
      const mem = new Uint8Array(exp.memory.buffer);
      for (const a of args) {
        view().setUint32(ptrs >>> 0, buf >>> 0, true);
        mem.set(a, buf >>> 0);
        ptrs += 4;
        buf += a.length;
      }
      return 0;
    },
    environ_sizes_get: (c, s) => { view().setUint32(c >>> 0, 0, true); view().setUint32(s >>> 0, 0, true); return 0; },
    environ_get: () => 0,
  };
}

// `glue` is the default export of l4.mjs (GHC's post-link.mjs output);
// `module` a compiled WebAssembly.Module of l4.wasm; `rts` the runtime's
// options (RTS_OPTIONS unless a caller measures others).
export async function instantiate(glue, module, { rts = RTS_OPTIONS } = {}) {
  const exp = {};
  const argv = ["l4", ...(rts.length ? ["+RTS", ...rts, "-RTS"] : [])];
  const wasi = new Proxy(wasiStubs(exp, argv), { get: (t, k) => (k in t ? t[k] : () => 52) }); // ENOSYS
  const inst = await WebAssembly.instantiate(module, {
    wasi_snapshot_preview1: wasi,
    ghc_wasm_jsffi: glue(exp),
  });
  Object.assign(exp, inst.exports);
  inst.exports._initialize();
  return {
    // run the source's directives; `files` are the modules it imports. Each
    // call reuses the type-checked imports of the last call on the same
    // ones; with `keep`, their evaluation too (the page, click after click),
    // at the price that a constant an earlier call forced is a value in a
    // later trace rather than its steps.
    async evaluate(source, files, { keep = false } = {}) {
      const pairs = JSON.stringify(Object.entries(files || {}));
      return JSON.parse(await (keep ? inst.exports.l4_eval_files_keep : inst.exports.l4_eval_files)(source, pairs));
    },
  };
}
