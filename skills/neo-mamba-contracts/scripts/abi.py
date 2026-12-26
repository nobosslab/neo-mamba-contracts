"""Translate Neo N3 ABI signatures, independently of any installed SDK."""
from __future__ import annotations

import hashlib
import json
import keyword
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_BYTES = 2_097_152
# Python argument type, decoded result type, neo3.api.helpers.unwrap function.
# An untyped stack is not necessarily a Python value. Leave it available to callers.
RAW = "noderpc.ExecutionResultResponse"
TYPES = {
    "Boolean": ("bool", "bool", "as_bool"),
    "Integer": ("int", "int", "as_int"),
    "String": ("str", "str", "as_str"),
    "ByteArray": ("bytes", "bytes", "as_bytes"),
    "Signature": ("bytes", "bytes", "as_bytes"),
    "Hash160": ("types.UInt160", "types.UInt160", "as_uint160"),
    "Hash256": ("types.UInt256", "types.UInt256", "as_uint256"),
    "PublicKey": ("cryptography.ECPoint", "cryptography.ECPoint", "as_public_key"),
    "Array": ("list", "list", "as_list"),
    "Map": ("dict", "dict", "as_dict"),
    "Any": ("Any", RAW, None),
    "InteropInterface": ("Any", RAW, None),
    "Void": (None, "None", "as_none"),
}


def require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def parse_json(raw: bytes) -> Any:
    def pairs(xs):
        result = {}
        for key, value in xs:
            require(key not in result, f"duplicate JSON key {key!r}")
            result[key] = value
        return result

    def bad_number(value):
        raise ValueError(f"unsupported JSON number {value}")

    require(len(raw) <= MAX_BYTES, "input exceeds 2 MiB")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs, parse_constant=bad_number)


def read_json(path: Path) -> Any:
    with path.open("rb") as f:
        return parse_json(f.read(MAX_BYTES + 1))


def python_name(label: str, used: set[str], fallback: str) -> str:
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", label)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower() or fallback
    if name[0].isdigit():
        name = f"{fallback}_{name}"
    if keyword.iskeyword(name) or name in {"self", "cls"}:
        name += "_"
    candidate = name
    suffix = 2
    while candidate in used:
        candidate = f"{name}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


@dataclass(frozen=True)
class Method:
    operation: str
    python: str
    params: tuple[tuple[str, str], ...]
    returns: str
    safe: bool


def methods(doc: dict) -> list[Method]:
    require(isinstance(doc, dict) and isinstance(doc.get("abi"), dict), "expected a manifest with abi")
    rows = doc["abi"].get("methods")
    require(isinstance(rows, list) and rows, "abi.methods must be a non-empty list")
    result = []
    seen = set()
    for i, row in enumerate(rows):
        prefix = f"abi.methods[{i}]"
        require(isinstance(row, dict), f"{prefix} must be an object")
        op, params = row.get("name"), row.get("parameters")
        require(isinstance(op, str) and op and op.isprintable(), f"{prefix} has invalid name")
        require(isinstance(params, list), f"{prefix} has invalid parameters")
        arity = len(params)
        require((op, arity) not in seen, f"ambiguous {op!r} with {arity} argument(s)")
        seen.add((op, arity))
        returns = row.get("returntype")
        require(isinstance(returns, str) and returns in TYPES, f"{op!r} has unknown return type")
        require(type(row.get("safe")) is bool, f"{prefix}.safe must be true or false")
        parsed = []
        used: set[str] = set()
        for j, p in enumerate(params):
            require(isinstance(p, dict), f"bad parameter {j} on {op!r}")
            kind = p.get("type")
            label = p.get("name")
            require(isinstance(kind, str) and kind in TYPES and kind != "Void",
                    f"{op!r} parameter {j} has unknown or void type")
            require(isinstance(label, str), f"{op!r} parameter {j} needs a name")
            parsed.append((python_name(label, used, f"arg{j}"), kind))
        if not op.startswith("_"):  # VM hooks such as _deploy aren't public calls.
            result.append((op, tuple(parsed), returns, row["safe"]))
    require(result, "manifest exposes no callable methods")
    counts = Counter(op for op, *_ in result)
    names: set[str] = set()
    out = []
    for op, args, returns, safe in sorted(result, key=lambda x: (x[0], len(x[1]))):
        label = f"{op}_{len(args)}" if counts[op] > 1 else op
        out.append(Method(op, python_name(label, names, "method"), args, returns, safe))
    return out


def abi_digest(doc: dict) -> str:
    encoded = json.dumps(doc["abi"], sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def wrapper(doc: dict, class_name: str) -> str:
    require(re.fullmatch(r"[A-Z][A-Za-z0-9_]*", class_name) and not keyword.iskeyword(class_name),
            "class name must be a Python identifier starting with A-Z")
    require(class_name not in {"Any", "GenericContract", "ContractMethodResult"},
            "class name conflicts with an import")
    api = methods(doc)
    used = {TYPES[m.returns][1] for m in api}
    used.update(TYPES[kind][0] for m in api for _, kind in m.params)
    lines = [
        f'"""Generated by neo-mamba-contracts. ABI SHA256 {abi_digest(doc)}."""',
        "from __future__ import annotations",
        "",
    ]
    if "Any" in used:
        lines += ["from typing import Any", ""]
    if RAW in used:
        lines.append("from neo3.api import noderpc")
    if any(TYPES[m.returns][2] for m in api):
        lines.append("from neo3.api.helpers import unwrap as _unwrap")
    lines += [
        "from neo3.api.wrappers import ContractMethodResult as _Result, GenericContract",
        "from neo3.core import types" + (", cryptography" if "cryptography.ECPoint" in used else ""),
        "",
        "",
        f"class {class_name}:",
        '    """Build calls for ChainFacade. Construction never sends a transaction."""',
        "",
        "    def __init__(self, contract_hash: types.UInt160):",
        "        self._contract = GenericContract(contract_hash)",
    ]
    for m in api:
        args = ", ".join(["self"] + [f"{p}: {TYPES[t][0]}" for p, t in m.params])
        binds = ", [" + ", ".join(p for p, _ in m.params) + "]" if m.params else ""
        _, ret, decoder = TYPES[m.returns]
        note = f"{m.operation}/{len(m.params)}. ABI safe={m.safe}. " + (
            f"Decode {m.returns}." if decoder else f"Keep raw {m.returns} result."
        )
        expr = f"self._contract.call_function({ascii(m.operation)}{binds})"
        lines += ["", f"    def {m.python}({args}) -> _Result[{ret}]:", f"        {ascii(note)}"]
        if decoder:
            lines += [f"        _call = {expr}", f"        return _Result(_call.script, _unwrap.{decoder})"]
        else:
            lines.append(f"        return {expr}")
    return "\n".join(lines) + "\n"
