# Case files

Pass a JSON array with one object per independent call. All cases share one freshly deployed contract. The SDK simulates each call on the same initial state.

```json
[
  {"name":"increment", "method":"add", "args":[41], "expect":42, "events":[]}
]
```

- `method` names the operation in the ABI. Use its original spelling and capitalization. Parameter order and count select the overload.
- `args` is an array, even for zero arguments. `expect` is required. `name` gives the test a readable suffix.
- `logs` compares the ordered list of runtime log strings. `events` compares the ordered list of notification names. Omit a field to leave it unchecked. An empty array requires no events or logs of that kind.

The SDK reads runtime logs on a separate thread. A successful RPC can return before the last line arrives. Cases with `logs` send a separate local, read-only `System.Runtime.Log` marker. They wait up to three seconds for that marker and compare only earlier messages, including when the expected list is empty. The marker does not call the target contract. Event assertions use the RPC response directly.

| ABI type | JSON representation |
| --- | --- |
| Boolean, Integer, String | Matching JSON type. Integers must fit in a signed 256-bit value. Use base units. |
| ByteArray, Signature | `0x` followed by pairs of hex digits. |
| Hash160, Hash256 | Display-order `0x` hash of 40 or 64 hex digits. A wallet address is a different representation. |
| Void | `null` in `expect`. |
| Array, Map, Any arguments | Lists, string-keyed objects, strings, integers, booleans and null. Nested strings stay strings. |

Write a custom test for PublicKey, InteropInterface, structured results, raw stacks, nested byte strings, event payloads, faults, witnesses or state transitions. The generator reports unsupported conversions. Supply a fixture deployable with the SDK's default deployment data. A NEF header check cannot establish what a binary does.

Use `SmartContractTestCase.call` with a `return_type` and unpack its two values, the decoded result and notifications. For committed local state changes the SDK accepts `signing_accounts`. The generator leaves these out. Keep simulated reads and signed fixture writes distinct when extending a test.
