"""Populate the config database from the existing configuration.

Run this once to move configuration off the spreadsheet:

    python migrate_config.py              # from the spreadsheet
    python migrate_config.py --from-file  # from data/texts.json, no network
    python migrate_config.py --check      # report only, change nothing

It is safe to re-run: importing the same values is a no-op, so the version
counter does not move and the bot does not reload for nothing.

Until this is run the bot behaves exactly as before, reading data/texts.json.
Afterwards the database wins and the JSON file stays as the fallback.
"""

import argparse
import json
import logging
import sys

import configstore
import registry
import texts

logger = logging.getLogger("migrate_config")


def load_from_spreadsheet() -> dict[str, str]:
    import sheets
    from config import TEXTS_RANGE_NAME

    return sheets.read_key_values(TEXTS_RANGE_NAME)


def load_from_file() -> dict[str, str]:
    path = texts.TEXTS_PATH
    if not path.exists():
        raise SystemExit(f"{path} does not exist; run without --from-file to read the sheet")
    return json.loads(path.read_text(encoding="UTF-8"))


def describe(mapping: dict[str, str]) -> int:
    """Report what would be imported. Returns the number of problems found."""
    known = set(registry.BY_KEY)
    incoming = set(mapping)

    undescribed = sorted(incoming - known)
    absent = sorted(
        key for key in known - incoming
        if not registry.BY_KEY[key].deprecated and key not in texts.FALLBACKS
    )
    lists = sorted(incoming & registry.LIST_KEYS)

    print(f"keys to import        : {len(incoming)}")
    print(f"  of which lists      : {len(lists)} -> {', '.join(lists)}")
    print(f"  scalar settings     : {len(incoming) - len(lists)}")

    problems = 0
    if undescribed:
        print(f"\nNOT described by the registry ({len(undescribed)}):")
        for key in undescribed:
            print(f"  {key}")
        print("  These would be imported but no UI field would show them.")
        problems += len(undescribed)

    if absent:
        print(f"\nDescribed but missing from the source ({len(absent)}):")
        for key in absent:
            print(f"  {key}  — {registry.BY_KEY[key].label_uk}")
        print("  The bot would fall back to FALLBACKS or show [KEY].")
        problems += len(absent)

    for key, value in sorted(mapping.items()):
        field = registry.BY_KEY.get(key)
        if not field:
            continue
        for placeholder in field.placeholders:
            if placeholder not in value:
                print(f"\n{key} is missing its required {placeholder}")
                problems += 1
        if not field.is_list and len(value) > field.max_length:
            print(f"\n{key} is {len(value)} chars, over its {field.max_length} limit")
            problems += 1

    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--from-file", action="store_true",
        help=f"read {texts.TEXTS_PATH} instead of the spreadsheet",
    )
    parser.add_argument(
        "--check", action="store_true", help="report what would happen, change nothing"
    )
    parser.add_argument(
        "--export", metavar="PATH",
        help="after importing, write a flat JSON backup to PATH",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(message)s")

    mapping = load_from_file() if args.from_file else load_from_spreadsheet()
    if not mapping:
        raise SystemExit("the source returned no configuration; refusing to import nothing")

    problems = describe(mapping)

    if args.check:
        print(f"\n--check: nothing written. {problems} problem(s) found.")
        return 1 if problems else 0

    before = configstore.config_version()
    scalars, lists = configstore.import_mapping(mapping, changed_by="migration")
    after = configstore.config_version()

    print(f"\nimported {scalars} settings and {lists} lists")
    print(f"config version {before} -> {after}")

    # Verify by exporting and comparing, so a silent partial import is caught.
    exported = configstore.export_mapping()
    differing = sorted(k for k in mapping if exported.get(k) != mapping[k])
    if differing:
        print(f"\nWARNING: {len(differing)} value(s) did not round-trip: {differing}")
        return 1
    print(f"verified: all {len(mapping)} values round-trip identically")

    if args.export:
        target = configstore.export_json(args.export)
        print(f"backup written to {target}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
