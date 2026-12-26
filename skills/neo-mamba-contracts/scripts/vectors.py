"""Compile independent examples into local neo3.sctesting assertions."""
from __future__ import annotations

import os
import re
from pathlib import Path

from abi import TYPES, abi_digest, methods, python_name, read_json, require


def literal(value, kind: str) -> str:
    """A closed set of JSON literals. No expressions are taken from the case file."""
    if kind == "Void":
        require(value is None, "Void expects null")
        return "None"
    if kind in {"Hash160", "Hash256"}:
        digits = int(kind[4:]) // 4
        require(isinstance(value, str) and re.fullmatch(rf"0x[0-9a-fA-F]{{{digits}}}", value),
                f"{kind} requires a display-order 0x string with {digits} hex digits")
        return f"{TYPES[kind][1]}.from_string({value!r})"
    if kind in {"ByteArray", "Signature"}:
        require(isinstance(value, str) and re.fullmatch(r"0x([0-9a-fA-F]{2})*", value),
                f"{kind} requires even-length hex with 0x")
        return repr(bytes.fromhex(value[2:]))
    if kind == "Any" and value is None:
        return "None"
    if kind in {"Boolean", "Integer", "String", "Array", "Map"}:
        ty = {"Boolean": bool, "Integer": int, "String": str, "Array": list, "Map": dict}[kind]
        require(type(value) is ty, f"expected {kind}, got {type(value).__name__}")
    else:
        require(kind == "Any", f"write a custom fixture for {kind}")
    if type(value) is list:
        return "[" + ", ".join(literal(x, "Any") for x in value) + "]"
    if type(value) is dict:
        return "{" + ", ".join(f"{ascii(k)}: {literal(v, 'Any')}" for k, v in value.items()) + "}"
    if type(value) is int:
        require(-(2**255) <= value < 2**255, "integer outside signed 256-bit range")
    require(type(value) in (str, bool, int), "use integers, strings, bools or null")
    return ascii(value)


def test_module(nef: Path, cases: list, dest: Path) -> str:
    require(nef.is_file() and nef.suffix == ".nef", "provide a local .nef file")
    with nef.open("rb") as f:
        require(f.read(4) == b"NEF3", "expected NEF3 magic")
    doc = read_json(nef.with_suffix(".manifest.json"))
    api = {(m.operation, len(m.params)): m for m in methods(doc)}
    require(isinstance(cases, list) and cases, "expected a non-empty JSON list of cases")
    relative = Path(os.path.relpath(nef.resolve(), dest.parent.resolve())).as_posix()
    tests: list[str] = []
    used: set[str] = set()
    for i, case in enumerate(cases, 1):
        try:
            require(isinstance(case, dict), "expected an object")
            required = {"method", "args", "expect"}
            require(required <= case.keys(), "method, args and expect are required")
            extras = case.keys() - (required | {"name", "logs", "events"})
            require(not extras, f"unrecognized fields {sorted(extras)}")
            op, args = case["method"], case["args"]
            require(isinstance(op, str) and type(args) is list, "expected a method and argument list")
            m = api.get((op, len(args)))
            require(m is not None, f"no callable {op!r} with {len(args)} argument(s)")
            label = case.get("name", m.python)
            require(isinstance(label, str), "case name must be a string")
            ident = python_name(label, used, "case")
            require(m.returns not in {"Map", "Array", "Any", "InteropInterface", "PublicKey"},
                    f"{m.returns} result needs a hand-written assertion for its stack representation")
            arg_expr = ", ".join(literal(v, t) for v, (_, t) in zip(args, m.params))
            expect = literal(case["expect"], m.returns)
            tests += [
                "",
                f"    async def test_{ident}(self):",
                "        value, notifications = await self.call(",
                f"            {ascii(op)}, [{arg_expr}], return_type={TYPES[m.returns][1]}",
                "        )",
                f"        self.assertEqual(value, {expect})",
            ]
            for name, expr in (("logs", "await asyncio.wait_for(self._read_logs(), timeout=3)"),
                               ("events", "[x.event_name for x in notifications]")):
                if name in case:
                    strings = case[name]
                    require(isinstance(strings, list) and all(type(x) is str for x in strings),
                            f"{name} must be a list of strings")
                    tests.append(f"        self.assertEqual({expr}, {ascii(strings)})")
        except ValueError as exc:
            raise ValueError(f"case {i}: {exc}") from exc
    lines = [
        f'"""Local tests. ABI SHA256 {abi_digest(doc)}."""',
        "import asyncio",
        "from pathlib import Path",
        "",
    ]
    log_checks = any("logs" in case for case in cases)
    if log_checks:
        lines += ["from uuid import uuid4", "from neo3 import vm", "from neo3.api.noderpc import NeoRpcClient"]
    if any("types.UInt" in s for s in tests):
        lines.append("from neo3.core import types")
    lines += [
        "from neo3.sctesting import SmartContractTestCase",
        "",
        "",
        "class TestContract(SmartContractTestCase):",
        "    @classmethod",
        "    def setUpClass(cls):",
        "        super().setUpClass()",
        '        account = cls.node.wallet.account_get_by_label("committee")',
        "        if account is None:",
        '            raise RuntimeError("local committee fixture missing")',
        f"        path = Path(__file__).resolve().parent / {ascii(relative)}",
        "        cls.contract_hash, _ = asyncio.run(cls.deploy(str(path), account))",
    ]
    if log_checks:
        lines += [
            "",
            "    async def _read_logs(self):",
            "        # RPC completion and stdout delivery are independent. Send one",
            "        # read-only marker and wait until the SDK sees that line.",
            '        marker = "end-of-call-" + uuid4().hex',
            "        script = vm.ScriptBuilder()",
            "        script.emit_push(marker)",
            "        script.emit_syscall(vm.Syscalls.SYSTEM_RUNTIME_LOG)",
            "        async with NeoRpcClient(self.node.facade.rpc_host) as rpc:",
            "            response = await rpc.invoke_script(script.to_array())",
            '        self.assertEqual(response.state, "HALT")',
            "        while not self.runtime_logs or self.runtime_logs[-1].msg != marker:",
            "            await asyncio.sleep(0.001)",
            "        return [item.msg for item in self.runtime_logs[:-1]]",
        ]
    return "\n".join(lines + tests) + "\n"
