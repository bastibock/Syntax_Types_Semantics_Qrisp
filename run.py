"""Run a core program: check + elaborate, then execute; returns the output distribution."""
from elab import check
from machine import Config, run, distribution


def execute(source, entry="main", checked=True):
    instrs, effect = check(source, entry)
    branches = run(instrs, Config())
    checks = sum(c.checks for _, c in branches)
    return distribution(branches), effect, checks
