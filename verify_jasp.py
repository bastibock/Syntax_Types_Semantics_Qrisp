"""Quick local verification script for Qrisp 0.9.10 (run tomorrow before submitting).

Checks:
  1. Jasp addition & subtraction truncation (7+7, 1-7)
  2. Jasp @auto_uncompute silent no-op on sqrt_oracle
  3. Jasp .uncompute() / condition environment behavior
"""
from qrisp import QuantumFloat, QuantumBool, h, z, measure, auto_uncompute
from qrisp.jasp import jaspify

print("=== 1. Jasp arithmetic ===")
def jasp_add():
    a = QuantumFloat(3); b = QuantumFloat(3)
    a[:] = 7; b[:] = 7
    return measure(a + b)

def jasp_sub():
    a = QuantumFloat(3); b = QuantumFloat(3)
    a[:] = 1; b[:] = 7
    return measure(a - b)

print("Jasp u(3,0)(7) + u(3,0)(7) =", jaspify(jasp_add)())
print("Jasp u(3,0)(1) - u(3,0)(7) =", jaspify(jasp_sub)())

print("\n=== 2. Jasp @auto_uncompute ===")
@auto_uncompute
def sqrt_oracle(qf):
    t = (qf * qf == 0.25)
    z(t)

def grover_jasp():
    qf = QuantumFloat(3, -1, signed=True)
    h(qf)
    sqrt_oracle(qf)
    h(qf)
    return measure(qf)

# Note: run multiple shots or inspect probability of 0
zeros = sum(1 for _ in range(100) if jaspify(grover_jasp)() == 0)
print(f"Jasp H -> sqrt_oracle -> H: P(0) approx {zeros/100:.2f} (ideal 0.5625)")

print("\n=== 3. Jasp .uncompute() ===")
def jasp_unc():
    qf = QuantumFloat(2)
    h(qf)
    t = (qf == 1)
    z(t)
    t.uncompute()
    return measure(qf)

try:
    print("Jasp .uncompute() result:", jaspify(jasp_unc)())
except Exception as ex:
    print(f"Jasp .uncompute() raised {type(ex).__name__}: {ex}")
