#!/usr/bin/env python3
"""
Check and package a metadata export before you share it.

    python3 package_export.py metadata_export [--pseudonymize-users]

What it does
  1. Lists every file in the export folder with its size and row count, so you can
     see exactly what you're about to send (written to CONTENTS.txt).
  2. Warns about anything that doesn't belong in a metadata export: data files
     (.zip, .parquet, .xlsx), or files with many more rows than metadata usually has.
  3. Replaces the names of cloud storage (Amazon, Google and Oracle buckets, Azure containers
     and accounts, Databricks mount points) with codes like <storage-3f9a2c1b7d>, wherever an
     address appears: file locations, view text, PL/SQL source. The same storage gets the same
     code, and folder and file names are kept. Codes the Databricks export already wrote stay.
  4. With --pseudonymize-users, replaces e-mail addresses (user names in lineage, job
     owners and declared/teams.csv) with stable codes like user_3f9a2c. The table that
     maps codes back to names is written to users_map.csv OUTSIDE the export folder,
     and stays with you.
  5. Writes metadata_export.zip next to the folder.

Python 3.8+, no other packages. Nothing is sent anywhere: you send the zip yourself.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import re
import sys
import zipfile

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
NAME = "[A-Za-z0-9._@:$*%~-]+"
STORAGE_HOST = (r"[A-Za-z0-9.@:-]*(?:amazonaws\.com|(?:blob|dfs)\.core\.[a-z.]+|storage\.googleapis\.com|"
                r"storage\.cloud\.google\.com|cloudflarestorage\.com|objectstorage\.[a-z0-9.-]+)(?::[0-9]+)?")
STORAGE_START = re.compile(r"(?i)^(https?://|(?:s3[an]?|gs|r2|oci|abfss?|wasbs?|adl)://|(?:dbfs:/*|/dbfs)/mnt/)")
STORAGE = re.compile(
    rf"(?i)https?://{STORAGE_HOST}(?:/n/{NAME}/b/{NAME}|/{NAME})?"                       # https address: host and bucket
    rf"|(?<![A-Za-z0-9])(?:s3[an]?|gs|r2|oci|abfss?|wasbs?|adl)://{NAME}(?![A-Za-z0-9._@:$*%~<-])"  # s3://, gs://, abfss:// ...
    rf"|(?:dbfs:/*|/dbfs)/mnt/{NAME}")                                                  # Databricks mount points
TEXT_FILES = (".csv", ".json", ".txt", ".log", ".mf", ".md")
NOT_METADATA = (".zip", ".parquet", ".xlsx", ".xls", ".avro", ".orc", ".dmp")


def code_for(name: str, salt: str) -> str:
    return "user_" + hashlib.sha256((salt + name.lower()).encode()).hexdigest()[:6]


def hide_storage(text: str, salt: str, codes: dict) -> str:
    def code(m):
        start = STORAGE_START.match(m[0])[1]
        name = m[0][len(start):].lower()
        codes.setdefault(name, hashlib.sha256((salt + name).encode()).hexdigest()[:10])
        return f"{start}<storage-{codes[name]}>"
    return STORAGE.sub(code, text)


def count_rows(path: str) -> int:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return max(sum(1 for _ in fh) - 1, 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--pseudonymize-users", action="store_true")
    args = ap.parse_args()
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        print(f"Not a folder: {folder}", file=sys.stderr)
        return 1

    warnings, listing, mapping, storage = [], [], {}, {}
    salt = hashlib.sha256(os.urandom(16)).hexdigest()

    for root, _, files in os.walk(folder):
        for name in sorted(files):
            path = os.path.join(root, name)
            rel = os.path.relpath(path, folder)
            low = name.lower()
            if low in ("contents.txt",):
                continue
            if low.endswith(NOT_METADATA):
                warnings.append(f"{rel}: looks like a data file, not metadata. Remove it before sending.")
            if low.endswith(TEXT_FILES):
                with open(path, encoding="utf-8", errors="surrogateescape", newline="") as fh:
                    text = fh.read()
                new = hide_storage(text, salt, storage)
                if args.pseudonymize_users:
                    new = EMAIL.sub(lambda m: mapping.setdefault(m[0].lower(), code_for(m[0], salt)), new)
                if new != text:
                    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
                        fh.write(new)
            rows = count_rows(path) if low.endswith(".csv") else ""
            if rows and rows > 2_000_000:
                warnings.append(f"{rel}: {rows:,} rows is a lot for metadata. Check the scope.")
            listing.append(f"{rel}\t{os.path.getsize(path):,} bytes" + (f"\t{rows:,} rows" if rows != "" else ""))

    with open(os.path.join(folder, "CONTENTS.txt"), "w") as fh:
        fh.write("Files in this export\n\n" + "\n".join(listing) + "\n")
        if warnings:
            fh.write("\nWarnings\n\n" + "\n".join(warnings) + "\n")

    if storage:
        print(f"Replaced {len(storage)} storage names with codes.")
    if mapping:
        map_path = os.path.join(os.path.dirname(folder), "users_map.csv")
        with open(map_path, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["code", "user"])
            for user, code in sorted(mapping.items(), key=lambda kv: kv[1]):
                w.writerow([code, user])
        print(f"Replaced {len(mapping)} user names. The key is in {map_path} (keep it, don't send it).")

    zip_path = folder.rstrip(os.sep) + ".zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(folder):
            for name in files:
                full = os.path.join(root, name)
                zf.write(full, os.path.relpath(full, os.path.dirname(folder)))

    print("\n".join(listing))
    for w in warnings:
        print("WARNING:", w)
    print(f"\nPackaged {len(listing)} files into {zip_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
