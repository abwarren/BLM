#!/usr/bin/env python3
"""PHASE 7.6/7.7 — reconcile the migration manifest against a destination root.

Runs on the destination (EC2) or any host that can see the destination tree:

    phase7_reconcile.py --manifest docs/migration/BLM_MIGRATION_MANIFEST.csv \
                        --root /srv/blm/data --out reconcile.json

For every manifest row it checks that the destination file exists, has the
exact recorded size, and (for files <= 64 MiB) matches the recorded SHA-256.
Files larger than 64 MiB are covered by the chunk-level SHA-256 verification
done during upload and restore; their full-file hash is optional with
--full-hash.

Read-only.  Never writes to the data tree.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

HASH_LIMIT = 64 * 1024 * 1024
ROOT_PREFIX = "/srv/blm/data/"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--root", default="/srv/blm/data")
    ap.add_argument("--out", required=True)
    ap.add_argument("--full-hash", action="store_true",
                    help="also compute full SHA-256 for files > 64 MiB")
    args = ap.parse_args()
    root = Path(args.root)
    results = []
    for r in csv.DictReader(open(args.manifest, newline="")):
        dest = r["destination_path"]
        if not dest.startswith(ROOT_PREFIX):
            results.append({**r, "recon": f"BAD_DEST_PREFIX: {dest}"})
            continue
        p = root / dest[len(ROOT_PREFIX):]
        want = int(r["size_bytes"])
        rec = {"source_path": r["source_path"], "category": r["category"],
               "destination_path": dest, "size_bytes": want}
        if not p.exists():
            rec["recon"] = "MISSING"
        else:
            got = p.stat().st_size
            rec["dest_size"] = got
            if got != want:
                rec["recon"] = f"SIZE_MISMATCH want={want} got={got}"
            else:
                sha_ok = "NOT_COMPARED"
                if want <= HASH_LIMIT or args.full_hash:
                    computed = sha256_file(p)
                    rec["dest_sha256"] = computed
                    if r["sha256"]:
                        sha_ok = "OK" if computed == r["sha256"] else "SHA_MISMATCH"
                    elif args.full_hash and want > HASH_LIMIT:
                        sha_ok = "COMPUTED"
                rec["recon"] = "OK" if sha_ok in ("OK", "NOT_COMPARED", "COMPUTED") else sha_ok
                rec["sha_check"] = sha_ok
        results.append(rec)
    summary = {}
    for rec in results:
        key = rec["category"]
        s = summary.setdefault(key, {"total": 0, "ok": 0, "bad": 0})
        s["total"] += 1
        if rec["recon"] == "OK":
            s["ok"] += 1
        else:
            s["bad"] += 1
    out = {"root": str(root), "manifest": args.manifest,
           "total_rows": len(results),
           "total_bytes": sum(int(r["size_bytes"]) for r in results),
           "summary": summary, "rows": results}
    Path(args.out).write_text(json.dumps(out, indent=2))
    bad = [r for r in results if r["recon"] != "OK"]
    print(f"rows={len(results)} ok={len(results)-len(bad)} bad={len(bad)}")
    for r in bad[:20]:
        print("BAD", r["destination_path"], r["recon"], file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
