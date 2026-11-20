"""The assistant's GPU check (DR-143): the NVIDIA card's memory, as `nvidia-smi` gives it, against what
the settings' model wants at its window, said before the demo starts the assistant. It warns and never
refuses: on a card with less memory than the model wants (8 GB, like a GTX 1080), Ollama runs the part
that does not fit on the processor, slower, and the warning says so and which setting makes it smaller.

    python -m pda.gpu check     the card, the model's estimate, and a warning when it does not fit; exit 0
    python -m pda.gpu env       the assistant's lines of the compose file's values (model, window, cache
                                type), KEY=VALUE, for the demo to hand to compose (DR-144)

The estimates are GPU memory at the least window (65536 tokens) with an 8-bit cache: the default
model's measured (about 8.2 GB, DR-38), the small GPU's an estimate until tried. A model not listed
has none: the timing printout after the start (DR-145) says how it runs.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys

from pda import release, settings

# MiB: (the weights and Ollama's buffers, the window's cache at 65536 tokens in 8 bits)
NEEDS = {
    "qwen3.5:9b": (7400, 1000),     # measured: about 8.2 GB at 64K with q8_0 (DR-38)
    "qwen3.5:4b": (4000, 1000),     # an estimate (about 3.4 GB to download): untested
}
MUCH = 1500                          # MiB short: most of a layer stack on the processor, much slower
QUERY = ["--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"]


def need(model: str, num_ctx: int, small_gpu: bool) -> int | None:
    """The MiB of GPU memory `model` wants at `num_ctx` tokens with the settings' cache, or None."""
    if model not in NEEDS:
        return None
    weights, cache = NEEDS[model]
    cache = cache * num_ctx / settings.NUM_CTX_LEAST * (0.5 if small_gpu else 1.0)
    return round(weights + cache)


def cards(run=subprocess.run, which=shutil.which) -> list[tuple[str, int, int]] | None:
    """Each NVIDIA card as (name, total MiB, free MiB); None when nvidia-smi is not here or does not answer."""
    exe = which("nvidia-smi")
    if not exe:
        return None
    try:
        out = run([exe, *QUERY], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    found = []
    for line in (out.stdout or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3:
            continue
        try:
            found.append((parts[0][:80], int(parts[1]), int(parts[2])))
        except ValueError:
            continue
    return found or None


def verdict(found: list[tuple[str, int, int]] | None, model: str, num_ctx: int,
            small_gpu: bool) -> tuple[bool, list[str]]:
    """(fits, the lines to say). Never a refusal: the demo goes on whatever this says."""
    if not found:
        return False, ["gpu: warning: no NVIDIA GPU was found (nvidia-smi did not answer): the assistant's model "
                       "would run on the processor if at all, an answer taking minutes, and Docker may not start "
                       "Ollama without a GPU to pass through. The stand-in model (-Standin, --standin) needs none.",
                       "gpu: going on."]
    name, total, free = max(found, key=lambda card: card[1])
    wants = need(model, num_ctx, small_gpu)
    cache = settings.KV_CACHE[small_gpu]
    said = [f"gpu: {name}, {total} MiB ({free} MiB free)."]
    if wants is None:
        said.append(f"gpu: no estimate for {model}: the timing printout after the start says how it runs.")
        return True, said
    said.append(f"gpu: {model} wants about {wants} MiB at its {num_ctx}-token window with a {cache} cache.")
    if total >= wants and free >= wants:
        said.append("gpu: enough.")
        return True, said
    if total >= wants:
        said += [f"gpu: warning: only {free} MiB are free: another program uses the GPU (the Ark's own assistant, if it "
                 "is already up, is one). Close it before the assistant starts, or Ollama runs the part that "
                 "does not fit on the processor, slower.",
                 "gpu: going on."]
        return False, said
    short = wants - min(total, free)    # what the model cannot have now: other programs' use counts too
    slower = "much slower (most of it on the processor)" if short > MUCH else "slower"
    said.append(f"gpu: warning: this GPU has {short} MiB less than {model} wants, so Ollama runs the part that "
                f"does not fit on the processor: the model loads and answers {slower}.")
    small = need(settings.SMALL_GPU_MODEL, num_ctx, True)
    if not small_gpu:
        said.append(f"gpu: for a smaller, faster setup set `assistant.small_gpu: true` in settings.yaml: "
                    f"{settings.SMALL_GPU_MODEL} (about {small} MiB, its answers less careful) and a "
                    f"{settings.KV_CACHE[True]} cache.")
    else:
        said.append("gpu: set `assistant.model` in settings.yaml to a smaller tag of Ollama's library"
                    + (f" (or leave it null: {settings.SMALL_GPU_MODEL})" if model != settings.SMALL_GPU_MODEL else "")
                    + ".")
    if num_ctx > settings.NUM_CTX_LEAST:
        said.append(f"gpu: or a smaller `assistant.num_ctx` ({settings.NUM_CTX_LEAST} at least).")
    said.append("gpu: going on; the timing printout after the start says how slow.")
    return False, said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pda.gpu", description="The assistant's GPU check.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="say whether the GPU fits the settings' model (never refuses)").add_argument(
        "--json", action="store_true", help="the envelope on stdout (docs/commands.md)")
    sub.add_parser("env", help="the assistant's compose values (PDA_ASSISTANT_*)")
    args = parser.parse_args(argv)
    as_json = getattr(args, "json", False)
    moved = release.gate("pda.gpu", args.command, args)       # both read-only: the one shared check (DR-130)
    if moved:
        if as_json:
            from pda import output
            return output.emit_codes("pda.gpu check", [("settings.refused", {"error": moved})], 2)
        print(moved, file=sys.stderr)
        return 2
    try:
        loaded = settings.load()
    except settings.SettingsError as exc:
        if as_json:
            from pda import output
            return output.emit_codes("pda.gpu check", [("settings.refused", {"error": str(exc)})], 2)
        print(exc, file=sys.stderr)
        return 2
    if args.command == "env":
        for key, value in settings.assistant_env(loaded.data).items():
            print(f"{key}={value}")
        return 0
    found = cards()
    fits, said = verdict(found, loaded.get("assistant.model"), loaded.get("assistant.num_ctx"),
                         loaded.get("assistant.small_gpu"))
    if as_json:
        from pda import output

        card = max(found, key=lambda c: c[1]) if found else None
        data = {"card": card[0] if card else None, "memory_mib": card[1] if card else None,
                "free_mib": card[2] if card else None,
                "wants_mib": need(loaded.get("assistant.model"), loaded.get("assistant.num_ctx"),
                                  loaded.get("assistant.small_gpu")),
                "verdict": "pass" if fits else "warn"}
        lines = [("gpu.small" if "warning" in each else "gpu.said", {"said": each}) for each in said]
        lines.append(("gpu.fits", {"said": "gpu: the model fits"}) if fits else
                     ("gpu.small", {"said": "gpu: the model may not fit as it is set: see the lines above"}))
        return output.emit_codes("pda.gpu check", lines, 0, data)
    print("\n".join(said), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
