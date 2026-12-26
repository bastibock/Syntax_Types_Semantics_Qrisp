"""State-vector execution of elaborated core programs (Figure 3), with runtime
monitors for the language guarantees:
  P1 no aliasing / no use after free, P3 valid values, P5 clean deallocation.
Measurement branches, so a run returns the exact output distribution.
"""
import ast
import copy
from fractions import Fraction
import numpy as np
from qcore import QBool, apply_op

EPS = 1e-9


class MonitorError(Exception):
    """A runtime check failed: the property the type system should guarantee is violated."""
    def __init__(self, prop, msg):
        super().__init__(f"[{prop}] {msg}")
        self.prop = prop


S2 = 1 / np.sqrt(2)
def _p(phi): return np.diag([1, np.exp(1j * phi)])
GATES = {
    "x": lambda: np.array([[0, 1], [1, 0]], complex),
    "y": lambda: np.array([[0, -1j], [1j, 0]], complex),
    "z": lambda: np.diag([1, -1]).astype(complex),
    "h": lambda: S2 * np.array([[1, 1], [1, -1]], complex),
    "s": lambda: _p(np.pi / 2), "s_dg": lambda: _p(-np.pi / 2),
    "t": lambda: _p(np.pi / 4), "t_dg": lambda: _p(-np.pi / 4),
    "p": _p,
    "rz": lambda th: np.diag([np.exp(-1j * th / 2), np.exp(1j * th / 2)]),
    "rx": lambda th: np.array([[np.cos(th / 2), -1j * np.sin(th / 2)], [-1j * np.sin(th / 2), np.cos(th / 2)]]),
    "ry": lambda th: np.array([[np.cos(th / 2), -np.sin(th / 2)], [np.sin(th / 2), np.cos(th / 2)]], complex),
    "cx": lambda: np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1], [0, 0, 1, 0]], complex),
    "cz": lambda: np.diag([1, 1, 1, -1]).astype(complex),
    "cp": lambda phi: np.diag([1, 1, 1, np.exp(1j * phi)]),
    "swap": lambda: np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], complex),
}


class Config:
    def __init__(self):
        self.state = np.array(1.0 + 0j)
        self.axes = []          # qubit id of each axis
        self.layout = {}        # quantum var -> list of qubit ids (LSB first)
        self.types = {}         # quantum var -> QType
        self.store = {}         # classical var -> value
        self.next_id = 0
        self.ret = None
        self.checks = 0

    def clone(self):
        c = copy.copy(self)
        c.state = self.state.copy()
        c.axes = list(self.axes)
        c.layout = dict(self.layout)
        c.types = dict(self.types)
        c.store = dict(self.store)
        return c


def ev(expr, store):
    if expr is None:
        return None
    if isinstance(expr, (int, float, bool)):
        return expr
    e = ast.fix_missing_locations(ast.Expression(expr))
    return eval(compile(e, "<expr>", "eval"), {}, dict(store))


# ------------------------------------------------------------------ helpers

def _front(cfg, qids):
    pos = [cfg.axes.index(q) for q in qids]
    arr = np.moveaxis(cfg.state, pos, list(range(len(pos))))
    return arr.reshape((2 ** len(qids), -1)), pos


def _back(cfg, flat, pos):
    shape = (2,) * len(cfg.axes)
    arr = flat.reshape(shape) if shape else flat.reshape(())
    cfg.state = np.moveaxis(arr, list(range(len(pos))), pos)


def _bits_of(idx, j, L):
    return (idx >> (L - 1 - j)) & 1


def qubits(cfg, var):
    if var not in cfg.layout:
        raise MonitorError("P1", f"use of freed or unknown variable {var}")
    return cfg.layout[var]


def check_valid(cfg, var):
    """P3: the state of a variable lies in the span of valid encodings."""
    T = cfg.types[var]
    cfg.checks += 1
    if T.total:
        return
    q = cfg.layout[var]
    flat, pos = _front(cfg, q)
    for idx in range(flat.shape[0]):
        bits = sum(_bits_of(idx, j, len(q)) << j for j in range(len(q)))
        if T.dec(bits) is None and np.linalg.norm(flat[idx]) > 1e-7:
            raise MonitorError("P3", f"{var} has amplitude on bit string {bits}, which encodes no value of {T}")


# ------------------------------------------------------------------ primitives

def alloc(cfg, var, T):
    if var in cfg.layout:
        raise MonitorError("P1", f"{var} allocated twice")
    ids = list(range(cfg.next_id, cfg.next_id + T.nq()))
    cfg.next_id += T.nq()
    for _ in ids:
        cfg.state = np.multiply.outer(cfg.state, np.array([1, 0], complex))
    cfg.axes += ids
    cfg.layout[var] = ids
    cfg.types[var] = T


def free(cfg, var):
    """P5: a register is released only if it is |0...0> and unentangled."""
    q = qubits(cfg, var)
    cfg.checks += 1
    for qid in q:
        ax = cfg.axes.index(qid)
        one = np.take(cfg.state, 1, axis=ax)
        if np.linalg.norm(one) > 1e-7:
            raise MonitorError("P5", f"freeing {var}, but it is not |0> (weight {np.linalg.norm(one)**2:.3f} on |1>)")
        cfg.state = np.take(cfg.state, 0, axis=ax)
        cfg.axes.pop(ax)
    del cfg.layout[var]
    del cfg.types[var]


def apply_matrix(cfg, U, qids, controls=()):
    allq = list(controls) + list(qids)
    if len(set(allq)) != len(allq):
        raise MonitorError("P1", f"gate on repeated qubits {allq}")
    cfg.checks += 1
    flat, pos = _front(cfg, allq)
    c, k = len(controls), len(qids)
    flat = flat.reshape((2 ** c, 2 ** k, -1))
    flat[-1] = np.tensordot(U, flat[-1], axes=(1, 0))
    _back(cfg, flat.reshape((2 ** (c + k), -1)), pos)


def apply_perm(cfg, regs, fn, controls=()):
    """Permutation of basis states. regs: list of (var, qubit list); fn maps a
    tuple of register bit values to new bit values (only where controls are 1)."""
    allq = list(controls) + [q for _, qs in regs for q in qs]
    if len(set(allq)) != len(allq):
        raise MonitorError("P1", f"typed operation on repeated qubits {allq}")
    flat, pos = _front(cfg, allq)
    L, c = len(allq), len(controls)
    new = np.zeros_like(flat)
    widths = [len(qs) for _, qs in regs]
    for idx in range(2 ** L):
        if c and any(_bits_of(idx, j, L) == 0 for j in range(c)):
            new[idx] = flat[idx]
            continue
        vals, j = [], c
        for w in widths:
            vals.append(sum(_bits_of(idx, j + b, L) << b for b in range(w)))
            j += w
        out = fn(tuple(vals))
        nidx = idx & ~((1 << (L - c)) - 1) if c else 0
        if c:
            nidx = idx >> (L - c) << (L - c)
        j = c
        for w, v in zip(widths, out):
            for b in range(w):
                if (v >> b) & 1:
                    nidx |= 1 << (L - 1 - (j + b))
            j += w
        new[nidx] += flat[idx]
    _back(cfg, new, pos)


# ------------------------------------------------------------------ execution

def run(instrs, cfg, controls=()):
    """Run a list of instructions on one configuration; returns [(p, cfg)]."""
    branches = [(1.0, cfg)]
    for ins in instrs:
        nxt = []
        for p, c in branches:
            if c.ret is not None:
                nxt.append((p, c)); continue
            for p2, c2 in step(ins, c, controls):
                if p * p2 > 1e-12:
                    nxt.append((p * p2, c2))
        branches = nxt
    return branches


def step(ins, cfg, controls):
    kind = ins[0]
    if kind == "alloc":
        alloc(cfg, ins[1], ins[2]); return [(1.0, cfg)]
    if kind == "free":
        free(cfg, ins[1]); return [(1.0, cfg)]
    if kind == "encode":
        var, val = ins[1], ev(ins[2], cfg.store)
        T = cfg.types[var]
        try:
            pattern = T.enc(val)
        except ValueError as ex:
            raise MonitorError("P3", f"encoding {val} into {var}: {ex}")
        apply_perm(cfg, [(var, qubits(cfg, var))], lambda v: (v[0] ^ pattern,), controls)
        return [(1.0, cfg)]
    if kind == "gate":
        name, refs, params = ins[1], ins[2], [ev(p, cfg.store) for p in ins[3]]
        qids = []
        for var, idx in refs:
            q = qubits(cfg, var)
            i = ev(idx, cfg.store)
            if not (isinstance(i, int) and 0 <= i < len(q)):
                raise MonitorError("P1", f"qubit index {i} out of range for {var} ({len(q)} qubits)")
            qids.append(q[i])
        apply_matrix(cfg, GATES[name](*params), qids, controls)
        for var, _ in refs:
            check_valid(cfg, var)
        return [(1.0, cfg)]
    if kind == "op":
        z, op, args = ins[1], ins[2], ins[3]
        regs, getters = [], []
        for a in args:
            if a[0] == "q":
                if a[1] not in [r[0] for r in regs]:
                    regs.append((a[1], qubits(cfg, a[1])))
                k = [r[0] for r in regs].index(a[1])
                T = cfg.types[a[1]]
                getters.append(lambda v, k=k, T=T: T.dec(v[k]))
            else:
                val = ev(a[1], cfg.store)
                getters.append(lambda v, val=val: val)
        regs.append((z, qubits(cfg, z)))
        Tz = cfg.types[z]

        def fn(v):
            vals = [g(v) for g in getters]
            if any(x is None for x in vals):      # invalid input encodings: leave unchanged
                return v
            r = apply_op(op, vals[0], vals[1])
            try:
                pat = Tz.enc(r)
            except ValueError:
                raise MonitorError("P3", f"result {r} of {op} does not fit {Tz}")
            return v[:-1] + (v[-1] ^ pat,)
        apply_perm(cfg, regs, fn, controls)
        return [(1.0, cfg)]
    if kind == "iadd":
        x, sign, a = ins[1], ins[2], ins[3]
        T = cfg.types[x]
        regs = [(x, qubits(cfg, x))]
        if a[0] == "q":
            regs.append((a[1], qubits(cfg, a[1])))
            Ta = cfg.types[a[1]]
            get = lambda v: Ta.dec(v[1])
        else:
            val = ev(a[1], cfg.store); get = lambda v: val
            if Fraction(val) / Fraction(2) ** T.e != int(Fraction(val) / Fraction(2) ** T.e):
                raise MonitorError("P3", f"in-place operand {val} does not lie on the grid of {T}")
        mod = 2 ** T.nq()

        def fn(v):
            k = round(get(v) / 2 ** T.e)
            nk = (v[0] + (k if sign == "+" else -k)) % mod      # wraps, as Qrisp's in-place ops
            return (nk,) + v[1:]
        apply_perm(cfg, regs, fn, controls)
        return [(1.0, cfg)]
    if kind == "measure":
        if controls:
            raise MonitorError("P4", "measurement under quantum control")
        c, var = ins[1], ins[2]
        q = qubits(cfg, var); T = cfg.types[var]
        flat, pos = _front(cfg, q)
        out = []
        for idx in range(flat.shape[0]):
            pr = float(np.linalg.norm(flat[idx]) ** 2)
            if pr < 1e-12:
                continue
            bits = sum(_bits_of(idx, j, len(q)) << j for j in range(len(q)))
            c2 = cfg.clone()
            proj = np.zeros_like(flat); proj[idx] = flat[idx] / np.sqrt(pr)
            _back(c2, proj, pos)
            c2.store[c] = T.dec(bits)
            out.append((pr, c2))
        return out
    if kind == "assign":
        cfg.store[ins[1]] = ev(ins[2], cfg.store); return [(1.0, cfg)]
    if kind == "qctrl":
        b, block = ins[1], ins[2]
        qb = qubits(cfg, b)
        res = run(block, cfg, tuple(controls) + (qb[0],))
        assert len(res) == 1
        return res
    if kind == "clif":
        if ev(ins[1], cfg.store):
            return run(ins[2], cfg, controls)
        return [(1.0, cfg)]
    if kind == "dynfor":
        ivar, bound, block, reverse = ins[1], ins[2], ins[3], ins[4]
        n = ev(bound, cfg.store)
        order = range(n - 1, -1, -1) if reverse else range(n)
        branches = [(1.0, cfg)]
        for i in order:
            nxt = []
            for p, c in branches:
                c.store[ivar] = i
                nxt += [(p * p2, c2) for p2, c2 in run(block, c, controls)]
            branches = nxt
        return branches
    if kind == "return":
        val = ins[1]
        cfg.ret = ("q", val[1]) if val[0] == "q" else ("c", ev(val[1], cfg.store))
        return [(1.0, cfg)]
    raise ValueError(f"unknown instruction {kind}")


def distribution(branches):
    """Output distribution: a returned quantum variable is measured at the end."""
    dist = {}
    for p, c in branches:
        if c.ret is None:
            continue
        if c.ret[0] == "c":
            dist[c.ret[1]] = dist.get(c.ret[1], 0) + p
        else:
            var = c.ret[1]
            for p2, c2 in step(("measure", "__out", var), c, ()):
                v = c2.store["__out"]
                dist[v] = dist.get(v, 0) + p * p2
    return {k: round(v, 10) for k, v in sorted(dist.items(), key=lambda kv: str(kv[0])) if v > 1e-10}
