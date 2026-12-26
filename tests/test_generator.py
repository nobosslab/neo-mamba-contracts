"""Pure Python generator checks. Use test_sdk for the real SDK boundary."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "neo-mamba-contracts" / "scripts"))
import abi
import mamba
import vectors


def row(name, *types, returns="Integer"):
    return {"name": name, "parameters": [{"name": "x", "type": t} for t in types],
            "returntype": returns, "safe": True, "offset": 1}


def manifest(*rows):
    return {"name": "Example", "abi": {"methods": list(rows), "events": []}}


class Names(unittest.TestCase):
    def test_keywords_overloads_and_collisions(self):
        doc = manifest(row("GETValue"), row("getValue"), row("get_value"),
                       row("read"), row("read", "String", "ByteArray"),
                       row("def"), row("123"), row("🌕"), row("_deploy"))
        first = abi.methods(doc)
        names = {m.python for m in first}
        self.assertEqual(len(names), 8)
        self.assertTrue({"read_0", "read_2", "def_", "method_123"} <= names)
        self.assertEqual(dict(next(m for m in first if m.python == "read_2").params),
                         {"x": "String", "x_2": "ByteArray"})
        doc["abi"]["methods"].reverse()
        self.assertEqual(first, abi.methods(doc))

    def test_reject_ambiguous_dispatch(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            abi.methods(manifest(row("lookup", "Integer"), row("lookup", "String")))

    def test_reject_bad_descriptors(self):
        for bad in (None, {}, {"abi": {}}, manifest(), manifest(None), manifest(row("_deploy")),
                    manifest(row("f", "Void")), manifest(row("f", returns="Unknown")),
                    manifest(dict(row("x"), safe=1)), manifest(dict(row("f"), parameters="x"))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                abi.methods(bad)

    def test_class_names_and_literal_operations(self):
        doc = manifest(row("weird 'quotes' # / unusual::name"))
        for bad in ("not valid", "None", "Any", "GenericContract", "test", "A()"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                abi.wrapper(doc, bad)
        compile(abi.wrapper(doc, "Store"), "wrapper", "exec")

    def test_reject_duplicate_keys_and_infinite_values(self):
        for raw in (b'{"x":0,"x":1}', b'[NaN]', b'[-Infinity]', b' ' * (abi.MAX_BYTES + 1)):
            with self.assertRaises(ValueError):
                abi.parse_json(raw)


class CaseFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.nef = self.root / "example.nef"
        self.nef.write_bytes(b"NEF3")  # syntax-only fixture, no deployment
        self.manifest = self.nef.with_suffix(".manifest.json")
        self.manifest.write_text(json.dumps(manifest(row("f", "Integer"), row("g", returns="Map"))))
        self.out = self.root / "test_local.py"
        self.valid = {"method": "f", "args": [7], "expect": 8}

    def test_valid(self):
        cases = [self.valid, dict(self.valid, logs=["a'b\n"], events=["Transfer"])]
        compile(vectors.test_module(self.nef, cases, self.out), str(self.out), "exec")

    def test_log_delivery_barrier_is_opt_in(self):
        events = vectors.test_module(self.nef, [dict(self.valid, events=[])], self.out)
        self.assertNotIn("NeoRpcClient", events)
        cases = [dict(self.valid, logs=[]), dict(self.valid, logs=["ok"])]
        logs = vectors.test_module(self.nef, cases, self.out)
        self.assertEqual(logs.count("async def _read_logs("), 1)
        self.assertEqual(logs.count("await asyncio.wait_for(self._read_logs(), timeout=3)"), 2)
        self.assertIn("return [item.msg for item in self.runtime_logs[:-1]]", logs)
        compile(logs, str(self.out), "exec")

    def test_bad_values_fail_before_writing(self):
        for edit in ({"expect": True}, {"args": ["1"]}, {"args": [False]}, {"args": []},
                     {"args": [2**255]}, {"args": [1.1]}, {"events": [2]}, {"method": "_deploy"},
                     {"args": [], "method": "g"}, {"method": "unknown"}, {"expected": 8}):
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "case 1"):
                vectors.test_module(self.nef, [dict(self.valid, **edit)], self.out)

    def test_bad_nef(self):
        self.nef.write_bytes(b"NOPE")
        with self.assertRaisesRegex(ValueError, "NEF3"):
            vectors.test_module(self.nef, [self.valid], self.out)

    def test_typed_literals(self):
        self.assertEqual(vectors.literal("0x00ff", "ByteArray"), repr(b"\x00\xff"))
        self.assertEqual(vectors.literal(None, "Void"), "None")
        for bad, kind in [(None, "Integer"), ("0xff", "Hash160"), ("0x1", "ByteArray"),
                          ([], "String"), (None, "PublicKey"), (True, "Integer")]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                vectors.literal(bad, kind)

    def test_no_overwrite(self):
        args = ["wrap", str(self.manifest), "--out", str(self.out)]
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, mamba.run(args))
            self.out.write_text("edited")
            self.assertEqual(1, mamba.run(args))
        self.assertEqual("edited", self.out.read_text())

    def test_json_is_never_evaluated(self):
        cases = self.root / "cases.json"
        cases.write_text('[{"method":"f","args":[1]}]')
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(1, mamba.run(["test", str(self.nef), "--cases", str(cases),
                                           "--out", str(self.out)]))
        self.assertFalse(self.out.exists())


class Rpc(unittest.TestCase):
    contract = "0x" + "ab" * 20
    endpoint = "https://rpc.example.invalid/"

    def replay(self, magic=860833102, contract=contract, error=False):
        seen = []

        def send(req, timeout):
            request = json.loads(req.data)
            seen.append((request["method"], request["params"]))
            self.assertEqual(req.full_url, self.endpoint)
            data = ({"protocol": {"network": magic}} if len(seen) == 1 else
                    {"hash": contract, "manifest": manifest(row("read"))})
            envelope = {"jsonrpc": "2.0", "id": request["id"], "result": data}
            if error:
                envelope["error"] = {"code": -1}
            return io.BytesIO(json.dumps(envelope).encode())

        with patch("mamba.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = send
            result = mamba.fetch(self.endpoint, "mainnet", self.contract)
        self.assertEqual(seen, [("getversion", []), ("getcontractstate", [self.contract])])
        return result

    def test_read_only(self):
        self.assertEqual(self.replay(), manifest(row("read")))

    def test_wrong_network_contract_or_error(self):
        for opts in ({"magic": 1}, {"contract": "0x"+"cd"*20}, {"error": True}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.replay(**opts)

    def test_reject_ambiguous_endpoint(self):
        for url in ("http://example.invalid", "https://user@example.invalid", "https://rpc.invalid/?key=x"):
            with self.assertRaises(ValueError):
                mamba.fetch(url, "mainnet", self.contract)
        with self.assertRaises(ValueError):
            mamba.fetch(self.endpoint, "mainnet", "short")
        with self.assertRaises(ValueError):
            mamba.NoRedirect().redirect_request()


if __name__ == "__main__":
    unittest.main()
