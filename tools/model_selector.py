#!/usr/bin/env python3
"""Map readable Action form selections to stable model IDs."""
import argparse
import json
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "models.json"


def resolve(selection: str) -> str:
    models = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if selection in models:
        return selection
    for model_id, record in models.items():
        if selection == record["menu_label"]:
            return model_id
    raise ValueError("Unsupported model choice: " + repr(selection))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--resolve", required=True)
    arguments = parser.parse_args()
    try:
        print(resolve(arguments.resolve))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
