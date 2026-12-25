"""Test programs. Each is ordinary Qrisp source; `main` is the entry point."""

ADD = '''
def main():
    a = QuantumFloat(3); b = QuantumFloat(3)
    a[:] = 2; b[:] = 4
    h(a[0])
    res = a + b
    return res
'''

GROVER_FUNCS = '''
@auto_uncompute
def sqrt_oracle(qf):
    temp_qbool = (qf*qf == 0.25)
    z(temp_qbool)

def diffuser(qf):
    with conjugate(h)(qf):
        t = (qf == 0)
        z(t)
        t.uncompute()
'''

GROVER = GROVER_FUNCS + '''
def main():
    qf = QuantumFloat(3, -1, signed=True)
    h(qf)
    sqrt_oracle(qf)
    diffuser(qf)
    return qf
'''

JASP = '''
def main():
    a = QuantumFloat(3)
    h(a)
    b = measure(a)
    with control(b == 4):
        x(a[0])
    return measure(a)
'''

CONDITION = '''
def main():
    q = QuantumFloat(2)
    h(q)
    r = QuantumFloat(3)
    with q == 2:
        r += 3
    return r
'''

LIFTED_CALL = GROVER_FUNCS + '''
def square_is(qf, c):
    p = qf * qf
    t = (p == c)
    p.uncompute()
    return t

def main():
    qf = QuantumFloat(3, -1, signed=True)
    h(qf)
    t = square_is(qf, 0.25)
    z(t)
    t.uncompute()
    diffuser(qf)
    return qf
'''

CONST_ADD = '''
def main():
    a = QuantumFloat(3)
    a[:] = 7
    r = a + 2
    return r
'''

FANOUT = '''
def main():
    qf = QuantumFloat(3, -1, signed=True)
    h(qf)
    c = qf + 0
    return qf
'''

# ---------------------------------------------------------------- ill-typed programs
CONTROLLED_ENCODE = '''
def main():
    t = QuantumBool()
    h(t)
    a = QuantumFloat(2)
    with control(t):
        a[:] = 3
    s = a + 1
    a.uncompute()
    return s
'''

LOOP_KEEPS = '''
def main():
    q = QuantumFloat(2)
    h(q)
    b = measure(q)
    a = QuantumFloat(2)
    a[:] = 2
    for i in jrange(b):
        z(a[1])
    c = a + 1
    a.uncompute()
    return c
'''

NEGATIVE = {
    "aliasing via a call": ('''
def f(x, y):
    cx(x[0], y[0])

def main():
    a = QuantumFloat(2)
    h(a[0])
    f(a, a)
    return a
''', "Call", "P1"),
    "in-place a += a": ('''
def main():
    a = QuantumFloat(3)
    h(a[0])
    a += a
    return a
''', "Aliasing", "P1"),
    "raw gate on QuantumModulus": ('''
def main():
    m = QuantumModulus(5)
    m[:] = 4
    h(m[0])
    return m
''', "Gate", "P3"),
    "uncompute after h": ('''
def main():
    qf = QuantumFloat(2)
    h(qf)
    t = (qf == 1)
    h(t)
    t.uncompute()
    return qf
''', "Uncompute", "P5"),
    "carry value out of classical control": ('''
def main():
    a = QuantumFloat(2)
    h(a)
    b = measure(a)
    with control(b == 1):
        c = QuantumFloat(2)
    return c
''', "ClControl", "P1"),
    "copy of a quantum variable": ('''
def main():
    a = QuantumFloat(2)
    h(a)
    b = a
    return b
''', "Copy", None),
    "measurement under invert": ('''
def main():
    a = QuantumFloat(2)
    with invert():
        c = measure(a)
    return a
''', "Invert", None),
    "measurement under quantum control": ('''
def main():
    a = QuantumFloat(2)
    t = QuantumBool()
    h(t)
    with control(t):
        c = measure(a)
    return a
''', "QControl", None),
    "use after uncompute": ('''
def main():
    a = QuantumFloat(2)
    h(a)
    t = (a == 1)
    t.uncompute()
    z(t)
    return a
''', "Use", None),
    "static if on a measured value": ('''
def main():
    a = QuantumFloat(2)
    h(a)
    b = measure(a)
    if b == 1:
        x(a[0])
    return a
''', "Static if", None),
    "function leaves garbage": ('''
def f(q):
    t = (q == 1)
    z(t)

def main():
    a = QuantumFloat(2)
    h(a)
    f(a)
    return a
''', "Def", None),
    "encode under classical control, then uncompute": ('''
def main():
    q = QuantumFloat(2)
    h(q)
    b = measure(q)
    a = QuantumFloat(2)
    with control(b == 1):
        a[:] = 3
    a.uncompute()
    return q
''', "Uncompute", "P5"),
    "encode in a dynamic loop": ('''
def main():
    q = QuantumFloat(2)
    h(q)
    b = measure(q)
    a = QuantumFloat(2)
    for i in jrange(b):
        a[:] = 1
    a.uncompute()
    return q
''', "Encode", None),
    "delete of a variable that may not be zero": ('''
def main():
    a = QuantumFloat(2)
    a[:] = 1
    a.delete()
    b = QuantumFloat(2)
    return b
''', "Delete", "P5"),
    "uncompute inside classical control": ('''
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
''', "ClControl", None),
    "aliasing via permeable call (cz)": ('''
def g(x, y):
    cz(x[0], y[0])

def main():
    a = QuantumFloat(2)
    h(a[0])
    g(a, a)
    return a
''', "Call", "P1"),
    "encode invalidates dependent": ('''
def main():
    a = QuantumFloat(2)
    b = a + 1
    a[:] = 2
    b.uncompute()
    return a
''', "Uncompute", "P5"),
    "encode under self-control": ('''
def main():
    x = QuantumBool()
    with control(x):
        x[:] = True
    return x
''', "QControl", "P1"),
    "uncompute of phase-bearing call (qfree not pfree)": ('''
def mark(qf):
    t = (qf == 1)
    z(t)
    return t

def main():
    qf = QuantumFloat(2)
    h(qf)
    t = mark(qf)
    t.uncompute()
    return qf
''', "Uncompute", None),
    "use after free in conjugate": ('''
def main():
    a = QuantumFloat(2)
    with conjugate(z)(a):
        a.uncompute()
    b = QuantumFloat(2)
    return b
''', "Use", None),
    "uncompute invalidated by conjugate un-apply": ('''
def main():
    a = QuantumFloat(2)
    with conjugate(h)(a):
        t = (a == 0)
    t.uncompute()
    return a
''', "Uncompute", "P5"),
    "uncompute outer variable inside invert": ('''
def main():
    a = QuantumFloat(2)
    h(a[0])
    b = a + 1
    with invert():
        b.uncompute()
    return a
''', "Invert", "P1"),
    "returned parameter aliases caller register": ('''
def idf(q):
    return q

def main():
    a = QuantumFloat(2)
    h(a)
    b = idf(a)
    b.uncompute()
    c = QuantumFloat(2)
    return c
''', "Def", None),
    "reading control qubit inside quantum control": ('''
def main():
    t = QuantumBool()
    h(t)
    with control(t):
        z(t)
    return t
''', "QControl", "P1"),
    "in-place constant off target grid": ('''
def main():
    x = QuantumFloat(3)
    x[:] = 1
    x += 1.5
    return x
''', "InPlace", None),
}
