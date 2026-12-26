from qrisp import QuantumFloat, QuantumBool, QuantumChar, QuantumModulus, h
# Encodings: decoder over all bit patterns
for args in [(3,0,False),(3,0,True),(2,-1,True)]:
    q = QuantumFloat(args[0], args[1], signed=args[2])
    print(f"QuantumFloat{args}: size={q.size}", [q.decoder(i) for i in range(2**q.size)])
qm = QuantumModulus(5)
print("QuantumModulus(5): size", qm.size, [qm.decoder(i) for i in range(2**qm.size)])
qc = QuantumChar()
print("QuantumChar: size", qc.size, "first/last", qc.decoder(0), qc.decoder(2**qc.size-1))
qb = QuantumBool(); print("QuantumBool:", [qb.decoder(i) for i in range(2)])
# Overflow with a classical operand
a = QuantumFloat(3); a[:] = 7
r = a + 2
print("u3(7)+2 ->", r.get_measurement(), "type msize", r.msize)
# a+b example from the paper
a = QuantumFloat(3); b = QuantumFloat(3); a[:] = 2; b[:] = 4; h(a[0])
print("a+b:", (a+b).get_measurement())
