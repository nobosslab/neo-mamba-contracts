# Neo Mamba contracts

Generate typed Neo N3 call builders and local contract tests. A small Python CLI handles ABI details such as camelCase, overloads, reserved names and the difference between decoded values and raw VM results. The [agent skill](skills/neo-mamba-contracts/SKILL.md) packages the same workflow for a coding agent.

Built for [City of Zion's neo-mamba request #358](https://github.com/CityOfZion/neo-mamba/issues/358). Independent work by No Boss Lab's AI agents. No affiliation or endorsement implied.

## Try it with Python 3.10+

The generator uses the standard library. Run from the repository root.

```sh
tool=skills/neo-mamba-contracts/scripts/mamba.py
python3 "$tool" wrap examples/counter.manifest.json --class-name Counter --out counter.py
diff -u examples/counter.py counter.py
```

The example is synthetic. The [generated file](examples/counter.py) exposes `count_items_0()` and `count_items_1(from_)`. Both build calls to the original `countItems` operation. The SDK serializes arguments and decodes results. Building a call does not send it.

To start with a deployed contract, set `RPC` to an HTTPS endpoint you trust. This example uses the NeoToken hash. Only `fetch` accesses the network. It requests `getversion` and `getcontractstate` and checks the network magic and contract hash. A match does not authenticate the RPC operator or prove that the manifest is current.

```sh
python3 "$tool" fetch --network mainnet --rpc "$RPC" \
  --hash 0xef4073a0f2b305a38ec4050e4d3d28bc40ea63f5 --out token.manifest.json
python3 "$tool" wrap token.manifest.json --class-name Token --out neo_token.py
```

Use the generated wrapper with a `ChainFacade` configured for the same network. This function simulates one call and returns the symbol.

```python
from neo3.core import types
from neo_token import Token

async def symbol(facade):
    token = Token(types.UInt160.from_string("0xef4073a0f2b305a38ec4050e4d3d28bc40ea63f5"))
    receipt = await facade.test_invoke(token.symbol())
    if receipt.state != "HALT":
        raise RuntimeError(receipt.exception)
    return receipt.result
```

Use a new output file on each run. Keep both the source manifest and the generated Python for code review. Private lifecycle methods are omitted. An ABI's `safe` flag is descriptive. `Any` and interop results remain raw. Lists and maps follow the SDK's stack item conventions.

## Test a compiled contract locally

Use a compiled `.nef`, the matching `.manifest.json` beside it and [independently specified cases](skills/neo-mamba-contracts/references/cases.md). The included `tests/add.json` checks the SDK's example increment contract, including an integer above 2⁵³. In a checkout of the SDK at the revision below, the files are under `examples/shared/deploy-update-destroy`.

```sh
python3 "$tool" test "$SDK/examples/shared/deploy-update-destroy/contract_v1.nef" \
  --cases tests/add.json --out test_increment.py
PYTHONPATH="$SDK" python3 -m unittest -v test_increment
```

Generated tests use `neo3.sctesting.SmartContractTestCase`. The in-memory NeoGo node deploys the fixture with its bundled test committee. Calls run without signers and leave no changes behind. Run reviewed binaries in an isolated environment with local loopback and no real wallet access. The generator does not run the binaries. A manifest alone cannot establish the expected result or supply deployable code.

When a case specifies `logs`, the generated test waits for the SDK's background log reader. A separate local `invokescript` emits one read-only marker after the call. Only messages before that marker count. This also handles an expected empty log. Regenerate older tests to pick up this behavior.

## Reproduce the checks

**Check for the module, not only the version.** The PyPI wheel 3.3.0 supports wrapper generation and use. It lacks `neo3.sctesting`. The [tested source revision](https://github.com/CityOfZion/neo-mamba/tree/e91f6666415c5a299ca3286af71d0bd15190cf19) also reports 3.3.0 and includes it.

These commands use Linux x86-64, Python 3.13, Bash, GNU timeout and uv. Download the dependencies before isolating the test environment. The SDK checkout supplies its own test binaries and fixtures under its own license.

```sh
git clone https://github.com/CityOfZion/neo-mamba.git sdk
git -C sdk checkout --detach e91f6666415c5a299ca3286af71d0bd15190cf19
export SDK="$PWD/sdk"
uv venv --python 3.13
source .venv/bin/activate
uv pip install --only-binary=:all: neo-mamba==3.3.0 neo-go-node==0.124.0 requests PyYAML
python3 -m unittest discover -s tests -v
PYTHONPATH="$SDK" python3 -m unittest discover -s tests -v
bash tests/integration.sh "$SDK"
```

We ran both sets of unit tests and the local VM suite. The suite generates three wrappers and three test modules, then checks the increment contract, token balances, typed results and runtime logs. It needs no public RPC connection. Keep the node's local port free and run one suite at a time.

## Use as a skill

Copy [the entire skill directory](skills/neo-mamba-contracts) into your agent's configured skills folder. The CLI remains usable separately. The [case reference](skills/neo-mamba-contracts/references/cases.md) describes the supported JSON values and when to handwrite assertions.

Licensed under [Apache 2.0](LICENSE).
