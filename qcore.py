"""Quantum types as encodings, typed operations and result types (Section 4.1).

A quantum type T is (Val_T, n_T, enc_T); dec = enc^-1. Typed operations are
classical functions lifted canonically (XOR-extended, hence self-inverse):
    U |a>|b>|c> = |a>|b>|c XOR enc(f(a, b))>
"""
from fractions import Fraction
import math


class QType:
    total = True
    def nq(self): raise NotImplementedError
    def enc(self, v): raise NotImplementedError      # value -> int (bit pattern)
    def dec(self, bits): raise NotImplementedError   # int -> value or None
    def values(self):
        return [self.dec(b) for b in range(2 ** self.nq()) if self.dec(b) is not None]
    def contains(self, v):
        try:
            self.enc(v)
            return True
        except ValueError:
            return False


class QFloat(QType):
    """Qrisp's QuantumFloat(msize, exponent, signed): a fixed-point type."""
    def __init__(self, n, e=0, signed=False):
        assert n >= 1
        self.n, self.e, self.signed = int(n), int(e), bool(signed)
    def nq(self): return self.n + (1 if self.signed else 0)
    def krange(self):
        return (-(2 ** self.n), 2 ** self.n - 1) if self.signed else (0, 2 ** self.n - 1)
    def enc(self, v):
        k = Fraction(v) / Fraction(2) ** self.e
        if k.denominator != 1:
            raise ValueError(f"{v} not on the grid 2^{self.e}")
        k = int(k); lo, hi = self.krange()
        if not lo <= k <= hi:
            raise ValueError(f"{v} out of range of {self}")
        return k % (2 ** self.nq())            # two's complement
    def dec(self, bits):
        k = bits
        if self.signed and bits >= 2 ** self.n:
            k = bits - 2 ** self.nq()
        v = Fraction(k) * Fraction(2) ** self.e
        return int(v) if v.denominator == 1 else float(v)
    def __eq__(self, o): return isinstance(o, QFloat) and (self.n, self.e, self.signed) == (o.n, o.e, o.signed)
    def __hash__(self): return hash(("QF", self.n, self.e, self.signed))
    def __repr__(self): return f"QuantumFloat({self.n}, {self.e}, signed={self.signed})"


class QBool(QType):
    def nq(self): return 1
    def enc(self, v):
        if v in (True, False, 0, 1): return int(bool(v))
        raise ValueError(f"{v} is not a bool")
    def dec(self, bits): return bool(bits)
    def __eq__(self, o): return isinstance(o, QBool)
    def __hash__(self): return hash("QB")
    def __repr__(self): return "QuantumBool()"


class QVar(QType):
    """Plain QuantumVariable(n): identity encoding of n-bit integers."""
    def __init__(self, n): self.n = int(n)
    def nq(self): return self.n
    def enc(self, v):
        if isinstance(v, int) and 0 <= v < 2 ** self.n: return v
        raise ValueError(f"{v} not an {self.n}-bit integer")
    def dec(self, bits): return bits
    def __eq__(self, o): return isinstance(o, QVar) and o.n == self.n
    def __hash__(self): return hash(("QV", self.n))
    def __repr__(self): return f"QuantumVariable({self.n})"


class QMod(QType):
    """Simplified QuantumModulus(N): values 0..N-1 in ceil(log2 N) qubits (no Montgomery form)."""
    def __init__(self, N):
        self.N = int(N); self._nq = max(1, math.ceil(math.log2(self.N)))
        self.total = (2 ** self._nq == self.N)
    def nq(self): return self._nq
    def enc(self, v):
        if isinstance(v, int) and 0 <= v < self.N: return v
        raise ValueError(f"{v} not in Z_{self.N}")
    def dec(self, bits): return bits if bits < self.N else None
    def __eq__(self, o): return isinstance(o, QMod) and o.N == self.N
    def __hash__(self): return hash(("QM", self.N))
    def __repr__(self): return f"QuantumModulus({self.N})"


# ---------------------------------------------------------------- result types

def const_type(c):
    """Smallest QFloat that holds the classical constant c."""
    f = Fraction(c)                      # exact value of the Python number
    if f.denominator > 2 ** 30:          # e.g. 0.1: no short binary fraction
        raise ValueError(f"{c} is not a dyadic rational (no exact fixed-point representation)")
    e = 0
    while f.denominator != 1:
        f *= 2; e -= 1
    k = int(f)
    signed = k < 0
    n = max(1, (abs(k) - (1 if signed else 0)).bit_length()) if k else 1
    t = QFloat(n, e, signed)
    assert t.contains(c), (c, t)
    return t


def as_float_type(T):
    if isinstance(T, QFloat): return T
    if isinstance(T, (int, float, Fraction)): return const_type(T)
    raise TypeError(f"arithmetic needs QuantumFloat operands, got {T}")


COMPARE = {"==", "!=", "<", ">", "<=", ">="}


def result_type(op, T1, T2, same_var=False):
    """The 'exact' policy of Section 4.1: no overflow, no rounding."""
    if op in COMPARE:
        return QBool()
    A, B = as_float_type(T1), as_float_type(T2)
    if op in ("+", "-"):
        e = min(A.e, B.e)
        N1, N2 = A.n + A.e - e, B.n + B.e - e
        if op == "+":
            return QFloat(max(N1, N2) + 1, e, A.signed or B.signed)
        return QFloat(max(N1, N2) + 1, e, True)
    if op == "*":
        if same_var:      # x * x: squares are non-negative (as Qrisp does)
            return QFloat(2 * A.n + (1 if A.signed else 0), 2 * A.e, False)
        both = 1 if (A.signed and B.signed) else 0
        return QFloat(A.n + B.n + both, A.e + B.e, A.signed or B.signed)
    raise TypeError(f"unsupported typed operation {op}")


def apply_op(op, a, b):
    if op == "+": return a + b
    if op == "-": return a - b
    if op == "*": return a * b
    if op == "==": return a == b
    if op == "!=": return a != b
    if op == "<": return a < b
    if op == ">": return a > b
    if op == "<=": return a <= b
    if op == ">=": return a >= b
    raise ValueError(op)
