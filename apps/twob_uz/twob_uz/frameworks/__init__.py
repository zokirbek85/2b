"""Accounting Framework registry (D3, task A1).

registry.py  validation of the three configuration documents and their dual-control snapshots
resolver.py  the only way other code should ask "which framework / rule version applies on this date"
seed.py      the frameworks and the rule versions whose legal source has been read on lex.uz

Only the *activated* configuration (active_config) is ever in force, as for approval rules.
"""

FRAMEWORK = "TwoB Accounting Framework"
RULE_VERSION = "TwoB Rule Set Version"
ASSIGNMENT = "TwoB Framework Assignment"
