"""Earlier counterexamples plus new variants on the updated checker. Usage: python counterexamples.py <interpreter folder>"""
import sys, signal
sys.path.insert(0,sys.argv[1])
from elab import QTypeError, Checker
from machine import Config, run, distribution, MonitorError
P={}
def add(n,exp,src): P[n]=(exp,src)
add("1a z(t) inside control(t)","reject",'''
def main():
    t = QuantumBool(); h(t)
    with control(t):
        z(t)
    return t
''')
add("1b typed op reads the control","reject",'''
def main():
    t = QuantumBool(); h(t)
    with control(t):
        s = (t == True)
    return s
''')
add("1c nested control(t) inside control(t)","reject",'''
def main():
    t = QuantumBool(); h(t)
    a = QuantumFloat(2)
    with control(t):
        with control(t):
            x(a[0])
    return a
''')
add("1d typed op inside a function called with the control","reject",'''
def f(t):
    s = (t == True)
    z(s)
    s.uncompute()
def main():
    t = QuantumBool(); h(t)
    with control(t):
        f(t)
    return t
''')
add("2a identity function","reject",'''
def idf(q):
    return q
def main():
    a = QuantumFloat(2); h(a)
    c = QuantumFloat(2)
    b = idf(a)
    b.uncompute()
    return c
''')
add("3a function uncomputes its parameter","reject",'''
def kill(t):
    t.uncompute()
def main():
    a = QuantumFloat(2); h(a)
    t = (a == 1)
    kill(t)
    return a
''')
add("3b same, returns a result that is then uncomputed","reject",'''
def f(t):
    t.uncompute()
    r = QuantumFloat(1)
    return r
def main():
    a = QuantumFloat(2); h(a)
    t = (a == 1)
    r = f(t)
    r.uncompute()
    return a
''')
add("3c function encodes its parameter","reject",'''
def init(a):
    a[:] = 3
def main():
    a = QuantumFloat(2)
    init(a)
    b = QuantumFloat(1)
    return b
''')
add("4a classical var bound only in a classical branch","reject",'''
def main():
    a = QuantumFloat(2); h(a)
    b = measure(a)
    q = QuantumFloat(2); h(q)
    with control(b == 1):
        c = measure(q)
    r = QuantumFloat(2)
    with control(c == 1):
        x(r[0])
    return r
''')
add("4b same, but c existed before the branch","reject",'''
def main():
    a = QuantumFloat(2); h(a)
    b = measure(a)
    c = 0
    q = QuantumFloat(2); h(q)
    with control(b == 1):
        c = measure(q)
    r = QuantumFloat(2)
    with control(c == 1):
        x(r[0])
    return r
''')
add("4c counter updated in a jrange loop (should be 3)","reject",'''
def main():
    q = QuantumFloat(2)
    s = measure(q)
    for i in jrange(3):
        s = s + 1
    r = QuantumFloat(3)
    r[:] = s
    return r
''')
add("5a invert block with a classical assignment","runs",'''
def main():
    a = QuantumFloat(2); h(a)
    b = measure(a)
    r = QuantumFloat(2)
    with invert():
        c = b + 1
        with control(c == 2):
            x(r[0])
    return r
''')
add("5b pfree call: jrange + classical assignment, then uncompute","runs",'''
def g(q):
    t = QuantumBool()
    for i in jrange(3):
        j = i + 0
        with control(j == 2):
            cx(q[0], t[0])
    return t
def main():
    a = QuantumFloat(2); h(a)
    t = g(a)
    t.uncompute()
    return a
''')
add("5c same without the assignment","runs",'''
def g(q):
    t = QuantumBool()
    for i in jrange(3):
        with control(i == 2):
            cx(q[0], t[0])
    return t
def main():
    a = QuantumFloat(2); h(a)
    t = g(a)
    t.uncompute()
    return a
''')
add("6a x += 1.5 (static, off grid)","reject",'''
def main():
    x1 = QuantumFloat(3)
    x1[:] = 1
    x1 += 1.5
    return x1
''')
add("6b x += m, m measured, off grid at run time","run-time error",'''
def main():
    q = QuantumFloat(2, -1)
    q[:] = 1.5
    m = measure(q)
    x1 = QuantumFloat(3)
    x1[:] = 1
    x1 += m
    return x1
''')
add("6c x += 2.0000001","reject",'''
def main():
    x1 = QuantumFloat(3)
    x1[:] = 1
    x1 += 2.0000001
    return x1
''')
add("6d a + 0.1","reject",'''
def main():
    a = QuantumFloat(3)
    r = a + 0.1
    return r
''')
add("6e a == 0.1 (paper: static operands must be dyadic)","reject",'''
def main():
    a = QuantumFloat(3)
    r = (a == 0.1)
    return r
''')
add("6f a + 2**-21","runs or reject",'''
def main():
    a = QuantumFloat(1)
    r = a + 2**-21
    return r
''')
add("7a arithmetic on QuantumModulus","reject",'''
def main():
    m = QuantumModulus(5)
    m[:] = 3
    r = m + 1
    return r
''')
add("7b arithmetic on QuantumBool","reject",'''
def main():
    m = QuantumBool()
    r = m + 1
    return r
''')
add("8a measurement in a static range loop","Fig. 2: reject",'''
def main():
    q = QuantumFloat(2)
    for i in range(2):
        h(q[0])
        m = measure(q)
    return q
''')
class TO(Exception): pass
def al(*_): raise TO()
signal.signal(signal.SIGALRM,al)
for n,(exp,src) in P.items():
    signal.alarm(6)
    try: c=Checker(src); ins,eff=c.elaborate()
    except QTypeError as e: print(f"{n:62s} [{exp:14s}] rejected: {str(e)[:70]}"); continue
    except TO: print(f"{n:62s} [{exp:14s}] CHECKER HANGS"); continue
    except Exception as e: print(f"{n:62s} [{exp:14s}] CHECKER CRASH {type(e).__name__}: {str(e)[:60]}"); continue
    finally: signal.alarm(0)
    try:
        br=run(ins,Config()); d=distribution(br); live=set(c.G); lay=set(br[0][1].layout); extra=""
        if lay-live: extra=f"  LEAK {sorted(lay-live)}"
        print(f"{n:62s} [{exp:14s}] ACCEPTED {d}{extra}")
    except MonitorError as e: print(f"{n:62s} [{exp:14s}] ACCEPTED -> MONITOR {str(e)[:70]}")
    except Exception as e: print(f"{n:62s} [{exp:14s}] ACCEPTED -> CRASH {type(e).__name__}: {str(e)[:60]}")
