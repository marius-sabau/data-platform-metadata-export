#!/usr/bin/env python3
"""
Oracle Fusion (BI Cloud Connector) metadata export, read-only.

Fusion is SaaS, so there is no database to query. What BICC can tell us about your
extracts is:

  1. Extract job definitions        GET /biacm/rest/meta/jobs/{jobId}
  2. Data store (view object) columns GET /biacm/rest/meta/datastores/{dataStoreId}
  3. MANIFEST files BICC writes next to each extract (file names, dates and checksums)

This script only sends GET requests. It reads column definitions and job definitions,
never extracted data. The manifest step copies manifest files only; it skips the
zipped data files that sit next to them.

Usage
  python3 export_fusion_bicc.py \
      --base-url https://<your-pod>.fa.<region>.oraclecloud.com \
      --job-ids 300000123456789,300000123456790 \
      --manifests-from /path/where/you/downloaded/the/manifest/files \
      --out metadata_export/fusion

  --job-ids        BICC extract job IDs (BICC console > Manage Jobs).
  --datastores     Optional extra data store IDs, comma separated, if you'd rather list them.
  --manifests-from Optional folder holding manifest files you downloaded from your BICC
                   external storage (UCM, OCI Object Storage). Only files named MANIFEST*.MF
                   are copied.
  --user           BICC user name. The password is asked for and never stored.

Needs Python 3.8+ and no other packages. The user needs access to BICC; Oracle's guide
"Creating a Business Intelligence Cloud Extract" covers the roles under Provision Access.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import shutil
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone


def get_json(base_url: str, path: str, auth: str) -> dict:
    url = base_url.rstrip("/") + "/biacm/rest" + path
    req = urllib.request.Request(url, method="GET", headers={
        "Authorization": "Basic " + auth, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def find_datastore_ids(job: object) -> set[str]:
    """Collect data store IDs from a job definition, wherever they sit in the JSON."""
    found: set[str] = set()
    if isinstance(job, dict):
        for key, value in job.items():
            if key in ("dataStoreKey", "dataStoreId") and isinstance(value, str):
                found.add(value)
            else:
                found |= find_datastore_ids(value)
    elif isinstance(job, list):
        for item in job:
            found |= find_datastore_ids(item)
    return found


def safe_name(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--job-ids", default="")
    ap.add_argument("--datastores", default="")
    ap.add_argument("--manifests-from", default="")
    ap.add_argument("--user", default="")
    ap.add_argument("--out", default="fusion")
    args = ap.parse_args()

    os.makedirs(os.path.join(args.out, "jobs"), exist_ok=True)
    os.makedirs(os.path.join(args.out, "datastores"), exist_ok=True)
    os.makedirs(os.path.join(args.out, "manifests"), exist_ok=True)
    # The pod's host name only (no path, no credentials): it records which Fusion system this is.
    info = {"source": "fusion_bicc", "pod": urllib.parse.urlparse(args.base_url).hostname or "",
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "jobs": {}, "datastores": {}, "manifests": 0}

    job_ids = [j.strip() for j in args.job_ids.split(",") if j.strip()]
    datastores = {d.strip() for d in args.datastores.split(",") if d.strip()}

    if job_ids or datastores:
        user = args.user or input("BICC user: ")
        password = getpass.getpass("BICC password (not stored): ")
        auth = base64.b64encode(f"{user}:{password}".encode()).decode()

        for job_id in job_ids:
            try:
                job = get_json(args.base_url, f"/meta/jobs/{urllib.parse.quote(job_id)}", auth)
                with open(os.path.join(args.out, "jobs", f"{safe_name(job_id)}.json"), "w") as fh:
                    json.dump(job, fh, indent=2)
                ids = find_datastore_ids(job)
                datastores |= ids
                info["jobs"][job_id] = {"datastores": len(ids)}
                print(f"job {job_id}: {len(ids)} data stores")
            except Exception as exc:
                info["jobs"][job_id] = {"error": f"{type(exc).__name__}: {exc}"}
                print(f"job {job_id}: FAILED {exc}", file=sys.stderr)

        for ds in sorted(datastores):
            try:
                meta = get_json(args.base_url, f"/meta/datastores/{urllib.parse.quote(ds)}", auth)
                with open(os.path.join(args.out, "datastores", f"{safe_name(ds)}.json"), "w") as fh:
                    json.dump(meta, fh, indent=2)
                info["datastores"][ds] = {"columns": len(meta.get("columns") or [])}
                print(f"data store {ds}: {len(meta.get('columns') or [])} columns")
            except Exception as exc:
                info["datastores"][ds] = {"error": f"{type(exc).__name__}: {exc}"}
                print(f"data store {ds}: FAILED {exc}", file=sys.stderr)

    if args.manifests_from:
        for root, _, files in os.walk(args.manifests_from):
            for name in files:
                if name.upper().startswith("MANIFEST") and name.upper().endswith(".MF"):
                    shutil.copy2(os.path.join(root, name), os.path.join(args.out, "manifests", name))
                    info["manifests"] += 1
        print(f"manifests copied: {info['manifests']}")

    with open(os.path.join(args.out, "export_info.json"), "w") as fh:
        json.dump(info, fh, indent=2)
    print(f"Done. Files are in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
