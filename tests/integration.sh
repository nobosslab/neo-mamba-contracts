#!/usr/bin/env bash
# Run in a disposable, offline Linux environment with local loopback available.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
sdk="$(cd "${1:?pass the pinned neo-mamba checkout}" && pwd)"
entry="$root/skills/neo-mamba-contracts/scripts/mamba.py"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export PYTHONPATH="$sdk${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1
python3 -c 'from neo3.sctesting import SmartContractTestCase'
cd "$work"
fixture() {
  local name="$1" source="$2"
  cp "$source.nef" "$work/$name.nef"
  cp "$source.manifest.json" "$work/$name.manifest.json"
  python3 "$entry" wrap "$name.manifest.json" --out "wrap_$name.py"
  python3 "$entry" test "$name.nef" --cases "$root/tests/$name.json" --out "test_$name.py"
}
fixture add "$sdk/examples/shared/deploy-update-destroy/contract_v1"
fixture token "$sdk/examples/shared/nep17-token/nep17token"
fixture logs "$sdk/tests/sctesting/runtimelog/resources/runtimelog_contract"

# Check the generated wrappers on an actual in-memory VM, separately from
# the generated tests that call SmartContractTestCase.call directly.
cat >test_wrapped.py <<'PY'
import asyncio
from pathlib import Path
from neo3.sctesting import SmartContractTestCase
from neo3.core import types
import wrap_add, wrap_token, wrap_logs


class TestWrappers(SmartContractTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        account = cls.node.wallet.account_get_by_label("committee")
        for name, module in (("token", wrap_token), ("add", wrap_add), ("logs", wrap_logs)):
            path = Path(__file__).resolve().parent / (name + ".nef")
            key, _ = asyncio.run(cls.deploy(str(path), account))
            setattr(cls, name, module.Contract(key))

    async def test_result_types(self):
        for call, want in [
            (self.add.add(40), 41),
            (self.token.decimals(), 8),
            (self.token.symbol(), "COZToken"),
            (self.token.total_supply(), 10**15),
            (self.token.balance_of(types.UInt160.zero()), 10**15),
            (self.token.balance_of(types.UInt160.from_string("0x" + "01" * 20)), 0),
            (self.logs.print_bytes(b"ok"), None),
        ]:
            with self.subTest(want=want):
                receipt = await self.facade.test_invoke(call)
                self.assertEqual(receipt.result, want)
                self.assertIs(type(receipt.result), type(want))
PY
timeout 75s python3 -m unittest discover -v
