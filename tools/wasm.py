"""The L4 evaluator as WebAssembly, which the findings' traces and the
evaluator's own tests run (MMS-776).

    WASM     build/l4wasm/l4.wasm, put there by toolchain/fetch-wasm.sh
    GLUE     tools/assets/l4wasm/l4.mjs, GHC's JavaScript glue for it (committed)

`fetch()` runs toolchain/fetch-wasm.sh, which downloads the release
toolchain/L4_WASM_RELEASE names and refuses any bytes but the pinned
sha256, so the 21 MB file is not committed to history at each rebuild;
build/l4wasm/ keeps it, so it is fetched once per machine.
"""
from __future__ import annotations

import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WASM = ROOT / "build" / "l4wasm" / "l4.wasm"
GLUE = ROOT / "tools" / "assets" / "l4wasm" / "l4.mjs"
FETCH = ROOT / "toolchain" / "fetch-wasm.sh"
MODULES = ROOT / "l4" / "modules"


@lru_cache(maxsize=None)
def fetch() -> Path | None:
    """The checked wasm, or None where it cannot be had (it says why)."""
    r = subprocess.run(["bash", str(FETCH)], capture_output=True, text=True, env=None)
    if r.stderr.strip():
        print(r.stderr.strip(), file=sys.stderr)
    return WASM if r.returncode == 0 and WASM.exists() else None


def module_file(name: str, beside: Path) -> Path | None:
    """The file an `IMPORT name` reaches: the module directory every run
    puts on the library path (MMS-524), else the importing file's own
    directory; None for a library built into the evaluator (`prelude`)."""
    for f in (MODULES / f"{name.strip('`')}.l4", beside / f"{name.strip('`')}.l4"):
        if f.exists():
            return f
    return None


def import_closure(l4: Path) -> list[str]:
    """Every module a file reaches, its own imports first and theirs after:
    the modules the evaluator is given beside it."""
    order, queue = [], re.findall(r"^IMPORT\s+(\S+)", l4.read_text(encoding="utf-8"), re.M)
    while queue:
        name = queue.pop(0).strip("`")
        if name in order:
            continue
        order.append(name)
        f = module_file(name, l4.parent)
        if f is not None:
            queue += re.findall(r"^IMPORT\s+(\S+)", f.read_text(encoding="utf-8"), re.M)
    return order
