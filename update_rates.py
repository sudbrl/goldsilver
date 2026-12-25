#!/usr/bin/env python3
"""
Fetch today's gold & silver rates from the Fenegosida API and append them
to gold_data_rows.json.

Rules
-----
* API rate headings (Nepali "rateType") are mapped onto the existing JSON
  keys. Headings already in the JSON are never renamed, reordered or removed.
* A record is only added when the API's rate date is "today" in Nepal
  (Asia/Kathmandu). Use --force to bypass this check (e.g. manual backfill).
* One record per date. If the API revises a rate for that date, it is updated.
* Runs with the standard library only - no pip install needed.
"""

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_URL = "https://api.fenegosida.org/api/website/v1/Dashboard/today"

# API "rateType" (with all whitespace removed) -> key used in the JSON file.
RATE_TYPE_TO_KEY = {
    "छापावालसुन(१०ग्राम)": "Gold_10grams",
    "छापावालसुन(१तोला)": "Gold_1Tola",
    "असलीचाँदीदर(१०ग्राम)": "Silver_10grams",
    "असलीचाँदीदर(१तोला)": "Silver_1Tola",
}

try:
    from zoneinfo import ZoneInfo

    NEPAL_TZ = ZoneInfo("Asia/Kathmandu")
except Exception:  # tzdata not available (e.g. Windows) - use fixed offset
    NEPAL_TZ = timezone(timedelta(hours=5, minutes=45))

DEFAULT_FILE = Path(__file__).resolve().with_name("gold_data_rows.json")


def normalise(text: str) -> str:
    """Remove all whitespace so Nepali headings match reliably."""
    return "".join(str(text).split())


def tidy_number(value) -> int | float:
    """213650.00 -> 213650, 2683.50 -> 2683.5"""
    number = float(value)
    return int(number) if number.is_integer() else round(number, 2)


def fetch_rates() -> list[dict]:
    request = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/json",
            "User-Agent": "gold-rates-updater/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if not isinstance(payload, list) or not payload:
        raise RuntimeError("Unexpected API response (expected a non-empty list)")
    return payload


def api_date_to_nepal(timestamp: str) -> datetime:
    moment = datetime.fromisoformat(timestamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(NEPAL_TZ)


def build_record(payload: list[dict], headings: list[str]) -> dict:
    values: dict[str, int | float] = {}
    rate_dates = set()

    for item in payload:
        key = RATE_TYPE_TO_KEY.get(normalise(item.get("rateType", "")))
        if key:
            values[key] = tidy_number(item["todayBaseRatePerGram"])
        if item.get("todayDate"):
            rate_dates.add(api_date_to_nepal(item["todayDate"]).date())

    missing = [key for key in RATE_TYPE_TO_KEY.values() if key not in values]
    if missing:
        raise RuntimeError(f"API response is missing rates for: {', '.join(missing)}")
    if len(rate_dates) != 1:
        raise RuntimeError(f"API returned inconsistent rate dates: {sorted(rate_dates)}")

    record = {"Date": rate_dates.pop().isoformat()}
    # Follow the heading order already used in the JSON file.
    for heading in headings:
        if heading != "Date":
            record[heading] = values[heading]
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE, help="JSON file to update")
    parser.add_argument(
        "--force",
        action="store_true",
        help="append even if the API date is not today in Nepal",
    )
    args = parser.parse_args()

    path: Path = args.file
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list) or not records or not isinstance(records[0], dict):
        raise SystemExit(f"{path} does not look like the expected JSON array")

    headings = list(records[0].keys())

    payload = fetch_rates()
    new_record = build_record(payload, headings)
    rate_date = new_record["Date"]

    old_record = next((r for r in records if r.get("Date") == rate_date), None)
    if old_record == new_record:
        print(f"{rate_date} unchanged in {path.name}.")
        return 0

    today_nepal = datetime.now(NEPAL_TZ).date().isoformat()
    if rate_date != today_nepal and not args.force:
        print(
            f"API date {rate_date} is not today in Nepal ({today_nepal}) - skipping. "
            "Use --force to append anyway."
        )
        return 0

    if old_record:
        records.remove(old_record)
    records.append(new_record)
    records.sort(key=lambda record: record["Date"])

    serialised = json.dumps(records, indent=2, ensure_ascii=False) + "\n"
    if path.read_text(encoding="utf-8") == serialised:
        print("File already up to date.")
        return 0

    path.write_text(serialised, encoding="utf-8")
    print(f"{'Updated' if old_record else 'Added'} {rate_date}: " + ", ".join(f"{k}={new_record[k]}" for k in headings if k != "Date"))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001 - surface a clean message in Actions logs
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
