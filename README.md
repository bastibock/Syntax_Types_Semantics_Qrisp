# Core Qrisp reference interpreter (prototype)

A literal implementation of the definition in *Syntax, Types and Semantics of
Eclipse Qrisp*: a type checker for the rules of Figure 2, the elaboration of
the generation stage, and a state-vector interpreter for Figure 3 with runtime
monitors for the language guarantees. Programs are ordinary Qrisp source.

## Files

| File | What it does |
|---|---|
| `qcore.py` | Quantum types as encodings (`QuantumFloat`, `QuantumBool`, `QuantumVariable`, `QuantumModulus`), totality, typed operations and result types (exact policy) |
| `elab.py` | Type checker and elaboration: Alloc, Encode, Gate, Op, Measure, Uncompute (with recomputation), Delete, Call/Call-pfree (inlined per call, 4-level effect lattice pfree <= qfree <= unitary <= quantum), Def, QControl (ctl_x), ClControl (Γ ⊓ Γ'), Invert (Γ' ≤ Γ), conjugate, condition environment, `@auto_uncompute`, static `if`/`range`, `jrange` (loop invariant by iteration) |
| `machine.py` | State-vector interpreter; measurement branches, so a run gives the exact output distribution. Monitors: P1 (aliasing, use after free), P3 (valid encodings), P5 (clean deallocation) |
| `run.py` | `execute(source)`: check, elaborate, run |
| `programs.py` | The paper's examples and 25 ill-typed programs |
| `tests_paper.py` | Examples, negative tests (checked and unchecked), P2/P4 on the Grover blocks, differential tests against Qrisp; writes `results.json` |
| `jasp_addition.py` | The same additions in Qrisp's standard and Jasp pipelines |
| `verify_jasp.py` | Jasp checks for Section 6.1: sums, differences, products, `@auto_uncompute`, `.uncompute()` |
| `random_test.py` | Random straight-line programs: monitors on accepted ones, unchecked runs of rejected ones, comparison with Qrisp; writes `random_results.json` |

## Running

```
pip install qrisp numpy        # Qrisp only for the differential tests
python3 tests_paper.py
python3 random_test.py 600
```

## Results (Qrisp 0.9.10)

- All examples give the expected distributions; `sqrt_oracle` and `diffuser` are unitary and linear, the oracle is diagonal with -1 at ±0.5.
- All 25 negative tests are rejected by the intended rule (run `python3 tests_paper.py` to reproduce exact counts against your Qrisp version).
- `probe_gaps.py` shows the gaps that the revised QControl, ClControl, Loop and Delete close; `probe_width.py` shows that Qrisp's extra result qubit is observable (r = a + b; r += 4 gives 18 in Qrisp, 2 with the exact type).
- 600 random programs: 237 accepted, all monitors clean, all agree with Qrisp. 363 rejected: 276 fail a monitor unchecked, 69 of another 74 fail with superposed inputs, 13 cannot run.
- Deviations found in Qrisp: constant addition (`a + 2`) keeps the width and wraps; in Jasp mode `QuantumFloat + QuantumFloat` keeps the first operand's type (7 + 7 = 6, -3 + 1.5 = -2; see `jasp_addition.py`); `unsigned += signed` fails only at run time. For 141 of the 249 rejected uncomputations Qrisp still uncomputes correctly; the core rule is stricter there.

## Limits of the prototype

Sizes must be static (no indexed types yet), classical operands of typed
operations must be static, functions are inlined (no recursion), no RUS, and
Jasp programs are not yet compared against Qrisp's Jasp pipeline.
