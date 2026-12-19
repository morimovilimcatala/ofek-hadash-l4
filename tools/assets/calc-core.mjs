// The salary calculator's core, shared by the page (calculator.js) and the
// Node test (tests/calc_node.mjs): load the L4 evaluator compiled to
// WebAssembly, write the form's values as L4 beside §1.1's own source, run
// it, and read the results back. It computes nothing itself: every figure it
// returns is one the L4 evaluator printed.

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
//   click after click. tests/test_calculator's twelve cases peaked near the
//   ceiling at the default (~4.2 GB of the process's ~4.5) and one more
//   answer in the circulars stalled the seventh; at 1.5 they peak at
//   ~3.6 GB in the same time (846 s against 840), and at 1.2 at ~3.0 GB
//   with each later click about twice as slow.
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

// --------------------------------------------------------------- the program

const CALC_MONTH = "calculator month";
const CALC_CASE = "calculator case";
const CALC_ALLOWANCES = "calculator allowances";

export class InputError extends Error {}

const tick = (n) => "`" + n + "`";

function number(raw, what) {
  const s = String(raw ?? "").replace(/[,\s₪]/g, "");
  if (!/^\d+(\.\d+)?$/.test(s)) throw new InputError(`${what}: יש להזין מספר אי־שלילי (למשל 10000 או 0.5).`);
  return s;
}

function literal(field, raw) {
  if (field.type === "BOOLEAN") return raw ? "TRUE" : "FALSE";
  if (field.type === "DATE") {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(raw || ""));
    if (!m) throw new InputError(`${field.label}: יש לבחור תאריך.`);
    return `DATE_FROM_DMY ${+m[3]} ${+m[2]} ${+m[1]}`;
  }
  if (field.type === "NUMBER") return number(raw, field.label);
  if (field.choices) {
    if (!field.choices.some((c) => c.name === raw)) throw new InputError(`${field.label}: יש לבחור מן הרשימה.`);
    return tick(raw);
  }
  throw new Error("a field of an unknown type: " + field.type);
}

// A number a case field may not go below (tools/calculator.py CASE_MINIMA),
// where the case's other fields say the law reads it: the form's value is
// refused, as a number that is not one is, before anything is asked.
function atLeast(field, raw, kase) {
  if (field.min === undefined) return;
  if (Object.entries(field.when || {}).some(([k, v]) => (kase[k] ?? false) !== v)) return;
  if (Number(raw) < field.min) throw new InputError(`${field.label}: ${field.why}`);
}

// a field the month supplies (`the case of the month` replaces it): any
// value of its type will do
const placeholder = { DATE: "DATE_FROM_DMY 1 1 2000", BOOLEAN: "FALSE", NUMBER: "0" };

// The arguments of a rule, by the type of each parameter.
function args(params, values) {
  return params.map((p) => {
    if (!(p.type in values)) throw new Error(`no value for a parameter of type ${p.type}`);
    const v = values[p.type];
    return /^`[^`]*`$/.test(v) ? v : `(${v})`;   // "f 10% x" does not parse; "f (10%) x" does
  }).join(" ");
}

// The program the page runs: it imports salary-root (and through it the
// root, §1.1 and every instrument), declares the form's values and asks.
// `input` = {fields: {name: value}, case: {name: value}, allowances: [{kind, percent}]}.
export function program(spec, input) {
  const L = [];
  const a = spec.allowance, law = spec.law;
  const kinds = new Set(a.kinds.map((k) => k.name));
  L.push("-- calculator.html: the form's values, and what the page asks of them", `IMPORT ${tick(law.module)}`, "");
  L.push(`GIVETH A ${tick(spec.record)}`, `DECIDE ${tick(CALC_MONTH)} IS`, `    ${tick(spec.record)} WITH`);
  for (const f of spec.fields) L.push(`        ${tick(f.name)} IS ${literal(f, input.fields[f.name])}`);
  L.push(`-- the month supplies ${law.fromMonth.map((f) => tick(f.name)).join(", ")} (${tick(law.caseOfMonth)})`);
  L.push(`GIVETH A ${tick(law.caseRecord)}`, `DECIDE ${tick(CALC_CASE)} IS`, `    ${tick(law.caseRecord)} WITH`);
  for (const f of law.fromMonth) L.push(`        ${tick(f.name)} IS ${placeholder[f.type]}`);
  for (const f of law.fields) {
    const v = literal(f, (input.case || {})[f.name]);
    atLeast(f, v, input.case || {});
    L.push(`        ${tick(f.name)} IS ${v}`);
  }
  const held = (input.allowances || []).map((h, i) => {
    if (!kinds.has(h.kind)) throw new InputError("תוספת שאינה ברשימה.");
    const rate = number(h.percent, `שיעור התוספת ה־${i + 1}`) + "%";
    const n = `calculator allowance ${i + 1}`;
    L.push(`GIVETH A ${tick(a.record)}`, `DECIDE ${tick(n)} IS`, `    ${tick(a.record)} WITH`,
      `        ${tick(a.kindField)} IS ${tick(h.kind)}`, `        ${tick(a.rateField)} IS ${rate}`);
    return { kind: h.kind, rate, name: n };
  });
  L.push(`GIVETH A LIST OF ${tick(a.record)}`, `DECIDE ${tick(CALC_ALLOWANCES)} IS`,
    "    LIST" + (held.length ? " " + held.map((h) => tick(h.name)).join(", ") : ""));
  L.push("");
  const cm = `${tick(CALC_CASE)} ${tick(CALC_MONTH)}`;
  // §1.1's rules run on the month by the law: the law's amounts for a full
  // position (the reform's tables) in place of the form's, where it has them
  const values = { [spec.record]: `${tick(law.monthByLaw)} ${cm}`, ["LIST OF " + a.record]: tick(CALC_ALLOWANCES) };
  const directives = [];
  const directive = (kind, text, extra) => {
    directives.push({ kind, line: L.length, ...extra });   // 0-based line it lands on
    L.push(text);
  };
  for (const c of spec.components) {
    if (c.ctor) directive("component", `#EVAL ${tick(law.component)} ${tick(c.ctor)} ${cm}`, { name: c.name });
    // §1.1ו's allowances on the base the law gives (salary-root)
    else if (c.name === "percentage allowances") {
      directive("component", `#EVAL ${tick(law.allowancesRule)} ${cm} ${tick(CALC_ALLOWANCES)}`, { name: c.name });
    }
    else directive("component", `#EVAL ${tick(c.name)} ${args(c.params, values)}`, { name: c.name });
    if (c.item) directive("figure", `#EVAL ${tick(law.figure)} ${tick(c.ctor)} ${tick(CALC_MONTH)}`, { name: c.name });
  }
  // each allowance as the month pays it beside the others held (takanon
  // §1.12: subject and qualifications not beside class education or management),
  // whether it is paid at all, and whether a shekel minimum sets it (the
  // agreement of 19.10.2022, §10; MMS-777, MMS-779)
  held.forEach((h, i) => {
    directive("allowance", `#EVAL ${tick(law.allowanceRule)} ${tick(h.kind)} (${h.rate}) ${cm} ${tick(CALC_ALLOWANCES)}`,
      { index: i, allowance: h.kind, rate: h.rate });
    directive("allowanceWhy", `#EVAL ${tick(law.allowanceBeside)} ${tick(h.kind)} ${tick(CALC_ALLOWANCES)}`,
      { index: i, key: "paid" });
    directive("allowanceWhy", `#EVAL ${tick(law.allowanceMinimum)} ${tick(h.kind)} (${h.rate}) ${cm}`,
      { index: i, key: "minimum" });
  });
  for (const it of law.items) {
    // a role's allowance is also asked whether the case holds the role and
    // what the month pays for it, and an item the month adds beside §1.1's
    // components what it comes to in the month (salary-root adds both to
    // the sum)
    const rules = { ...law.itemRules, ...((law.roleItems || []).includes(it.name) ? law.roleRules : {}),
                    ...((law.monthItems || []).includes(it.name) ? law.monthRules : {}) };
    for (const [key, rule] of Object.entries(rules)) {
      directive("item", `#EVAL ${tick(rule)} ${tick(it.name)} ${cm}`, { item: it.name, key });
    }
  }
  // whether the law gives the month a salary at all, and which table the
  // corpus lacks for it (salary-root: `the law gives the month no salary`)
  for (const [key, rule] of Object.entries(law.monthAnswer || {})) {
    directive("month", `#EVAL ${tick(rule)} ${cm}`, { key });
  }
  directive("total", `#EVALTRACE ${tick(law.rule)} ${cm} ${tick(CALC_ALLOWANCES)}`, {});
  return { text: L.join("\n") + "\n", directives };
}

// ------------------------------------------------------- reading values back

// The values the page reads are printed by L4: a number, a string in
// quotes, TRUE or FALSE, JUST x or NOTHING, a LIST of these or EMPTY.
export function value(text) {
  const t = (text || "").trim();
  if (t === "EMPTY") return [];
  if (t === "NOTHING") return null;
  if (t === "TRUE" || t === "FALSE") return t === "TRUE";
  if (t.startsWith("JUST ")) return value(t.slice(5).replace(/^OF\s+/, ""));
  if (t.startsWith("LIST ")) {
    const out = [], re = /\s*("(?:[^"\\]|\\.)*"|[^,]+)\s*(?:,|$)/gy;
    let m;
    const rest = t.slice(5);
    while (re.lastIndex < rest.length && (m = re.exec(rest))) out.push(value(m[1]));
    return out;
  }
  if (/^"(?:[^"\\]|\\.)*"$/.test(t)) return JSON.parse(t);
  return t;
}

// --------------------------------------------------------------- the results

// Read the evaluator's answer back against the directives `program` wrote.
// {ok: false, errors: [{line, message, ours}]} or {ok: true, total, ...}.
export function results(spec, prog, answer) {
  if (!answer.success) {
    return {
      ok: false,
      errors: (answer.diagnostics || []).map((d) => ({
        line: d.range ? d.range.start.line : null,
        ours: !!d.range,
        message: d.message,
      })),
    };
  }
  const at = new Map((answer.results || []).filter((r) => r.range).map((r) => [r.range.start.line, r]));
  const read = (d) => {
    const r = at.get(d.line);
    if (!r) return { value: null, failed: true, message: "no result" };
    return { value: r.success ? r.result.trim() : null, failed: r.success !== true, message: r.success ? "" : r.result, raw: r };
  };
  const out = { ok: true, components: [], allowances: [], items: {}, month: { failed: false, message: "" }, total: null };
  for (const d of prog.directives) {
    const r = read(d);
    if (d.kind === "component") {
      const c = spec.components.find((c) => c.name === d.name);
      out.components.push({ ...c, ...r });
    } else if (d.kind === "figure") {
      const c = out.components.find((c) => c.name === d.name);
      c.figure = r.value;
      if (r.failed) out.components.push({ ...c, ...r });
    } else if (d.kind === "allowance") {
      const k = spec.allowance.kinds.find((k) => k.name === d.allowance);
      out.allowances.push({ ...k, rate: d.rate, ...r });
    } else if (d.kind === "allowanceWhy") {
      const a = out.allowances[d.index];
      const v = r.failed ? null : value(r.value);
      // the minimum is a row's mark only where it is what the row pays
      a[d.key] = d.key === "minimum"
        ? v !== null && Number(v) > 0 && Math.abs(Number(v) - Number(a.value)) < 1e-6
        : v;
      if (r.failed) Object.assign(a, { failed: true, message: r.message });
    } else if (d.kind === "month") {
      out.month[d.key] = r.failed ? null : value(r.value);
      if (r.failed) Object.assign(out.month, { failed: true, message: r.message });
    } else if (d.kind === "item") {
      const it = (out.items[d.item] ||= { failed: false, message: "" });
      it[d.key] = r.failed ? null : value(r.value);
      if (r.failed) Object.assign(it, { failed: true, message: r.message });
    } else {
      out.total = { ...r, trace: r.raw && r.raw.trace, traceText: r.raw && r.raw.traceText };
    }
  }
  out.failed = [...out.components, ...out.allowances, ...Object.values(out.items), out.month, out.total].filter((r) => r.failed);
  return out;
}
