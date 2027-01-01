PY ?= python3

.PHONY: all l4 roots wasm site hunt graphs tla test test-serial serve fuzz invfuzz mutfuzz fuzz-within fuzz-gate fuzz-nightly clean
all: l4 site hunt test

l4:
	$(PY) tools/l4run.py

# only the roots and their tests (`make l4` checks them too)
roots:
	L4_ROOTS=check $(PY) tools/l4run.py l4/roots/*root.l4

# the L4 evaluator as WebAssembly, from its pinned release, into build/l4wasm/
# (toolchain/fetch-wasm.sh, MMS-776); `make site` fetches it too
wasm:
	toolchain/fetch-wasm.sh

site: wasm
	$(PY) tools/build_site.py

# TLC, the TLA+ model checker, into build/tla2tools.jar (toolchain/fetch-tla.sh)
tla:
	toolchain/fetch-tla.sh

# the analysis backends over every file: lts, explore, verify, prove (z3),
# coverage and TLC (tools/hunt.py, MMS-804); after `make l4`, whose results
# the obligations hunter compares with; tests/test_hunt.py holds each file's
# findings to data/hunt-record.json (`python3 tools/hunt.py --record` writes it)
hunt: tla
	$(PY) tools/hunt.py

# every collection's rules as one graph, and the rules two collections share
# compared with data/graph-pairs.json (tools/graphs.py); red on a difference
# nobody has read. The page is build/graphs/index.html
graphs:
	$(PY) tools/graphs.py

# the suite, a test class per process, as many at once as there are cores
# (MMS-617); test-serial is the same suite in one process
test:
	$(PY) tools/run_tests.py

test-serial:
	$(PY) -m unittest discover -s tests

# made-up cases asked of every collection, side by side (tools/difffuzz.py);
# needs `pip install textual`; FUZZ="--report --only rights" for no screen
fuzz:
	$(PY) tools/difffuzz.py $(FUZZ)

invfuzz:
	$(PY) tools/invfuzz.py $(INVFUZZ)

mutfuzz:
	$(PY) tools/mutfuzz.py $(MUTFUZZ)

fuzz-within:
	$(PY) tools/difffuzz_within.py $(WITHIN)

fuzz-gate:
	$(PY) tools/fuzz_gate.py $(GATE)

# a random seed, printed; SEED=4711 draws a night's cases again
fuzz-nightly:
	$(PY) tools/fuzz_gate.py --random $(if $(SEED),--seed $(SEED)) $(GATE)

serve: site
	$(PY) -m http.server -d build/site 8000

clean:
	rm -rf build
