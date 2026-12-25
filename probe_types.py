# Probe Qrisp's current result types for arithmetic and comparisons.
from qrisp import QuantumFloat, QuantumBool, h, multi_measurement

def desc(q):
    if isinstance(q, QuantumFloat):
        return f"QuantumFloat(msize={q.msize}, exponent={q.exponent}, signed={q.signed}) size={q.size}"
    return f"{type(q).__name__} size={q.size}"

cases = [
    ("u(3,0)+u(3,0)", lambda: QuantumFloat(3) + QuantumFloat(3)),
    ("u(3,0)+u(2,-1)", lambda: QuantumFloat(3) + QuantumFloat(2,-1)),
    ("s(3,0)+s(3,0)", lambda: QuantumFloat(3,signed=True) + QuantumFloat(3,signed=True)),
    ("u(3,0)+s(3,0)", lambda: QuantumFloat(3) + QuantumFloat(3,signed=True)),
    ("u(4,0)+u(2,0)", lambda: QuantumFloat(4) + QuantumFloat(2)),
    ("u(3,0)-u(3,0)", lambda: QuantumFloat(3) - QuantumFloat(3)),
    ("s(3,0)-s(3,0)", lambda: QuantumFloat(3,signed=True) - QuantumFloat(3,signed=True)),
    ("u(3,0)*u(3,0)", lambda: QuantumFloat(3) * QuantumFloat(3)),
    ("s(3,-1)*s(3,-1)", lambda: QuantumFloat(3,-1,signed=True) * QuantumFloat(3,-1,signed=True)),
    ("u(3,0)*s(3,0)", lambda: QuantumFloat(3) * QuantumFloat(3,signed=True)),
    ("u(3,-1)*u(2,1)", lambda: QuantumFloat(3,-1) * QuantumFloat(2,1)),
    ("u(3,0)+2", lambda: QuantumFloat(3) + 2),
    ("u(3,0)*3", lambda: QuantumFloat(3) * 3),
    ("u(3,0)==2", lambda: QuantumFloat(3) == 2),
    ("u(3,0)<u(3,0)", lambda: QuantumFloat(3) < QuantumFloat(3)),
]
for name, f in cases:
    try:
        r = f()
        print(f"{name:18s} -> {desc(r)}")
    except Exception as ex:
        print(f"{name:18s} -> ERROR {type(ex).__name__}: {ex}")

# in-place
a = QuantumFloat(3); b = QuantumFloat(3)
a += b
print("u(3,0) += u(3,0)   ->", desc(a))
# self multiplication
q = QuantumFloat(3,-1,signed=True)
try:
    r = q*q
    print("q*q (alias)        ->", desc(r))
except Exception as ex:
    print("q*q (alias)        -> ERROR", type(ex).__name__, ex)
