#!/usr/bin/env python3
"""
Auto-updates chargeworld7-creator/hijri.json using AlAdhan's Hijri calendar API
plus optional manual moon-sighting overrides from chargeworld7-creator/overrides.json.

Zero external dependencies (Python 3 standard library only).
"""

import json
import sys
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HIJRI_JSON_PATH = REPO_ROOT / "chargeworld7-creator" / "hijri.json"
OVERRIDES_PATH = REPO_ROOT / "chargeworld7-creator" / "overrides.json"

MONTHS_BACK = 2
MONTHS_AHEAD = 6
KEEP_HISTORY_DAYS = 365


def add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta
    return total // 12, (total % 12) + 1


def fetch_month_starts(year: int, month: int, day_offset: int) -> list[tuple[str, str]]:
    """Returns list of (hijri_ym 'YYYY-MM', gregorian_iso 'YYYY-MM-DD') for Hijri day 1s."""
    url = f"https://api.aladhan.com/v1/gToHCalendar/{month}/{year}"
    req = urllib.request.Request(url, headers={"User-Agent": "HijriAlarm-AutoUpdater/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status != 200:
            raise RuntimeError(f"AlAdhan API returned HTTP {resp.status} for {year}-{month}")
        payload = json.loads(resp.read().decode("utf-8"))

    results: list[tuple[str, str]] = []
    for entry in payload.get("data", []):
        hijri = entry.get("hijri", {})
        if int(hijri.get("day", "0")) == 1:
            g_str = entry["gregorian"]["date"]  # DD-MM-YYYY
            g_date = datetime.strptime(g_str, "%d-%m-%Y").date() + timedelta(days=day_offset)
            h_year = int(hijri["year"])
            h_month = int(hijri["month"]["number"])
            hijri_ym = f"{h_year:04d}-{h_month:02d}"
            results.append((hijri_ym, g_date.isoformat()))
    return results


def parse_iso(raw: str) -> date | None:
    try:
        parts = [int(p.strip()) for p in raw.strip().replace("/", "-").split("-")]
        if len(parts) != 3:
            return None
        return date(parts[0], parts[1], parts[2])
    except Exception:
        return None


def main() -> int:
    today = date.today()

    # Load regional offset & manual overrides
    regional_offset = 1
    overrides: dict[str, str] = {}
    if OVERRIDES_PATH.exists():
        cfg = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
        regional_offset = int(cfg.get("regional_day_offset", 1))
        overrides = {
            str(k).strip(): str(v).strip()
            for k, v in cfg.get("overrides", {}).items()
            if str(v).strip()
        }

    # Load existing starts so historical sightings stay preserved
    existing_dates: list[date] = []
    if HIJRI_JSON_PATH.exists():
        old = json.loads(HIJRI_JSON_PATH.read_text(encoding="utf-8"))
        for raw in old.get("starts", []):
            parsed = parse_iso(raw)
            if parsed is not None:
                existing_dates.append(parsed)

    # Fetch rolling window from AlAdhan
    computed_by_ym: dict[str, date] = {}
    for delta in range(-MONTHS_BACK, MONTHS_AHEAD + 1):
        y, m = add_months(today.year, today.month, delta)
        for hijri_ym, g_iso in fetch_month_starts(y, m, regional_offset):
            g_date = date.fromisoformat(g_iso)
            greg_ym = g_date.strftime("%Y-%m")
            # Apply manual override if provided by Hijri YYYY-MM or Gregorian YYYY-MM
            override_raw = overrides.get(hijri_ym) or overrides.get(greg_ym)
            if override_raw:
                ov = parse_iso(override_raw)
                if ov is not None:
                    g_date = ov
            computed_by_ym[hijri_ym] = g_date

    if not computed_by_ym:
        print("Error: fetched zero Hijri starts; refusing to overwrite hijri.json", file=sys.stderr)
        return 1

    # Also include any manual override outside the fetched window
    for override_raw in overrides.values():
        ov = parse_iso(override_raw)
        if ov is not None:
            computed_by_ym[f"override-{ov.strftime('%Y-%m')}"] = ov

    # Merge: keep historical dates older than the fetched window, replace window dates with fresh values
    min_window_date = min(computed_by_ym.values())
    cutoff_old = today - timedelta(days=KEEP_HISTORY_DAYS)

    merged: dict[str, date] = {}
    for d in existing_dates:
        if cutoff_old <= d < min_window_date - timedelta(days=10):
            merged[d.strftime("%Y-%m")] = d

    # Deduplicate any two starts within 20 days of each other (keeps newer/override)
    all_candidates = sorted(set(list(merged.values()) + list(computed_by_ym.values())))
    final_dates: list[date] = []
    for d in all_candidates:
        if final_dates and (d - final_dates[-1]).days < 20:
            # Prefer explicit override if either is in overrides
            override_dates = {parse_iso(v) for v in overrides.values()}
            if d in override_dates:
                final_dates[-1] = d
            continue
        final_dates.append(d)

    out_payload = {"starts": [d.isoformat() for d in final_dates]}
    HIJRI_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    HIJRI_JSON_PATH.write_text(json.dumps(out_payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(final_dates)} month starts to {HIJRI_JSON_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
