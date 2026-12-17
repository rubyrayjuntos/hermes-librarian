"""Offline harness for the HM-00E.1a custody protocol (#235).

Pure Python, standard library only. No database, network, model or Hermes import.
Nothing here is production code: it generates synthetic writes, checks observation
logs independently, and evaluates pilot tolerances with exact decimal arithmetic.

Modules:
  generator  deterministic synthetic writes and exact UTF-8 byte lanes
  checker    independent outcome checks; never passes a zero denominator
  budget     pilot tolerances as exact comparisons with explicit boundaries
  manifest   protocol manifest validation and pass eligibility
  fixtures   synthetic observation logs: one clean and several faulty
  selftest   writes the harness self-test sample (not a candidate result)
"""
