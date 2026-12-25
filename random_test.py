"""Property-based testing with random straight-line Qrisp programs.

Accepted programs: run with all monitors on, and compare with Qrisp's simulator.
Rejected programs: run unchecked, to see whether a monitor fires (the rule
prevented a real failure) or not (the rule is conservative there); also record
what Qrisp itself does with them.
"""
import io, contextlib, json, random, sys, time
from elab import check, elaborate_unchecked, QTypeError
from machine import Config, run, distribution, MonitorError
from qcore import QFloat


def rand_type(r):
    n = r.randint(1, 3); e = r.choice([0, 0, -1]); s = r.random() < 0.4
    return QFloat(n, e, s)


def rand_value(r, T):
    return r.choice(T.values())


def fmt(T):
    return f"QuantumFloat({T.n}, {T.e}, signed={T.signed})"


def gen(r):
    A, B = rand_type(r), rand_type(r)
    L = ["def main():",
         f"    a = {fmt(A)}", f"    b = {fmt(B)}",
         f"    a[:] = {rand_value(r, A)}", f"    b[:] = {rand_value(r, B)}"]
    na, nb = A.nq(), B.nq()
    q = lambda v, n: f"{v}[{r.randrange(n)}]"
    for _ in range(r.randint(0, 2)):
        L.append("    " + r.choice([f"h({q('a', na)})", f"h({q('b', nb)})", f"x({q('a', na)})",
                                    f"cx({q('a', na)}, {q('b', nb)})", f"z({q('b', nb)})"]))
    ops = []
    for k in range(r.randint(1, 2)):
        kind = r.choice(["+", "*", "==c", "<", "-"])
        if kind == "==c":
            L.append(f"    c{k} = (a == {rand_value(r, A)})")
        else:
            L.append(f"    c{k} = a {kind} b")
        ops.append(f"c{k}")
    # something that may or may not keep the computation valid
    tgt = r.choice(ops)
    act = r.choice(["none", "z", "h", "x", "cx_ctrl", "cx_tgt", "inplace", "inplace_self"])
    if act == "z":
        L.append(f"    z({tgt}[0])")
    elif act == "h":
        L.append(f"    h({tgt}[0])")
    elif act == "x":
        L.append(f"    x({tgt}[0])")
    elif act == "cx_ctrl":
        L.append(f"    cx({tgt}[0], a[0])")
    elif act == "cx_tgt":
        L.append(f"    cx(a[0], {tgt}[0])")
    elif act == "inplace" and B.e >= A.e:
        L.append("    a += b")
    elif act == "inplace_self":
        L.append("    a += a")
    if r.random() < 0.8:
        L.append(f"    {tgt}.uncompute()")
        ret = r.choice(["a", "b"] + [o for o in ops if o != tgt])
    else:
        ret = r.choice(["a", "b"] + ops)
    L.append(f"    return {ret}")
    return "\n".join(L) + "\n"


def run_qrisp(src):
    ns = {}
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        exec("from qrisp import *\n" + src, ns)
        res = ns["main"]().get_measurement()
    return {k: round(v, 6) for k, v in res.items()}


def close(d1, d2, tol=1e-4):
    g1 = {float(a): b for a, b in d1.items()}; g2 = {float(a): b for a, b in d2.items()}
    return all(abs(g1.get(x, 0) - g2.get(x, 0)) < tol for x in set(g1) | set(g2))


def main(N=150, seed=2026):
    r = random.Random(seed)
    stats = {"accepted": 0, "accepted_monitor_ok": 0, "agree_with_qrisp": 0, "disagree": [], "qrisp_error_on_accepted": [],
             "rejected": 0, "rejected_by_rule": {}, "rejected_monitor_fired": {}, "rejected_conservative": [],
             "qrisp_on_rejected": {}, "conservative_fires_in_superposition": 0, "monitor_checks": 0}
    t0 = time.time()
    for i in range(N):
        src = gen(r)
        try:
            instrs, eff = check(src)
        except QTypeError as ex:
            stats["rejected"] += 1
            stats["rejected_by_rule"][ex.rule] = stats["rejected_by_rule"].get(ex.rule, 0) + 1
            try:
                ins, viol = elaborate_unchecked(src)
                distribution(run(ins, Config()))
                stats["rejected_conservative"].append({"rule": ex.rule, "src": src})
                # same program with a and b in uniform superposition instead of fixed values
                sup = "\n".join("    h(a)" if l.startswith("    a[:]") else "    h(b)" if l.startswith("    b[:]") else l
                                for l in src.splitlines()) + "\n"
                try:
                    ins2, _ = elaborate_unchecked(sup)
                    distribution(run(ins2, Config()))
                except MonitorError:
                    stats["conservative_fires_in_superposition"] += 1
            except MonitorError as me:
                stats["rejected_monitor_fired"][me.prop] = stats["rejected_monitor_fired"].get(me.prop, 0) + 1
            except QTypeError:
                pass
            key = ex.rule
            d = stats["qrisp_on_rejected"].setdefault(key, {"raised": 0, "ran": 0})
            try:
                run_qrisp(src); d["ran"] += 1
            except Exception:
                d["raised"] += 1
            continue
        stats["accepted"] += 1
        try:
            branches = run(instrs, Config())
            ours = distribution(branches)
            stats["monitor_checks"] += sum(c.checks for _, c in branches)
            stats["accepted_monitor_ok"] += 1
        except MonitorError as me:
            stats.setdefault("accepted_monitor_failures", []).append({"src": src, "err": str(me)})
            continue
        try:
            theirs = run_qrisp(src)
        except Exception as ex:
            stats["qrisp_error_on_accepted"].append({"src": src, "err": f"{type(ex).__name__}: {ex}"[:200]})
            continue
        if close(ours, theirs):
            stats["agree_with_qrisp"] += 1
        else:
            stats["disagree"].append({"src": src, "ours": ours, "qrisp": theirs})
    stats["seconds"] = round(time.time() - t0, 1)
    json.dump(stats, open("random_results.json", "w"), indent=1, default=str)
    short = {k: (v if not isinstance(v, list) else len(v)) for k, v in stats.items()}
    print(json.dumps(short, indent=1))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 150)
