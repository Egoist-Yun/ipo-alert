"""Build the fixed training CSV of demand-forecast lockup ratios for Model A2."""

import csv
import json
from datetime import date

from audit_ipo_cohort import ROOT
from evaluate_ipo_holdout import locked_inputs
from evaluate_model_a_baseline import DOCS, make_samples, read_csv
from run_model_a_45_forward import AUDIT, PUBLICATIONS

HISTORY = ROOT / "data" / "history.json"
RISK = DOCS / "ipo-step-07-model-a-subscription-risk.json"
OUTPUT = DOCS / "ipo-step-07-model-a2-lockup.csv"
COLUMNS = ("stock_code", "listing_date", "offer_krw", "lockup_pct", "match", "source_no")


def build_rows(history, samples):
    """One row per sample; a lockup value is taken only when listing date and offer price match one history row."""
    keyed = {}
    for row in history:
        if not row.get("is_spac") and row.get("final_price") and row.get("listing_date"):
            keyed.setdefault((row["listing_date"], int(row["final_price"])), []).append(row)
    rows = []
    for sample in samples:
        listing, offer = sample["listing"].isoformat(), int(sample["features"][0])
        found = keyed.get((listing, offer), [])
        match = "unique" if len(found) == 1 else "none" if not found else "ambiguous"
        value = found[0].get("lockup_pct") if match == "unique" else None
        rows.append({"stock_code": sample["code"], "listing_date": listing, "offer_krw": offer,
                     "lockup_pct": "" if value is None else repr(float(value)), "match": match,
                     "source_no": found[0]["no"] if match == "unique" else ""})
    return sorted(rows, key=lambda row: (row["listing_date"], row["stock_code"]))


def target_samples():
    """Training pool and final holdout, plus the extra Model A cases scored in the subscription-risk study."""
    _, _, _, cohorts = locked_inputs()
    samples = {row["code"]: row for row in make_samples(json.loads((ROOT / AUDIT).read_bytes()),
                                                        [r for path in PUBLICATIONS for r in read_csv(ROOT / path)])}
    samples.update({row["code"]: row for row in cohorts["model_a"][1]})
    for row in json.loads(RISK.read_bytes())["cohorts"]["additional_model_a_cases"]["rows"]:
        samples.setdefault(row["stock_code"], {"code": row["stock_code"], "features": (row["offer_krw"],),
                                               "listing": date.fromisoformat(row["listing_date"])})
    return list(samples.values())


def main():
    rows = build_rows(json.loads(HISTORY.read_bytes()), target_samples())
    with OUTPUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} rows, unique {sum(r['match'] == 'unique' for r in rows)}, "
          f"empty lockup {sum(r['lockup_pct'] == '' for r in rows)} -> {OUTPUT.name}")


if __name__ == "__main__":
    main()
