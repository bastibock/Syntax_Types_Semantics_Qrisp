"""Is the extra qubit of Qrisp's a + b observable? Only through a later modular in-place operation."""
import io, contextlib
from run import execute
SRC = '''
def main():
    a = QuantumFloat(3); b = QuantumFloat(3)
    a[:] = 7; b[:] = 7
    r = a + b
    r += 4
    return r
'''
ours, _, _ = execute(SRC)
ns = {}
with contextlib.redirect_stdout(io.StringIO()):
    exec("from qrisp import *\n" + SRC, ns)
    r = ns["main"]()
    theirs = r.get_measurement()
print("reference interpreter (r : QuantumFloat(4)):", ours)
print("Qrisp 0.9.10 (r has", r.size, "qubits):", theirs)
