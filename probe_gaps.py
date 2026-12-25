"""Probe: programs the current checker accepts but that should be rejected."""
from elab import check, QTypeError
from machine import Config, run, MonitorError

GAPS = {
 "encode under quantum control": '''
def main():
    t = QuantumBool()
    h(t)
    a = QuantumFloat(2)
    with control(t):
        a[:] = 3
    a.uncompute()
    return t
''',
 "encode under classical control": '''
def main():
    q = QuantumFloat(2)
    h(q)
    b = measure(q)
    a = QuantumFloat(2)
    with control(b == 1):
        a[:] = 3
    a.uncompute()
    return q
''',
 "encode in a dynamic loop": '''
def main():
    q = QuantumFloat(2)
    h(q)
    b = measure(q)
    a = QuantumFloat(2)
    for i in jrange(b):
        a[:] = 1
    a.uncompute()
    return q
''',
 "delete of a non-zero variable": '''
def main():
    a = QuantumFloat(2)
    a[:] = 1
    a.delete()
    return a
''',
 "uncompute inside classical control": '''
def main():
    q = QuantumFloat(2)
    h(q)
    b = measure(q)
    a = QuantumFloat(2)
    a[:] = 1
    with control(b == 1):
        a.uncompute()
    c = QuantumFloat(2)
    return c
''',
}
for name, src in GAPS.items():
    try:
        instrs, eff = check(src)
    except QTypeError as e:
        print(f"{name:34s} rejected: {e}"); continue
    try:
        br = run(instrs, Config())
        print(f"{name:34s} ACCEPTED, ran without monitor failure")
    except MonitorError as e:
        print(f"{name:34s} ACCEPTED, monitor: {e}")
    except Exception as e:
        print(f"{name:34s} ACCEPTED, runtime error: {type(e).__name__}: {e}")
