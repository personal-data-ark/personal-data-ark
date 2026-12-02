"""The Ark's own name for what its users type (docs/designs/ark-rename.md, section 4; DR-311, DR-362).

`python -m ark.install` is the installer. The code stays in the `pda` package: this package holds the command alone,
and the own-data path's commands (`pda.settings`, `pda.upgrade`, `pda.gpu`, `pda.release`) move here when the
installer takes that path.
"""
