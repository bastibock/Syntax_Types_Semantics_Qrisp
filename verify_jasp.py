"""Jasp checks behind Section 6.1 (tested with Qrisp 0.9.10).

  1. sums and differences keep the first operand's type
  2. products ignore the sign, and q*q also ignores the exponent
  3. @auto_uncompute has no effect and raises no error
  4. .uncompute() raises an AttributeError
"""
import collections, contextlib, io, sys
from qrisp import QuantumFloat, h, measure, auto_uncompute
from qrisp.jasp import jaspify

SHOTS = int(sys.argv[1]) if len(sys.argv) > 1 else 2000


def quiet(f):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return f()


def both(name, build):
    """Value of a deterministic program in Qrisp's standard pipeline and in Jasp."""
    std = list(quiet(lambda: build().get_measurement()))[0]
    jsp = float(quiet(lambda: jaspify(lambda: measure(build()))()))
    print(f"  {name:34s} standard {float(std):7g}   Jasp {jsp:7g}")


def qf(n, e, signed):
    return QuantumFloat(n, e, signed=signed)


def binary(A, x, B, y, op):
    def build():
        a = qf(*A); b = qf(*B)
        a[:] = x; b[:] = y
        return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b}[op]()
    return build


def square(A, x):
    def build():
        a = qf(*A); a[:] = x
        return a * a
    return build


U3, S3, HALF = (3, 0, False), (3, 0, True), (3, -1, True)      # (n, exponent, signed)
print("1. sums and differences")
both("7 + 7", binary(U3, 7, U3, 7, "+"))
both("1 - 7", binary(U3, 1, U3, 7, "-"))
both("-3 + 1.5", binary(S3, -3, (2, -1, False), 1.5, "+"))
print("2. products")
both("7 * 7", binary(U3, 7, U3, 7, "*"))
both("-3 * 2", binary(S3, -3, U3, 2, "*"))
both("q*q, q = 0.5 (n=3, e=-1, signed)", square(HALF, 0.5))
both("q*q, q = -0.5 (n=3, e=-1, signed)", square(HALF, -0.5))


@auto_uncompute
def flag_only(q):
    t = (q == 1)            # computed and never used: after uncomputation this is the identity


def interference():
    q = QuantumFloat(1)
    h(q); flag_only(q); h(q)
    return q


print("3. @auto_uncompute: H, f, H must return 0 with certainty (1/2 if the flag is never uncomputed)")
print("  standard P(0) =", quiet(lambda: interference().get_measurement()).get(0, 0))
run = quiet(lambda: jaspify(lambda: measure(interference())))
zeros = sum(float(quiet(run)) == 0 for _ in range(SHOTS)); p = zeros / SHOTS
print(f"  Jasp     P(0) = {p:.3f} +- {(p * (1 - p) / SHOTS) ** 0.5:.3f}  ({SHOTS} shots)")


def explicit():
    q = QuantumFloat(2); h(q)
    t = (q == 1)
    t.uncompute()
    return measure(q)


print("4. .uncompute()")
try:
    print("  Jasp returned", quiet(lambda: jaspify(explicit)()))
except Exception as ex:
    print(f"  Jasp raised {type(ex).__name__}: {ex}")
