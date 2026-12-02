"""The installer: from a clone to a running demo you understand (docs/designs/install.md; DR-174).

`python -m pda.install` installs and runs the Ark's demo on the made-up life, tours it and, if the user
chooses, connects their own AI to it. It is built in parts (the design's section 11); this release holds
Part 1: the questions manifest (`manifest.py`), the passages it quotes (`docs.py`) and the render and
read-back of `settings.yaml` (`engine.py`), each checked by `pda.settings.validate`; and Part 2 (DR-177 to
DR-180): the engine in agent mode (`__main__.py`: plan, prepare, questions, answer, explain, apply, check), the
draft and apply (`engine.py`), the preflight and the check (`check.py`), the start in `ark-demo` (`start.py`), the
install record and its tie (`record.py`), and the codes (`codes.py`) of the envelope (`pda/output.py`); and
Part 4.1 (DR-200 to DR-208): the tour, its words in `tour.py` and its walk and `build/install/tour.json` in
`tour_run.py`; and Part 6.1 (DR-218 to DR-222): the one secret, typed by the user into its own prompt
(`secrets.py`), Funnel's start (`start.py`) and `connect --off funnel` (`connect.py`).
"""
