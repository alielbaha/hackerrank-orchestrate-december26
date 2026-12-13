"""Verify authentication and strict Luna text and image responses without release data."""

from argparse import ArgumentParser
from io import BytesIO
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw
from observation_cache import write_json
from production.gemini import ModelCalls
from production.luna import Luna, credential
from production.media import Asset
from production.rules import BOOL, STR, fields, obj


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    model = "gpt-6-luna"
    transport = Luna(credential("OPENAI_API_KEY", root))
    schema = obj(confirmed=BOOL, visible_text=STR)
    output = []
    with Image.new("RGB", (420, 120), "white") as image:
        ImageDraw.Draw(image).text((30, 40), "VIOLET 483", fill="black", font_size=34)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
    asset = Asset("synthetic", "image/png", buffer.getvalue(), "synthetic", "image", "")

    def record(step, **detail):
        output.append({"step": step, **detail})

    def checked(expected):
        def verify(raw):
            fields(raw, ("confirmed", "visible_text"))
            if raw != {"confirmed": True, "visible_text": expected}:
                raise ValueError("Unexpected structured response to synthetic smoke")
            return raw
        return verify

    try:
        for effort, text, assets, expected in (
            ("high", "Confirm this request and return empty visible_text.", (), ""),
            ("high", "Confirm and transcribe the text in the synthetic image verbatim.", (asset,), "VIOLET 483"),
        ):
            calls = ModelCalls(transport, {"reasoning": [(model, effort)]}, attempts=1)
            calls.run(record, "synthetic_responses_smoke", text, {}, assets, schema, checked(expected))
    finally:
        write_json(args.receipt, output)
    print("Authenticated Luna structured text and image responses passed at high.")


if __name__ == "__main__":
    main()
