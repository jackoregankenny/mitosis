"""Cross-check full, independent official-vs-official transcripts."""

import json, sys
from pathlib import Path
import audit, probes


def verify(paths):
    if len(paths) != 2:
        raise SystemExit("Pass two calibration JSON files")
    expected = [case for group in probes.areas.values() for case in group.split()]
    previous = None
    for path in paths:
        doc = json.loads(Path(path).read_text())
        errors = audit.check(doc)
        if errors:
            raise SystemExit(str(errors))
        if [r["case"] for r in doc["rows"]] != expected:
            raise SystemExit("Incomplete or reordered suite")
        if any(
            r["result"] != "same"
            or json.dumps(r["theirs"], sort_keys=True)
            != json.dumps(r["ours"], sort_keys=True)
            for r in doc["rows"]
        ):
            raise SystemExit("Self-comparison failed")
        if previous:
            changed = [
                x["case"]
                for x, y in zip(previous, doc["rows"])
                if json.dumps(x, sort_keys=True) != json.dumps(y, sort_keys=True)
            ]
            if changed:
                raise SystemExit("Unstable rows: " + str(changed))
        if doc["elapsed_s"] >= 1500 or max(doc["soak_seconds"]) >= 600:
            raise SystemExit("Time limit exceeded")
        print(path, doc["totals"], doc["elapsed_s"], doc["soak_seconds"])
        previous = doc["rows"]
    print("All reference traces stable. All changed answers detected.")


if __name__ == "__main__":
    verify(sys.argv[1:])
