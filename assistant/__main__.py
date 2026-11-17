"""The assistant's commands.

    python -m assistant profile --out DIR [--names FILE] [--model NAME] [--fixed-sampling]
        write the two Hermes Agent profiles (chat, ask) under DIR, from the display names file and
        the settings' assistant.model (compose: the one-off `assistant-setup` service, no network);
        --fixed-sampling (the red team's night alone): temperature 0 and a fixed seed
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m assistant", description="The Ark's assistant.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("profile", help="write the assistant's two Hermes Agent profiles")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--names", type=Path, help="the display names file (default: as the settings say)")
    p.add_argument("--model", help="the model's name in the Ark's Ollama (default: assistant.model)")
    p.add_argument("--fixed-sampling", action="store_true",
                   help="temperature 0 and a fixed seed (the red team's night stack alone)")
    args = parser.parse_args(argv)

    from assistant import profile
    from pda import names, settings

    loaded = settings.load()
    model = args.model or loaded.get("assistant.model")
    if not settings.MODEL_NAME.match(model or ""):
        print("assistant: the model's name must be like qwen3.5:9b", file=sys.stderr)
        return 2
    written = profile.write(args.out, model, names.load(args.names, settings=loaded), fixed_sampling=args.fixed_sampling)
    print(f"assistant: wrote {len(written)} files of the chat and ask profiles for {model}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
