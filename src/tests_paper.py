"""Validation of the five language guarantees and differential testing against Qrisp."""
import json, sys, time
import numpy as np
import programs as P
from elab import check, elaborate_unchecked, QTypeError, Checker, EFFECT_NAME
from machine import Config, run, distribution, MonitorError, _front, _back, step
from run import execute

results = {"examples": [], "negative": [], "properties": [], "differential": []}


def close(d1, d2, tol=1e-6):
    k = set(map(float, d1)) | set(map(float, d2))
    g1 = {float(a): b for a, b in d1.items()}; g2 = {float(a): b for a, b in d2.items()}
    return all(abs(g1.get(x, 0) - g2.get(x, 0)) < tol for x in k)


# ---------------------------------------------------------------- 1. examples
expect = {
    "a + b": (P.ADD, {6: 0.5, 7: 0.5}),
    "Jasp: measure + classical control": (P.JASP, {0: .125, 1: .125, 2: .125, 3: .125, 5: .25, 6: .125, 7: .125}),
}
for name, (src, exp) in expect.items():
    d, eff, nchk = execute(src)
    results["examples"].append({"name": name, "ok": close(d, exp), "dist": d, "monitor_checks": nchk})
dg, _, n1 = execute(P.GROVER)
dl, _, n2 = execute(P.LIFTED_CALL)
p_marked = dg.get(0.5, 0) + dg.get(-0.5, 0)
results["examples"].append({"name": "Grover, one iteration", "ok": abs(p_marked - np.sin(3 * np.arcsin(np.sqrt(2 / 16))) ** 2) < 1e-6,
                            "p_solutions": round(p_marked, 6), "monitor_checks": n1})
results["examples"].append({"name": "Grover via a pfree call (Call-pfree + recomputation)", "ok": close(dg, dl), "monitor_checks": n2})
de, _, _ = execute(P.CONTROLLED_ENCODE)
results["examples"].append({"name": "encode under quantum control, then uncompute (QControl lifts the computation)", "ok": close(de, {1: .5, 4: .5}), "dist": de})
dj, _, _ = execute(P.LOOP_KEEPS)
results["examples"].append({"name": "jrange with a permeable body keeps a computation", "ok": close(dj, {3: 1.0}), "dist": dj})
dc, _, _ = execute(P.CONDITION)
results["examples"].append({"name": "condition environment", "ok": close(dc, {0: .75, 3: .25}), "dist": dc})

# ---------------------------------------------------------------- 2. negative tests
for name, (src, rule, prop) in P.NEGATIVE.items():
    entry = {"name": name, "expected_rule": rule}
    try:
        check(src)
        entry.update(rejected=False, ok=False)
    except QTypeError as ex:
        entry.update(rejected=True, rule=ex.rule, message=str(ex), ok=(ex.rule == rule))
    if prop:
        try:
            instrs, viol = elaborate_unchecked(src)
            distribution(run(instrs, Config()))
            entry["unchecked"] = "ran without a monitor failure"
            entry["ok"] = False
        except MonitorError as ex:
            entry["unchecked"] = f"monitor {ex.prop} fired: {ex}"
            entry["ok"] = entry["ok"] and ex.prop == prop
        except QTypeError as ex:
            entry["unchecked"] = f"cannot be elaborated even unchecked: {ex}"
    results["negative"].append(entry)


# ---------------------------------------------------------------- 3. properties of blocks
def block_matrix(src, nq):
    """Matrix of main's body after its first allocation, acting on that register."""
    instrs, eff = check(src)
    cols = []
    for b in range(2 ** nq):
        cfg = Config()
        step(instrs[0], cfg, ())
        q = cfg.layout[instrs[0][1]]
        flat, pos = _front(cfg, q[::-1]); flat[:] = 0; flat[b] = 1; _back(cfg, flat, pos)
        out = run(instrs[1:], cfg)
        assert len(out) == 1
        c = out[0][1]
        assert c.axes == q, "block left qubits allocated"
        flat, _ = _front(c, q[::-1])
        cols.append(flat[:, 0].copy())
    return np.array(cols).T, eff


for fname in ["sqrt_oracle", "diffuser"]:
    src = P.GROVER_FUNCS + f"\ndef main():\n    qf = QuantumFloat(3, -1, signed=True)\n    {fname}(qf)\n"
    U, eff = block_matrix(src, 4)
    unitary = np.allclose(U.conj().T @ U, np.eye(16))
    perm = all(np.count_nonzero(np.abs(U[:, j]) > 1e-9) == 1 for j in range(16))
    rng = np.random.default_rng(1)
    psi = rng.normal(size=16) + 1j * rng.normal(size=16); psi /= np.linalg.norm(psi)
    # P2: run on a superposition and compare with the linear combination of columns
    instrs, _ = check(src)
    cfg = Config(); step(instrs[0], cfg, ()); q = cfg.layout[instrs[0][1]]
    flat, pos = _front(cfg, q[::-1]); flat[:, 0] = psi; _back(cfg, flat, pos)
    c = run(instrs[1:], cfg)[0][1]; out, _ = _front(c, q[::-1])
    linear = np.allclose(out[:, 0], U @ psi)
    diag = np.round(np.diag(U).real, 6).tolist() if fname == "sqrt_oracle" else None
    results["properties"].append({"block": fname, "effect": EFFECT_NAME[eff],
                                  "P4_unitary": bool(unitary), "P4_phase_permutation": bool(perm),
                                  "P2_linear": bool(linear), "oracle_diagonal": diag})

# P2: fan-out copies basis values only: qf stays entangled with c (purity < 1)
instrs, _ = check(P.FANOUT)
c = run(instrs[:-1], Config())[0][1]
qa = c.layout[[i for i in instrs if i[0] == "alloc"][0][1]]
flat, _ = _front(c, qa[::-1])
rho = flat @ flat.conj().T
results["properties"].append({"block": "c = qf + 0 (fan-out)", "purity_of_qf": round(float(np.real(np.trace(rho @ rho))), 6),
                              "P2_no_clone": bool(np.real(np.trace(rho @ rho)) < 0.99)})


# ---------------------------------------------------------------- 4. differential testing against Qrisp
def run_qrisp(src):
    import qrisp
    ns = {}
    exec("from qrisp import *\n" + src, ns)
    qv = ns["main"]()
    return qv.get_measurement()

import io, contextlib
for name, src in [("a + b", P.ADD), ("Grover, one iteration", P.GROVER), ("condition environment", P.CONDITION),
                  ("Grover via a pfree call", P.LIFTED_CALL), ("u3(7) + 2", P.CONST_ADD), ("fan-out c = qf + 0", P.FANOUT)]:
    ours, _, _ = execute(src)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            theirs = run_qrisp(src)
        theirs = {k: round(v, 6) for k, v in theirs.items()}
        results["differential"].append({"program": name, "agree": close(ours, theirs, 1e-4), "ours": ours, "qrisp": theirs})
    except Exception as ex:
        results["differential"].append({"program": name, "agree": None, "ours": ours, "qrisp_error": f"{type(ex).__name__}: {ex}"[:200]})

json.dump(results, open("results.json", "w"), indent=1, default=str)
for sec, items in results.items():
    print(f"== {sec}")
    for it in items:
        print("  ", {k: v for k, v in it.items() if k not in ("dist", "ours", "qrisp", "message")})
