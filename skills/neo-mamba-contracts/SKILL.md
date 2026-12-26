---
name: neo-mamba-contracts
description: Generate typed neo-mamba Python call builders from a Neo N3 manifest or a public script hash, and create local neo3.sctesting tests from a compiled NEF and expected results.
---

# Neo Mamba contracts

Use `scripts/mamba.py` from this skill directory. The generator needs Python 3.10+ and the standard library. Run the generated modules in the project's SDK environment. Check imports directly. The published 3.3.0 wheel and newer sources can report the same version while only the latter includes `neo3.sctesting`.

## Generate a wrapper

Prefer the manifest supplied by the developer. If they give a script hash, confirm mainnet or testnet and use their chosen public HTTPS RPC endpoint. A fetch checks network magic and contract hash before saving the returned manifest.

```sh
python3 scripts/mamba.py fetch --network mainnet --rpc "$RPC" --hash "$HASH" --out token.manifest.json
python3 scripts/mamba.py wrap token.manifest.json --class-name Token --out neo_token.py
```

The Python method name is normalized. The call uses the original ABI name. Overloads have arity suffixes. Methods starting with an underscore are VM hooks and are omitted. Inspect the generated signatures. The `safe` flag is a declaration by the contract.

Instantiate the wrapper with a `neo3.core.types.UInt160`. It builds a `ContractMethodResult`. Pass it to `await facade.test_invoke(...)` to simulate when requested. Check the receipt state before using its result. `Any` and `InteropInterface` results stay raw. Generating a wrapper authorizes no transaction.

## Generate local tests

Pair `X.nef` with `X.manifest.json` in the same folder. Look for an existing test vector, source invariant or spec with an independently known expected value. If only a manifest exists, generate the wrapper and identify the missing inputs for runtime tests. Avoid manufacturing expectations from observed results.

Read [the case format](references/cases.md) for value encodings, assertions and limitations.

```sh
python3 scripts/mamba.py test X.nef --cases examples.json --out test_x.py
python3 -m unittest -v test_x
```

Run only in a disposable local environment that allows loopback and has no access to real wallets. The SDK starts a local in-memory NeoGo node and deploys the fixture using its bundled test committee. Tests call methods without signers and do not persist state between calls. Run classes serially because the node uses a fixed local port.

All outputs must be new paths. For a regeneration, use a temporary file next to the intended destination and review the diff. State which modules were generated, which tests actually ran and any unsupported assertions.
