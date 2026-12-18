"""MCP mode for tools/difffuzz.py: ask a deployed L4 instead of `l4 run`.

A deployment made with `l4 deploy l4/roots/root.l4` publishes the root's
exported rule, `pay item amount`, and an L4 MCP server (Legalese's, or a
self-hosted jl4-service) answers it through one tool, `evaluate`
(deployment, function, arguments). In this mode the fuzzer draws the same
cases and asks the server the same pay items through the same five views
(`the instruments asked` is a field of the case), so a run compares the
collections as deployed. The rights and obligations are read from modules the
deployment does not export, so this mode asks only the pay items.

The client speaks MCP over HTTP (JSON-RPC, a JSON or an event-stream reply,
the Mcp-Session-Id header). The endpoint is `--mcp URL`; a bearer token, if
the server wants one, is read from the environment variable `--mcp-token-env`
names (L4_MCP_TOKEN by default) and never written anywhere. Answers are
cached by the endpoint, the deployment's version and the call, so a re-run
asks nothing twice.
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROTOCOL = "2025-06-18"


class McpError(RuntimeError):
    pass


class McpClient:
    """The few calls the fuzzer needs, over MCP's HTTP transport."""

    def __init__(self, url: str, token: str | None = None, timeout: float = 600) -> None:
        self.url, self.token, self.timeout = url, token, timeout
        self.session: str | None = None
        self.ids = iter(range(1, 1 << 30))
        self.lock = threading.Lock()
        self.ready = False
        cafile = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
        ctx = ssl.create_default_context(cafile=cafile) if cafile else None
        local = urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1")
        # a server on this machine is reached directly, never through a proxy
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}) if local
                                                  else urllib.request.ProxyHandler(),
                                                  urllib.request.HTTPSHandler(context=ctx))

    def _post(self, body: dict) -> dict | None:
        data = json.dumps(body).encode()
        req = urllib.request.Request(self.url, data=data, method="POST", headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL,
            **({"Authorization": f"Bearer {self.token}"} if self.token else {}),
            **({"Mcp-Session-Id": self.session} if self.session else {}),
        })
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                self.session = resp.headers.get("Mcp-Session-Id") or self.session
                kind = resp.headers.get("Content-Type", "")
                text = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise McpError(f"{self.url} answered {exc.code}: {exc.read()[:300]!r}") from None
        except OSError as exc:
            raise McpError(f"{self.url}: {exc}") from None
        if "id" not in body:
            return None
        if "text/event-stream" in kind:
            for line in text.splitlines():
                if line.startswith("data:"):
                    msg = json.loads(line[5:].strip())
                    if msg.get("id") == body["id"]:
                        return msg
            raise McpError("the event stream carried no answer")
        return json.loads(text) if text.strip() else None

    def request(self, method: str, params: dict) -> Any:
        if not self.ready and method != "initialize":
            self.start()
        with self.lock:
            rid = next(self.ids)
        msg = self._post({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        if msg is None:
            raise McpError(f"no answer to {method}")
        if "error" in msg:
            raise McpError(f"{method}: {msg['error'].get('message', msg['error'])}")
        return msg.get("result")

    def start(self) -> None:
        with self.lock:
            if self.ready:
                return
            rid = next(self.ids)
            msg = self._post({"jsonrpc": "2.0", "id": rid, "method": "initialize", "params": {
                "protocolVersion": PROTOCOL, "capabilities": {},
                "clientInfo": {"name": "difffuzz", "version": "1"}}})
            if not msg or "error" in msg:
                raise McpError(f"initialize: {(msg or {}).get('error')}")
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self.ready = True

    def call(self, tool: str, arguments: dict) -> Any:
        """A tool's result: its structured content, or its text parsed as
        JSON where it is JSON."""
        res = self.request("tools/call", {"name": tool, "arguments": arguments})
        if res.get("isError"):
            raise McpError(" ".join(c.get("text", "") for c in res.get("content", []))[:300])
        if "structuredContent" in res:
            return res["structuredContent"]
        texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
        joined = "\n".join(texts)
        try:
            return json.loads(joined)
        except ValueError:
            return joined


# ------------------------------------------------------------------ values

def as_raw(v: Any) -> str:
    """A server's answer in the form `l4 run` prints it, so the fuzzer
    compares the two alike: JUST OF 3, NOTHING, TRUE."""
    if isinstance(v, dict):
        for k in ("result", "value", "values", "answer", "output", "contents"):
            if k in v:
                return as_raw(v[k])
        if v.get("tag") in ("Nothing", "NOTHING") or "Nothing" in v or "NOTHING" in v:
            return "NOTHING"
        for k in ("Just", "JUST", "just"):
            if k in v:
                inner = as_raw(v[k])
                return inner if inner.startswith(("JUST", "NOTHING")) else "JUST OF " + inner
        if len(v) == 1:
            return as_raw(next(iter(v.values())))
        return json.dumps(v, sort_keys=True)
    if isinstance(v, list):
        return as_raw(v[0]) if len(v) == 1 else json.dumps(v)
    if v is None:
        return "NOTHING"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return f"JUST OF {v}"
    s = str(v).strip()
    if s in ("NOTHING", "Nothing", "null"):
        return "NOTHING"
    if s.startswith("JUST") or s in ("TRUE", "FALSE"):
        return s
    try:
        float(s)
        return f"JUST OF {s}"
    except ValueError:
        return s


def parameter_names(schema: Any, function: str) -> list[str]:
    """The function's parameters, in order, read off get_schema's answer
    (the item first, the case second)."""
    def find(node: Any) -> list[str] | None:
        if isinstance(node, dict):
            if node.get("name") == function or node.get("function") == function:
                for k in ("parameters", "input", "inputSchema", "input_schema"):
                    if k in node:
                        return find_props(node[k])
            for v in node.values():
                got = find(v)
                if got:
                    return got
        elif isinstance(node, list):
            for v in node:
                got = find(v)
                if got:
                    return got
        return None

    def find_props(node: Any) -> list[str] | None:
        if isinstance(node, dict):
            if isinstance(node.get("properties"), dict):
                return list(node["properties"])
            for v in node.values():
                got = find_props(v)
                if got:
                    return got
        return None

    return find(schema) or find_props(schema) or ["i", "c"]


# -------------------------------------------------------------------- jobs

@dataclass
class McpJob:
    """The pay items of some cases, asked of a deployment. It stands where a
    root file stands in a run: the same tags, the same progress."""
    name: str
    target: "McpTarget"
    calls: list[tuple[Any, str, dict]] = field(default_factory=list)  # (tag, item, case json)
    kind: str = "mcp"
    started: float | None = None
    estimate: float = 0.0
    done: bool = False
    cached: bool = False
    seconds: float = 0.0
    answered: int = 0

    @property
    def evals(self) -> list:
        return self.calls

    def text(self) -> tuple[str, list[Any]]:
        return "", [t for t, _, _ in self.calls]

    def progress(self) -> float:
        if self.done:
            return 1.0
        return self.answered / max(1, len(self.calls)) * 0.97


@dataclass
class McpTarget:
    url: str
    deployment: str
    function: str = "pay item amount"
    token_env: str = "L4_MCP_TOKEN"
    workers: int = 8
    cache: Path | None = None
    _client: McpClient | None = None
    _params: list[str] | None = None
    _version: str = ""

    def client(self) -> McpClient:
        if self._client is None:
            self._client = McpClient(self.url, os.environ.get(self.token_env) or None)
        return self._client

    def describe(self) -> None:
        """Read the function's parameters and the deployment's version."""
        if self._params is not None:
            return
        try:
            schema = self.client().call("get_schema", {"deployment": self.deployment, "function": self.function})
        except McpError:
            schema = None
        self._params = parameter_names(schema, self.function) if schema else ["i", "c"]
        self._version = json.dumps(schema, sort_keys=True)[:2000] if schema else ""

    def ask(self, item: str, case: dict) -> str:
        self.describe()
        p_item, p_case = (self._params + ["c"])[:2] if len(self._params) >= 2 else ("i", "c")
        args = {"deployment": self.deployment, "function": self.function,
                "arguments": {p_item: item, p_case: case}}
        key = hashlib.sha256(json.dumps([self.url, self._version, args], sort_keys=True).encode()).hexdigest()
        path = self.cache / f"mcp-{key}.json" if self.cache else None
        if path and path.is_file():
            return json.loads(path.read_text())
        raw = as_raw(self.client().call("evaluate", args))
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(raw))
        return raw

    def run(self, job: McpJob) -> dict[Any, tuple[str | None, str]]:
        job.started = time.time()
        out: dict[Any, tuple[str | None, str]] = {}

        def one(c: tuple[Any, str, dict]) -> None:
            tag, item, case = c
            try:
                out[tag] = (self.ask(item, case), "")
            except McpError as exc:
                out[tag] = (None, str(exc))
            job.answered += 1

        with cf.ThreadPoolExecutor(self.workers) as ex:
            list(ex.map(one, job.calls))
        job.seconds = time.time() - job.started
        job.done = True
        return out
