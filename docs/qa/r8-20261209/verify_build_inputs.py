"""Verify the original candidate input archive against an r8 APK."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("apk", type=Path)
args = parser.parse_args()
here = Path(__file__).resolve().parent
expected = json.loads((here / "evidence/dispatch-r8/verification.json").read_text(encoding="utf-8-sig"))["application"]["sha256"]
actual = hashlib.sha256(args.apk.read_bytes()).hexdigest()
assert actual == expected, "APK differs from the tested candidate"
with ZipFile(args.apk) as apk, ZipFile(here / "verified-build-inputs.zip") as inputs:
    provenance = json.loads(apk.read("assets/build-provenance.json"))
    for path, digest in provenance["inputs"].items():
        assert hashlib.sha256(inputs.read(path)).hexdigest() == digest, path
    records = json.loads((here / "evidence/dispatch-r8/build-inputs.json").read_text(encoding="utf-8-sig"))
    for row in records:
        path = row["path"].replace("\\", "/")
        assert hashlib.sha256(inputs.read(path)).hexdigest() == row["sha256"], path
manifest = json.loads((here / "evidence-manifest.json").read_text(encoding="utf-8-sig"))
with ZipFile(here / "original-evidence.zip") as originals:
    for row in manifest["files"]:
        assert hashlib.sha256(originals.read(row["path"])).hexdigest() == row["sha256"], row["path"]
print(json.dumps({"apk_sha256": actual, "verified_build_inputs": len(records),
                  "verified_apk_provenance_inputs": len(provenance["inputs"]),
                  "verified_original_evidence_files": len(manifest["files"])}))
