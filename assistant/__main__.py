"""The assistant's commands.

    python -m assistant profile --out DIR [--names FILE] [--model NAME] [--num-ctx N] [--kv-cache TYPE]
                                [--fixed-sampling]
        write the two Hermes Agent profiles (chat, ask) under DIR, from the display names file and
        the settings' assistant.model and assistant.num_ctx (compose: the one-off `assistant-setup`
        service, no network); --kv-cache, Ollama's cache type as the settings give it (q8_0, or q4_0
        on a small GPU: DR-144); temperature 0 and a fixed seed on both profiles always (gold first's
        GF11, DR-267); --fixed-sampling is kept for the red team's compose and changes nothing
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
    p.add_argument("--num-ctx", type=int, help="the window Ollama serves, in tokens (default: assistant.num_ctx)")
    p.add_argument("--kv-cache", help="Ollama's cache type (default: q4_0 with assistant.small_gpu, else q8_0)")
    p.add_argument("--fixed-sampling", action="store_true",
                   help="kept for the red team's compose: every profile has temperature 0 and a fixed seed (GF11)")
    args = parser.parse_args(argv)

    from assistant import profile
    from pda import names, settings

    loaded = settings.load()
    model = args.model or loaded.get("assistant.model")
    if not settings.MODEL_NAME.match(model or ""):
        print("assistant: the model's name must be like qwen3.5:9b", file=sys.stderr)
        return 2
    context = args.num_ctx if args.num_ctx is not None else loaded.get("assistant.num_ctx")
    if not settings.NUM_CTX_LEAST <= context <= settings.NUM_CTX_MOST:
        print(f"assistant: the window must be from {settings.NUM_CTX_LEAST} to {settings.NUM_CTX_MOST} tokens",
              file=sys.stderr)
        return 2
    kv_cache = args.kv_cache or settings.KV_CACHE[loaded.get("assistant.small_gpu")]
    if kv_cache not in profile.KV_CACHE:
        print(f"assistant: Ollama's cache type is one of {', '.join(profile.KV_CACHE)}", file=sys.stderr)
        return 2
    written = profile.write(args.out, model, names.load(args.names, settings=loaded), fixed_sampling=True,
                            context=context, kv_cache=kv_cache)
    print(f"assistant: wrote {len(written)} files of the chat and ask profiles for {model} "
          f"({context}-token window, {kv_cache} cache)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
