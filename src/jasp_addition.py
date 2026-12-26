from qrisp import QuantumFloat, measure
from qrisp.jasp import jaspify
def main():
    a = QuantumFloat(3); b = QuantumFloat(3)
    a[:] = 7; b[:] = 7
    r = a + b
    return measure(r)
print("Jasp  a+b with 7+7 ->", jaspify(main)())
a = QuantumFloat(3); b = QuantumFloat(3); a[:] = 7; b[:] = 7
print("Plain a+b with 7+7 ->", (a + b).get_measurement())
def main2():
    a = QuantumFloat(3, signed=True); b = QuantumFloat(2, -1)
    a[:] = -3; b[:] = 1.5
    r = a + b
    return measure(r)
print("Jasp  s(3,0)(-3) + u(2,-1)(1.5) ->", jaspify(main2)())
a = QuantumFloat(3, signed=True); b = QuantumFloat(2, -1); a[:] = -3; b[:] = 1.5
print("Plain same ->", (a + b).get_measurement())
