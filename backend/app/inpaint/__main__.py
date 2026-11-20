"""Command-line runner for the local inpainting models."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import MODEL_IDS, remove_mask, status
from .download import download
from ..config import load_config


def main() -> None:
    parser = argparse.ArgumentParser(description="Fill masked regions of a manga page locally")
    parser.add_argument("--model", choices=MODEL_IDS, default="lama")
    parser.add_argument("--image", type=Path, help="source page")
    parser.add_argument("--mask", type=Path, help="grayscale mask; white is replaced")
    parser.add_argument("--output", type=Path, help="output PNG")
    parser.add_argument("--prompt")
    parser.add_argument(
        "--upsample-prompt", action="store_true",
        help="FLUX.3 only: expand the scene prompt locally (downloads optional upsampler on first use)",
    )
    parser.add_argument("--negative-prompt")
    parser.add_argument("--steps", type=int)
    parser.add_argument("--guidance", type=float)
    parser.add_argument("--strength", type=float)
    parser.add_argument("--resolution", type=int, choices=(512, 1024))
    parser.add_argument("--seed", type=int)
    parser.add_argument("--tile-size", type=int, default=512)
    parser.add_argument("--tile-context", type=int, default=128)
    parser.add_argument("--no-flat-fill", action="store_true", help="always run the model, even on flat colour")
    parser.add_argument("--download", action="store_true", help="prefetch this model's files")
    parser.add_argument("--all", action="store_true", help="prefetch every model")
    parser.add_argument("--status", action="store_true", help="print model availability as JSON")
    args = parser.parse_args()
    load_config()

    if args.status:
        print(json.dumps(status(), indent=2))
        return
    if args.download or args.all:
        download(
            tuple(MODEL_IDS) if args.all else (args.model,),
            upsample_prompt=args.upsample_prompt,
        )
        return
    if not args.image or not args.mask or not args.output:
        parser.error("--image, --mask and --output are required unless downloading or printing status")

    image = Image.open(args.image).convert("RGB")
    mask = Image.open(args.mask).convert("L")
    if image.size != mask.size:
        parser.error(f"image and mask dimensions differ: {image.size} vs {mask.size}")
    options = {
        "prompt": args.prompt,
        "upsamplePrompt": args.upsample_prompt,
        "negativePrompt": args.negative_prompt,
        "steps": args.steps,
        "guidanceScale": args.guidance,
        "strength": args.strength,
        "resolution": args.resolution,
        "seed": args.seed,
        "tileSize": args.tile_size,
        "tileContext": args.tile_context,
        "flatFill": not args.no_flat_fill,
    }
    result = remove_mask(
        np.asarray(image),
        np.asarray(mask),
        args.model,
        {key: value for key, value in options.items() if value is not None},
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(result, mode="RGB").save(args.output)
    print(args.output)


if __name__ == "__main__":
    main()
