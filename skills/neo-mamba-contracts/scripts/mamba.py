#!/usr/bin/env python3
"""Build a neo-mamba wrapper or local contract tests. Only fetch uses the network."""
from __future__ import annotations

import argparse
import http.client
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from abi import MAX_BYTES, methods, parse_json, read_json, require, wrapper
from vectors import test_module

NETWORKS = {"mainnet": 860833102, "testnet": 894710606}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("use the final RPC URL directly")


def fetch(rpc: str, network: str, script_hash: str) -> dict:
    url = urllib.parse.urlsplit(rpc)
    require(url.scheme == "https" and url.hostname and not url.username
            and not url.password and not url.query and not url.fragment,
            "supply an HTTPS RPC URL with no credentials, query or fragment")
    require(re.fullmatch(r"0x[0-9a-fA-F]{40}", script_hash), "use a 0x-prefixed N3 contract hash")
    opener = urllib.request.build_opener(NoRedirect)

    def call(i, method, params):
        body = {"jsonrpc": "2.0", "id": i, "method": method, "params": params}
        req = urllib.request.Request(rpc, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Accept": "application/json"})
        with opener.open(req, timeout=15) as response:
            envelope = parse_json(response.read(MAX_BYTES + 1))
        require(isinstance(envelope, dict) and envelope.get("id") == i
                and envelope.get("jsonrpc") == "2.0" and "error" not in envelope
                and isinstance(envelope.get("result"), dict), f"{method} returned no valid result")
        return envelope["result"]

    version = call(1, "getversion", [])
    protocol = version.get("protocol")
    require(isinstance(protocol, dict) and protocol.get("network") == NETWORKS[network],
            f"endpoint did not confirm {network}")
    state = call(2, "getcontractstate", [script_hash])
    require(str(state.get("hash")).lower() == script_hash.lower(), "returned hash differs from request")
    manifest = state.get("manifest")
    methods(manifest)
    return manifest


def run(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    get = sub.add_parser("fetch", help="read and save one public manifest")
    get.add_argument("--network", choices=NETWORKS, required=True)
    get.add_argument("--rpc", required=True)
    get.add_argument("--hash", required=True)
    wrap = sub.add_parser("wrap", help="build call descriptions from a manifest")
    wrap.add_argument("manifest", type=Path)
    wrap.add_argument("--class-name", default="Contract")
    test = sub.add_parser("test", help="generate local test_invoke cases for a NEF and its sidecar")
    test.add_argument("nef", type=Path)
    test.add_argument("--cases", required=True, type=Path)
    for parser in (get, wrap, test):
        parser.add_argument("--out", type=Path, required=True, help="new file, never replaced")
    args = p.parse_args(argv)
    try:
        require(args.out.suffix == (".json" if args.action == "fetch" else ".py"),
                "expected .json for a fetch or .py for generated Python")
        require(not args.out.exists(), f"{args.out} already exists")
        if args.action == "fetch":
            result = json.dumps(fetch(args.rpc, args.network, args.hash), indent=2, allow_nan=False) + "\n"
        elif args.action == "wrap":
            result = wrapper(read_json(args.manifest), args.class_name)
        else:
            result = test_module(args.nef, read_json(args.cases), args.out)
        if args.action != "fetch":
            compile(result, str(args.out), "exec")
        with args.out.open("x", encoding="utf-8", newline="\n") as out:
            out.write(result)
        print(f"wrote {args.out}")
        return 0
    except (ValueError, SyntaxError, OSError, RecursionError, http.client.HTTPException) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run())
