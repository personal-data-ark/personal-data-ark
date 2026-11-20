"""The installer: from a clone to a running demo you understand (docs/designs/install.md; DR-174).

`python -m pda.install` installs and runs the Ark's demo on the made-up life, tours it and, if the user
chooses, connects their own AI to it. It is built in parts (the design's section 11); this release holds
Part 1: the questions manifest (`manifest.py`), the passages it quotes (`docs.py`) and the render and
read-back of `settings.yaml` (`engine.py`), each checked by `pda.settings.validate`.
"""
