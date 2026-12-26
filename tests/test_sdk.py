"""Exercise generated scripts with the installed SDK, without an RPC connection."""
import sys
import typing
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "neo-mamba-contracts" / "scripts"))
import abi

try:
    from neo3.api.wrappers import GenericContract
    from neo3.core import types
except ModuleNotFoundError as e:
    if e.name != "neo3":
        raise
    raise unittest.SkipTest("neo-mamba is not installed")


def sample(operation, names=(), returns="Integer"):
    params = [{"name": x, "type": "Integer"} for x in names]
    return {"name": operation, "parameters": params, "returntype": returns, "safe": True}


def build(*rows):
    # Only hand-authored test data is used for these executable round trips.
    namespace = {}
    code = abi.wrapper({"abi": {"methods": list(rows)}}, "Counter")
    exec(compile(code, "<own test fixture>", "exec"), namespace)
    return namespace, namespace["Counter"](types.UInt160.zero())


class SDK(unittest.TestCase):
    def test_wire_equivalence(self):
        names = ["from", "_", "x", "x", "self", "class", "1st", "a-b"]
        _, w = build(sample("countItems", names), sample("countItems"))
        ref = GenericContract(types.UInt160.zero())
        args = list(range(8))
        self.assertEqual(w.count_items_0().script, ref.call_function("countItems").script)
        self.assertEqual(w.count_items_8(*args).script, ref.call_function("countItems", args).script)

    def test_data_stays_data(self):
        name = "odd.'-name()# 界"
        _, w = build(sample(name))
        self.assertEqual(w.odd_name().script, GenericContract(types.UInt160.zero()).call_function(name).script)

    def test_all_return_conversions(self):
        for kind, (_, _, converter) in abi.TYPES.items():
            with self.subTest(kind=kind):
                ns, w = build(sample("method", returns=kind))
                typing.get_type_hints(w.method, globalns=ns)
                proc = w.method().execution_processor
                self.assertEqual(None if proc is None else proc.__name__, converter)


if __name__ == "__main__":
    unittest.main()
