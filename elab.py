"""Type checking and elaboration of the core language (Figures 1 and 2).

Input is ordinary Qrisp source (a Python subset). Checking happens during the
generation stage: static code is evaluated, functions are inlined per call
(monomorphization, as Jasp's tracing does), derived forms are expanded, and
x.uncompute() becomes the inverse of x's computation followed by free(x).
"""
import ast
import itertools
from qcore import QFloat, QBool, QVar, QMod, result_type, COMPARE

PFREE, QFREE, UNITARY, QUANTUM = 0, 1, 2, 3
EFFECT_NAME = {0: "pfree", 1: "qfree", 2: "unitary", 3: "quantum"}

# gate -> (arity, effect, permeable per position, number of parameters)
GATE_INFO = {
    "x": (1, PFREE, [False], 0), "y": (1, QFREE, [False], 0), "z": (1, QFREE, [True], 0),
    "s": (1, QFREE, [True], 0), "s_dg": (1, QFREE, [True], 0), "t": (1, QFREE, [True], 0),
    "t_dg": (1, QFREE, [True], 0), "p": (1, QFREE, [True], 1), "rz": (1, QFREE, [True], 1),
    "h": (1, UNITARY, [False], 0), "rx": (1, UNITARY, [False], 1), "ry": (1, UNITARY, [False], 1),
    "cx": (2, PFREE, [True, False], 0), "cz": (2, QFREE, [True, True], 0),
    "cp": (2, QFREE, [True, True], 1), "swap": (2, PFREE, [False, False], 0),
}
ADJOINT = {"s": "s_dg", "s_dg": "s", "t": "t_dg", "t_dg": "t"}
TYPE_CTORS = {"QuantumFloat", "QuantumBool", "QuantumVariable", "QuantumModulus"}
BINOPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*"}
CMPOPS = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.Gt: ">", ast.LtE: "<=", ast.GtE: ">="}


class QTypeError(Exception):
    """A program is rejected by a typing rule."""
    def __init__(self, rule, msg):
        super().__init__(f"{rule}: {msg}")
        self.rule = rule


class Entry:
    def __init__(self, T, comp, deps, order):
        self.T, self.comp, self.deps, self.order = T, comp, set(deps), order
        self.stale = None          # last computation before it was invalidated (unchecked runs only)


class Frame:
    def __init__(self, names, auto_uncompute=False):
        self.names = dict(names)       # source name -> quantum var or ('cl', classical name)
        self.locals = []               # quantum vars created in this frame
        self.auto = auto_uncompute
        self.ret = None
        self.done_auto = False


class Block:
    def __init__(self):
        self.instrs, self.effect, self.written, self.read = [], PFREE, set(), set()


# ------------------------------------------------------------ instruction utils

def inverse(instrs):
    # classical assignments are pure and single-assignment: run them first, in their original
    # order, so that every inverted statement of the block (or loop iteration) reads its own values
    out = [ins for ins in instrs if ins[0] == "assign"]
    for ins in reversed(instrs):
        k = ins[0]
        if k == "assign": continue
        if k == "alloc": out.append(("free", ins[1], ins[2]))
        elif k == "free": out.append(("alloc", ins[1], ins[2]))
        elif k in ("encode", "op"): out.append(ins)                      # XOR: self-inverse
        elif k == "gate":
            name, params = ins[1], ins[3]
            if name in ("p", "rz", "rx", "ry", "cp"):
                params = [ast.UnaryOp(ast.USub(), pr) if isinstance(pr, ast.AST) else -pr for pr in params]
            out.append(("gate", ADJOINT.get(name, name), ins[2], params))
        elif k == "iadd": out.append(("iadd", ins[1], "-" if ins[2] == "+" else "+", ins[3]))
        elif k == "qctrl": out.append(("qctrl", ins[1], inverse(ins[2])))
        elif k == "clif": out.append(("clif", ins[1], inverse(ins[2])))
        elif k == "dynfor": out.append(("dynfor", ins[1], ins[2], inverse(ins[3]), not ins[4]))
        else: raise QTypeError("Invert", f"cannot invert {k}")
    return out


def rename(instrs, m):
    r = lambda v: m.get(v, v)
    out = []
    for ins in instrs:
        k = ins[0]
        if k in ("alloc", "free"): out.append((k, r(ins[1]), ins[2]))
        elif k == "encode": out.append((k, r(ins[1]), ins[2]))
        elif k == "gate": out.append((k, ins[1], [(r(v), i) for v, i in ins[2]], ins[3]))
        elif k == "op": out.append((k, r(ins[1]), ins[2], [(a[0], r(a[1])) if a[0] == "q" else a for a in ins[3]]))
        elif k == "iadd": out.append((k, r(ins[1]), ins[2], (ins[3][0], r(ins[3][1])) if ins[3][0] == "q" else ins[3]))
        elif k == "measure": out.append((k, ins[1], r(ins[2])))
        elif k == "qctrl": out.append((k, r(ins[1]), rename(ins[2], m)))
        elif k == "clif": out.append((k, ins[1], rename(ins[2], m)))
        elif k == "dynfor": out.append((k, ins[1], ins[2], rename(ins[3], m), ins[4]))
        else: out.append(ins)
    return out


def allocated(instrs):
    vs = []
    for ins in instrs:
        if ins[0] == "alloc": vs.append(ins[1])
        elif ins[0] in ("qctrl", "clif", "dynfor"):
            vs += allocated(ins[2] if ins[0] != "dynfor" else ins[3])
    return vs


# ------------------------------------------------------------ the checker

class Checker:
    def __init__(self, source, strict=True):
        self.strict, self.violations = strict, []
        self.mod = ast.parse(source)
        self.funcs = {f.name: f for f in self.mod.body if isinstance(f, ast.FunctionDef)}
        self.G = {}               # quantum vars alive -> Entry
        self.cl = {}              # classical var -> ('S', value) | ('D', None)
        self.counter = itertools.count()
        self.blocks = []
        self.frames = []
        self.depth = 0

    # ---- bookkeeping
    def fail(self, rule, msg):
        """Strict: reject. Unchecked mode: record the violation and elaborate anyway,
        so that running the program shows what the rule prevents."""
        if self.strict:
            raise QTypeError(rule, msg)
        self.violations.append(f"{rule}: {msg}")

    def fresh(self, base):
        return f"{base}_{next(self.counter)}"

    def emit(self, ins, effect):
        b = self.blocks[-1]
        b.instrs.append(ins)
        b.effect = max(b.effect, effect)

    def read_var(self, var):
        for b in self.blocks:
            b.read.add(var)

    def written(self, var):
        for b in self.blocks:
            b.written.add(var)
        self.drop_comp(var)

    def drop_comp(self, var):
        """Γ↓W: a non-permeable touch invalidates var's computation and those depending on it."""
        for y, e in self.G.items():
            if y == var or var in e.deps:
                if e.comp is not None:
                    e.stale = e.comp
                e.comp = None

    def snap(self):
        """Γ before a block: each live variable's computation and dependencies."""
        return {v: (list(e.comp) if e.comp is not None else None, set(e.deps)) for v, e in self.G.items()}

    def no_rebinding(self, before_names, rule):
        names = self.frames[-1].names
        for k, v in before_names.items():
            if isinstance(v, tuple) and names.get(k) != v:
                self.fail(rule, f"classical variable {k} is assigned again inside the block (single assignment)")
                names[k] = v

    def outer_gone(self, before, rule):
        gone = [v for v in before if v not in self.G]
        if gone:
            self.fail(rule, f"the block frees {[g.rsplit('_', 1)[0] for g in gone]}, which it did not create")
        return gone

    def meet(self, before):
        """Γ ⊓ Γ': keep a computation only where the block left it as it found it.
        Returns whether the context differs from `before`."""
        changed = False
        for v, (comp, deps) in before.items():
            e = self.G.get(v)
            if e is None:
                continue
            if e.comp != comp or e.deps != deps:
                changed = True
                if e.comp is not None:
                    e.stale, e.comp = e.comp, None
        return changed

    def qvar(self, name, node=None):
        v = self.frames[-1].names.get(name)
        if isinstance(v, str) and v in self.G:
            return v
        if isinstance(v, str):
            raise QTypeError("Use", f"{name} was freed or uncomputed (use after free)")
        return None

    def new_qvar(self, name, T, comp, deps):
        if name is not None and isinstance(self.frames[-1].names.get(name), str) and self.frames[-1].names[name] in self.G:
            raise QTypeError("Alloc", f"{name} is already a live quantum variable")
        v = self.fresh(name or "tmp")
        if name is not None:
            self.frames[-1].names[name] = v
        self.G[v] = Entry(T, comp, deps, next(self.counter))
        self.frames[-1].locals.append(v)
        return v

    # ---- classical expressions
    def bt(self, node):
        """Binding time of a classical expression: 'S' (static) or 'D' (dynamic)."""
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                m = self.frames[-1].names.get(n.id)
                if isinstance(m, tuple) and self.cl[m[1]][0] == "D":
                    return "D"
                if isinstance(m, str):
                    raise QTypeError("Classical", f"{n.id} is quantum, not classical")
        return "S"

    def cl_expr(self, node):
        """Rename classical names to their store names; returns an expression node."""
        class R(ast.NodeTransformer):
            def visit_Name(s, n):
                m = self.frames[-1].names.get(n.id)
                if isinstance(m, tuple):
                    return ast.copy_location(ast.Name(id=m[1], ctx=ast.Load()), n)
                return n
        return ast.fix_missing_locations(R().visit(ast.parse(ast.unparse(node), mode="eval").body))

    def static_value(self, node):
        if self.bt(node) != "S":
            raise QTypeError("Static", f"`{ast.unparse(node)}` is a dynamic value but must be static")
        env = {m[1]: self.cl[m[1]][1] for m in self.frames[-1].names.values() if isinstance(m, tuple)}
        try:
            return eval(compile(ast.Expression(self.cl_expr(node)), "<s>", "eval"), {}, env)
        except NameError as ex:
            raise QTypeError("Classical", f"{ex} here (classical variables do not escape control or loop blocks)")

    def bind_classical(self, name, bt, value=None):
        c = self.fresh(name)
        self.cl[c] = (bt, value)
        self.frames[-1].names[name] = ("cl", c)
        return c

    # ---- quantum expressions (A-normal form)
    def is_quantum(self, node):
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(self.frames[-1].names.get(n.id), str):
                return True
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in TYPE_CTORS:
                return True
        return False

    def operand(self, node):
        if isinstance(node, ast.Name) and isinstance(self.frames[-1].names.get(node.id), str):
            v = self.qvar(node.id)
            return ("q", v)
        if self.is_quantum(node):
            return ("q", self.q_expr(node, None))
        if self.bt(node) == "S":
            return ("c", self.static_value(node))
        return ("c", self.cl_expr(node))

    def q_expr(self, node, target):
        """Elaborate a quantum expression into a fresh variable; returns it."""
        if isinstance(node, ast.BinOp) and type(node.op) in BINOPS:
            op, l, r = BINOPS[type(node.op)], node.left, node.right
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in CMPOPS:
            op, l, r = CMPOPS[type(node.ops[0])], node.left, node.comparators[0]
        elif isinstance(node, ast.Name):
            raise QTypeError("Copy", f"`{target} = {node.id}` would copy a quantum variable; the core has no copy statement")
        else:
            raise QTypeError("Syntax", f"unsupported quantum expression `{ast.unparse(node)}`")
        a, b = self.operand(l), self.operand(r)
        T1 = self.G[a[1]].T if a[0] == "q" else a[1]
        T2 = self.G[b[1]].T if b[0] == "q" else b[1]
        if (a[0] == "c" and not isinstance(a[1], (int, float))) or (b[0] == "c" and not isinstance(b[1], (int, float))):
            raise QTypeError("Op", "classical operands of typed operations must be static in this prototype")
        try:
            T = result_type(op, T1, T2, same_var=(a == b and a[0] == "q"))
        except (ValueError, TypeError) as ex:
            raise QTypeError("Op", str(ex))
        deps = {x[1] for x in (a, b) if x[0] == "q"}
        z = self.new_qvar(target, T, None, deps)
        comp = [("alloc", z, T), ("op", z, op, [a, b])]
        self.G[z].comp = list(comp)
        for ins in comp:
            self.emit(ins, PFREE)
        return z

    # ---- statements
    def stmts(self, body):
        for s in body:
            if self.frames[-1].ret is not None:
                raise QTypeError("Syntax", "statements after return")
            self.stmt(s)

    def sub_block(self, body):
        self.blocks.append(Block())
        before = set(self.G)
        self.stmts(body)
        b = self.blocks.pop()
        return b, [v for v in self.G if v not in before]

    def stmt(self, s):
        if isinstance(s, ast.Assign):
            return self.assign(s)
        if isinstance(s, ast.AugAssign):
            return self.augassign(s)
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
            return self.call_stmt(s.value)
        if isinstance(s, ast.With):
            return self.with_stmt(s)
        if isinstance(s, ast.If):
            if not self.static_value_ok(s.test):
                raise QTypeError("Static if", "Python `if` needs a static condition; use `with control(...)` for a dynamic one")
            return self.stmts(s.body if self.static_value(s.test) else s.orelse)
        if isinstance(s, ast.For):
            return self.for_stmt(s)
        if isinstance(s, ast.Return):
            return self.return_stmt(s)
        if isinstance(s, ast.Pass):
            return
        raise QTypeError("Syntax", f"unsupported statement `{ast.unparse(s)}`")

    def static_value_ok(self, node):
        try:
            return self.bt(node) == "S"
        except QTypeError:
            return False

    def assign(self, s):
        if len(s.targets) != 1:
            raise QTypeError("Syntax", "one target per assignment")
        t, v = s.targets[0], s.value
        if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Slice):        # x[:] = ce   (Encode)
            x = self.qvar(t.value.id)
            e = self.G[x]
            if not (e.comp and len(e.comp) == 1 and e.comp[0][0] == "alloc"):
                raise QTypeError("Encode", f"{t.value.id} is not freshly allocated")
            if self.bt(v) == "S":
                val = self.static_value(v)
                if not e.T.contains(val):
                    raise QTypeError("Encode", f"{val} is not a value of {e.T}")
            else:
                val = self.cl_expr(v)
            base_comp = list(e.comp)
            self.written(x)                                                       # Γ↓qubits(x), non-permeable on x
            ins = ("encode", x, val)
            e.comp = base_comp + [ins]
            return self.emit(ins, PFREE)
        if not isinstance(t, ast.Name):
            raise QTypeError("Syntax", "unsupported assignment target")
        name = t.id
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Name):
            f = v.func.id
            if f in TYPE_CTORS:                                                  # Alloc
                T = self.make_type(v)
                x = self.new_qvar(name, T, None, set())
                self.G[x].comp = [("alloc", x, T)]
                return self.emit(("alloc", x, T), PFREE)
            if f == "measure":                                                   # Measure
                x = self.qvar(v.args[0].id)
                self.written(x)
                c = self.bind_classical(name, "D")
                return self.emit(("measure", c, x), QUANTUM)
            if f in self.funcs:                                                  # Call
                return self.call(f, v, name)
        if self.is_quantum(v):                                                   # Op
            return self.q_expr(v, name)
        bt = self.bt(v)                                                          # classical
        if bt == "S":
            self.bind_classical(name, "S", self.static_value(v))
        else:
            expr = self.cl_expr(v)
            c = self.bind_classical(name, "D")
            self.emit(("assign", c, expr), PFREE)

    def make_type(self, call):
        f = call.func.id
        args = [self.static_value(a) for a in call.args]
        kw = {k.arg: self.static_value(k.value) for k in call.keywords}
        if f == "QuantumFloat":
            n = args[0]; e = args[1] if len(args) > 1 else kw.get("exponent", 0)
            sg = args[2] if len(args) > 2 else kw.get("signed", False)
            return QFloat(n, e, sg)
        if f == "QuantumBool": return QBool()
        if f == "QuantumVariable": return QVar(args[0])
        if f == "QuantumModulus": return QMod(args[0])

    def augassign(self, s):
        if type(s.op) not in (ast.Add, ast.Sub):
            raise QTypeError("Syntax", "only += and -= are supported in place")
        x = self.qvar(s.target.id)
        T = self.G[x].T
        if not isinstance(T, QFloat):
            raise QTypeError("Op", "in-place arithmetic needs a QuantumFloat")
        a = self.operand(s.value)
        if a == ("q", x):
            self.fail("Aliasing", f"`{s.target.id} {'+' if isinstance(s.op, ast.Add) else '-'}= {s.target.id}` reads and changes the same variable")
        if a[0] == "q":
            self.read_var(a[1])
            Ta = self.G[a[1]].T
            if not isinstance(Ta, QFloat) or Ta.e < T.e:
                raise QTypeError("Op", "the operand of an in-place operation must lie on the target's grid")
            if Ta.signed and not T.signed:
                raise QTypeError("Op", "in-place arithmetic with a signed operand needs a signed target")
        elif isinstance(a[1], (int, float)):
            from fractions import Fraction
            k = Fraction(a[1]) / Fraction(2) ** T.e
            if k.denominator != 1:
                raise QTypeError("InPlace", f"constant {a[1]} does not lie on the grid 2^{T.e} of {s.target.id}")
        self.written(x)
        self.emit(("iadd", x, "+" if isinstance(s.op, ast.Add) else "-", a), PFREE)

    def qubit_refs(self, args):
        refs = []
        for a in args:
            if isinstance(a, ast.Subscript):
                x = self.qvar(a.value.id)
                if self.bt(a.slice) == "S":
                    i = self.static_value(a.slice)
                    if not 0 <= i < self.G[x].T.nq():
                        raise QTypeError("Gate", f"index {i} out of range for {a.value.id}")
                else:
                    i = self.cl_expr(a.slice)
                refs.append((x, i))
            elif isinstance(a, ast.Name) and isinstance(self.frames[-1].names.get(a.id), str):
                refs.append((self.qvar(a.id), None))
            else:
                raise QTypeError("Gate", f"`{ast.unparse(a)}` is not a qubit")
        return refs

    def gate(self, name, call):
        arity, eff, perm, npar = GATE_INFO[name]
        qargs = call.args[npar:]
        params = [self.static_value(p) if self.bt(p) == "S" else self.cl_expr(p) for p in call.args[:npar]]
        refs = self.qubit_refs(qargs)
        if any(i is None for _, i in refs):                     # g(x): a 1-qubit gate on every qubit
            if arity != 1 or len(refs) != 1:
                raise QTypeError("Gate", "whole-variable form only for 1-qubit gates")
            x = refs[0][0]
            refs_list = [[(x, i)] for i in range(self.G[x].T.nq())]
        else:
            if len(refs) != arity:
                raise QTypeError("Gate", f"{name} takes {arity} qubits")
            refs_list = [refs]
        for refs in refs_list:
            for x, _ in refs:
                if not self.G[x].T.total:
                    self.fail("Gate", f"raw gate on {self.G[x].T}, a non-total type")
            static = [(x, i) for x, i in refs if isinstance(i, int)]
            if len(set(static)) != len(static):
                self.fail("Gate", f"qubits of {name} are not pairwise distinct (aliasing)")
            for (x, _), pm in zip(refs, perm):
                self.read_var(x)
                if not pm:
                    self.written(x)
            self.emit(("gate", name, refs, params), eff)

    def call_stmt(self, c):
        if isinstance(c.func, ast.Attribute) and c.func.attr in ("uncompute", "delete"):
            x = self.qvar(c.func.value.id)
            return self.uncompute(x) if c.func.attr == "uncompute" else self.delete(x)
        if isinstance(c.func, ast.Name):
            if c.func.id in GATE_INFO:
                return self.gate(c.func.id, c)
            if c.func.id in self.funcs:
                return self.call(c.func.id, c, None)
        raise QTypeError("Syntax", f"unsupported call `{ast.unparse(c)}`")

    def uncompute(self, x):
        e = self.G[x]
        if e.comp is None:
            self.fail("Uncompute", f"{x.rsplit('_',1)[0]} has no valid computation: a statement that is not permeable touched it or a dependency, or it was measured")
            if e.stale is None:
                raise QTypeError("Uncompute", "nothing to invert")
            e.comp = e.stale
        for ins in inverse(e.comp):
            self.emit(ins, PFREE)
        for y, ey in self.G.items():                 # dependents now recompute x (Bennett)
            if x in ey.deps and ey.comp is not None:
                m = {v: self.fresh(v.rsplit("_", 1)[0]) for v in dict.fromkeys(allocated(e.comp))}
                if x not in m:
                    m[x] = self.fresh(x.rsplit("_", 1)[0])
                cx = rename(e.comp, m)
                ey.comp = cx + rename(ey.comp, {x: m[x]}) + inverse(cx)
                ey.deps = (ey.deps - {x}) | e.deps
        del self.G[x]

    def delete(self, x):
        e = self.G[x]
        if e.comp == [("alloc", x, e.T)]:              # Delete: x never left |0>, so it is Uncompute with S = (x = T)
            return self.uncompute(x)
        self.fail("Delete", f"{x.rsplit('_', 1)[0]} may not be |0>: only a freshly allocated variable can be deleted; use uncompute()")
        self.emit(("free", x, e.T), QUANTUM)
        self.written(x)
        del self.G[x]

    def call(self, fname, c, target):
        f = self.funcs[fname]
        if self.depth > 20:
            raise QTypeError("Call", "recursion is not supported")
        params = [a.arg for a in f.args.args]
        if len(params) != len(c.args):
            raise QTypeError("Call", f"{fname} takes {len(params)} arguments")
        names, qargs, bind = {}, [], []
        for p, a in zip(params, c.args):
            if isinstance(a, ast.Name) and isinstance(self.frames[-1].names.get(a.id), str):
                v = self.qvar(a.id); names[p] = v; qargs.append(v)
            else:
                bt = self.bt(a)
                cvar = self.fresh(p)
                self.cl[cvar] = (bt, self.static_value(a) if bt == "S" else None)
                if bt == "D":
                    bind.append(("assign", cvar, self.cl_expr(a)))      # part of the call's own computation
                names[p] = ("cl", cvar)
        if len(set(qargs)) != len(qargs):
            self.fail("Call", f"aliased quantum arguments passed to {fname}")
        auto = any(isinstance(d, ast.Name) and d.id == "auto_uncompute" for d in f.decorator_list)
        self.frames.append(Frame(names, auto)); self.depth += 1
        self.blocks.append(Block()); before = set(self.G)
        for ins in bind:
            self.emit(ins, PFREE)
        hidden = {v: self.G[v].comp for v in qargs}               # Def types the body with x : T, no computation
        for v in qargs:
            self.G[v].comp = None
        self.stmts(f.body)
        self.auto_uncompute(self.frames[-1], None)
        for v, comp in hidden.items():
            if v in self.G and v not in self.blocks[-1].written and not (self.G[v].deps & self.blocks[-1].written):
                self.G[v].comp = comp
        b = self.blocks.pop(); new = [v for v in self.G if v not in before]
        fr = self.frames.pop(); self.depth -= 1
        ret = fr.ret
        garbage = [v for v in new if v in self.G and v != ret]
        if garbage:
            raise QTypeError("Def", f"{fname} leaves garbage: {[g.rsplit('_',1)[0] for g in garbage]} not uncomputed")
        for ins in b.instrs:
            self.blocks[-1].instrs.append(ins)
        self.blocks[-1].effect = max(self.blocks[-1].effect, b.effect)
        for w in b.written:
            for bb in self.blocks:
                bb.written.add(w)
        for rv in b.read:
            for bb in self.blocks:
                bb.read.add(rv)
        if target is not None:
            if not isinstance(ret, str):
                raise QTypeError("Call", f"{fname} returns no quantum variable")
            if ret in qargs:
                self.fail("Def", f"{fname} returns its own parameter (would alias the caller's register)")
            self.frames[-1].names[target] = ret
            self.frames[-1].locals.append(ret)
            e = self.G[ret]
            if b.effect == PFREE and not (set(qargs) & b.written):
                e.comp, e.deps = list(b.instrs), set(qargs)         # Call-pfree
            else:
                e.comp = None
        elif ret is not None:
            raise QTypeError("Def", f"result of {fname} is dropped (garbage)")

    def return_stmt(self, s):
        fr = self.frames[-1]
        v = s.value
        if v is None:
            ret = None
        elif isinstance(v, ast.Name) and isinstance(fr.names.get(v.id), str):
            ret = self.qvar(v.id)
        elif isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "measure":
            x = self.qvar(v.args[0].id); c = self.fresh("out"); self.cl[c] = ("D", None)
            self.written(x); self.emit(("measure", c, x), QUANTUM)
            ret = ("c", ast.Name(id=c, ctx=ast.Load()))
        elif self.is_quantum(v):
            ret = self.q_expr(v, None)
        else:
            ret = ("c", self.cl_expr(v))
        self.auto_uncompute(fr, ret if isinstance(ret, str) else None)
        fr.ret = ret
        if len(self.frames) == 1 and ret is not None:
            self.emit(("return", ret if isinstance(ret, tuple) else ("q", ret)), PFREE)

    def auto_uncompute(self, fr, keep):
        """@auto_uncompute: uncompute the non-returned locals, newest first."""
        if fr.auto and not fr.done_auto:
            fr.done_auto = True
            for loc in sorted([l for l in fr.locals if l in self.G and l != keep], key=lambda l: -self.G[l].order):
                self.uncompute(loc)

    def invert_block(self, body):
        before = self.snap()
        b, new = self.sub_block(body)
        self.outer_gone(before, "Invert")
        for v, (comp, deps) in before.items():
            e = self.G.get(v)
            if e is not None and e.comp is not None and (e.comp != comp or e.deps != deps):
                self.fail("Invert", f"the body changes the computation of {v.rsplit('_', 1)[0]}")
        if b.effect > UNITARY:
            raise QTypeError("Invert", "body contains measurement or deletion")
        if [v for v in new if v in self.G]:
            raise QTypeError("Invert", "variables created in the body must be gone at its end")
        self.blocks[-1].written |= b.written
        for ins in inverse(b.instrs):
            self.emit(ins, b.effect)

    def with_stmt(self, s):
        cx = s.items[0].context_expr
        if isinstance(cx, ast.Call) and isinstance(cx.func, ast.Name) and cx.func.id == "control":
            arg = cx.args[0]
            if isinstance(arg, ast.Name) and isinstance(self.frames[-1].names.get(arg.id), str):
                return self.qcontrol(self.qvar(arg.id), s.body)
            if self.bt(arg) == "S":
                return self.stmts(s.body) if self.static_value(arg) else None
            return self.clcontrol(self.cl_expr(arg), s.body)
        if isinstance(cx, ast.Call) and isinstance(cx.func, ast.Name) and cx.func.id == "invert":
            return self.invert_block(s.body)
        if isinstance(cx, ast.Call) and isinstance(cx.func, ast.Call) and getattr(cx.func.func, "id", None) == "conjugate":
            V = cx.func.args[0]
            vcall = ast.Expr(ast.Call(func=V, args=cx.args, keywords=[]))
            self.stmt(vcall)
            self.stmts(s.body)
            return self.invert_block([vcall])
        if self.is_quantum(cx):                                   # ConditionEnvironment
            t = self.q_expr(cx, None)
            if not isinstance(self.G[t].T, QBool):
                raise QTypeError("Condition", "condition must be a QuantumBool")
            self.qcontrol(t, s.body)
            return self.uncompute(t)
        raise QTypeError("Syntax", f"unsupported with-statement `{ast.unparse(cx)}`")

    def qcontrol(self, b, body):
        if not isinstance(self.G[b].T, QBool):
            raise QTypeError("QControl", "quantum control needs a QuantumBool")
        before = self.snap()
        names = self.frames[-1].names
        if any(isinstance(n, ast.Name) and names.get(n.id) == b for st in body for n in ast.walk(st)):
            self.fail("QControl", "body references its own control variable")
        blk, new = self.sub_block(body)
        self.outer_gone(before, "QControl")
        if blk.effect > UNITARY:
            raise QTypeError("QControl", "body contains measurement or deletion")
        if b in blk.written:
            self.fail("QControl", "body is not permeable on its control")
        self.blocks[-1].written |= blk.written
        self.blocks[-1].read |= blk.read
        self.emit(("qctrl", b, blk.instrs), blk.effect)
        for v, (comp0, _) in before.items():                      # computations the block extended
            e = self.G.get(v)
            if e is None or e.comp is None or e.comp == comp0:
                continue
            if comp0 is not None and e.comp[:len(comp0)] == comp0:
                e.comp = comp0 + [("qctrl", b, e.comp[len(comp0):])]
                e.deps.add(b)
            else:
                e.stale, e.comp = e.comp, None
        for v in new:                                             # carry values
            if v in self.G:
                e = self.G[v]
                if e.comp is not None:
                    body = [i for i in e.comp if not (i[0] == "alloc" and i[1] == v)]
                    e.comp = [("alloc", v, e.T), ("qctrl", b, body)]
                e.deps.add(b)

    def clcontrol(self, cond, body):
        before = self.snap()
        before_names = dict(self.frames[-1].names)
        blk, new = self.sub_block(body)
        for k in list(self.frames[-1].names):
            if k not in before_names and isinstance(self.frames[-1].names[k], tuple):
                del self.frames[-1].names[k]
        self.no_rebinding(before_names, "ClControl")
        if [v for v in new if v in self.G]:
            self.fail("ClControl", "no carry values: variables created inside must be gone at its end")
        self.outer_gone(before, "ClControl")
        self.blocks[-1].written |= blk.written
        self.emit(("clif", cond, blk.instrs), blk.effect)
        self.meet(before)                                         # the body may not run: Γ ⊓ Γ'

    def for_stmt(self, s):
        it = s.iter
        if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id in ("range", "jrange")):
            raise QTypeError("Syntax", "only range(...) and jrange(...) loops")
        outer_i = self.frames[-1].names.get(s.target.id)          # the loop index is local to the loop

        def restore_index():
            if outer_i is None:
                self.frames[-1].names.pop(s.target.id, None)
            else:
                self.frames[-1].names[s.target.id] = outer_i
        if it.func.id == "range":
            for i in range(self.static_value(it.args[0])):
                self.bind_classical(s.target.id, "S", i)
                self.stmts(s.body)
            return restore_index()
        bound = self.cl_expr(it.args[0]) if self.bt(it.args[0]) == "D" else self.static_value(it.args[0])
        iv = self.bind_classical(s.target.id, "D")
        for _ in range(len(self.G) + 2):
            start = self.snap()
            before_names = dict(self.frames[-1].names)
            blk, new = self.sub_block(s.body)
            for k in list(self.frames[-1].names):
                if k not in before_names and isinstance(self.frames[-1].names[k], tuple):
                    del self.frames[-1].names[k]
            self.no_rebinding(before_names, "Loop")
            if [v for v in new if v in self.G]:
                raise QTypeError("Loop", "variables created in a jrange body must be gone at its end")
            if self.outer_gone(start, "Loop"):
                break
            if not self.meet(start):        # Γ_I reached: the body leaves what it was checked under
                break
            # the body changed its context: check it again under Γ_I ⊓ Γ'' (another iteration may follow)
        restore_index()
        self.blocks[-1].written |= blk.written
        self.emit(("dynfor", iv, bound, blk.instrs, False), blk.effect)

    # ---- entry
    def elaborate(self, entry="main"):
        f = self.funcs[entry]
        auto = any(isinstance(d, ast.Name) and d.id == "auto_uncompute" for d in f.decorator_list)
        self.frames.append(Frame({}, auto))
        self.blocks.append(Block())
        self.stmts(f.body)
        b = self.blocks.pop()
        return b.instrs, b.effect


def check(source, entry="main"):
    return Checker(source).elaborate(entry)


def elaborate_unchecked(source, entry="main"):
    c = Checker(source, strict=False)
    instrs, eff = c.elaborate(entry)
    return instrs, c.violations
