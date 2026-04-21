import argparse
import csv
import os
import re

import boto3


dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
clients_table = dynamodb.Table("Clients")

# Matches dates like 10/21/2021 or 1/2/2026
MM_DD_YYYY_PATTERN = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
MM_DD_PARTIAL_PATTERN = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2}|\?{1,2})")


def normalize_name(name):
    """Normalize names to improve lookup matches across source formats."""
    if not isinstance(name, str):
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9 ]+", " ", name).upper()
    return " ".join(cleaned.split())


def split_combined_name(full_name):
    """Split likely combined full name into first and last names."""
    if not isinstance(full_name, str):
        return "Unknown", "Unknown"

    value = " ".join(full_name.strip().split())
    if not value:
        return "Unknown", "Unknown"

    if "," in value:
        parts = value.split(",", 1)
        last_name = parts[0].strip() or "Unknown"
        first_name = parts[1].strip() or "Unknown"
        return first_name, last_name

    parts = value.split(" ")
    if len(parts) == 1:
        return parts[0], "Unknown"

    first_name = parts[0]
    last_name = " ".join(parts[1:])
    return first_name, last_name


def build_name_keys(first_name, last_name, raw_full_name=""):
    """Generate robust lookup keys for both FIRST LAST and LAST FIRST variants."""
    keys = set()

    first = (first_name or "").strip()
    last = (last_name or "").strip()
    raw = (raw_full_name or "").strip()

    if raw:
        normalized_raw = normalize_name(raw)
        if normalized_raw:
            keys.add(normalized_raw)

    if first and last:
        key_first_last = normalize_name(f"{first} {last}")
        key_last_first = normalize_name(f"{last} {first}")
        if key_first_last:
            keys.add(key_first_last)
        if key_last_first:
            keys.add(key_last_first)
    elif first:
        key_first = normalize_name(first)
        if key_first:
            keys.add(key_first)
    elif last:
        key_last = normalize_name(last)
        if key_last:
            keys.add(key_last)

    return keys


def parse_partial_month_day(value):
    """Parse values like MM/DD or MM/?? from malformed lastName field."""
    if not isinstance(value, str):
        return None

    match = MM_DD_PARTIAL_PATTERN.match(value.strip())
    if not match:
        return None

    month = int(match.group(1))
    day_raw = match.group(2)
    if month < 1 or month > 12:
        return None

    if day_raw.startswith("?"):
        return month, None

    day = int(day_raw)
    if day < 1 or day > 31:
        return None

    return month, day


def parse_source_date(value):
    """Parse historical source date values, supporting M/D/YYYY and M/D/YY."""
    if not isinstance(value, str):
        return None

    raw = value.strip()
    match = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})$", raw)
    if not match:
        return None

    month = int(match.group(1))
    day = int(match.group(2))
    year = int(match.group(3))
    if year < 100:
        year += 2000

    if month < 1 or month > 12 or day < 1 or day > 31:
        return None

    return year, month, day


def parse_embedded_partial_name(raw_name):
    """Parse names stored like '8/??, LAST, First' inside the Name column."""
    if not isinstance(raw_name, str):
        return None

    match = re.match(r"^\s*(\d{1,2})\s*/\s*(\?{1,2}|\d{1,2})\s*,\s*(.+?)\s*$", raw_name)
    if not match:
        return None

    month = int(match.group(1))
    day_raw = match.group(2)
    person_name = match.group(3).strip()
    if month < 1 or month > 12 or not person_name:
        return None

    if day_raw.startswith("?"):
        day = None
    else:
        day = int(day_raw)
        if day < 1 or day > 31:
            return None

    return month, day, person_name


def load_history_lookup(csv_path):
    """Build name/date indexes from parsed historical document output."""
    by_name_month_day = {}
    by_name_month = {}
    current_year_context = None

    if not os.path.exists(csv_path):
        return by_name_month_day, by_name_month

    with open(csv_path, "r", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        for row in reader:
            parsed_date = parse_source_date(row.get("Date", ""))
            if parsed_date:
                year, month, day = parsed_date
                current_year_context = year

                raw_name = (row.get("Name") or "").strip()
                parsed_first, parsed_last = split_combined_name(raw_name)
                name_keys = build_name_keys(parsed_first, parsed_last, raw_full_name=raw_name)
                if not name_keys:
                    continue

                for name_key in name_keys:
                    by_name_month_day.setdefault((name_key, month, day), set()).add(year)
                    by_name_month.setdefault((name_key, month), set()).add((year, day))
                continue

            embedded = parse_embedded_partial_name((row.get("Name") or "").strip())
            if not embedded or current_year_context is None:
                continue

            month, day, person_name = embedded
            if day is None:
                # Keep month-only context; for 8/?? repair we later default to day 01.
                day = 1

            parsed_first, parsed_last = split_combined_name(person_name)
            name_keys = build_name_keys(parsed_first, parsed_last, raw_full_name=person_name)
            if not name_keys:
                continue

            for name_key in name_keys:
                by_name_month_day.setdefault((name_key, month, day), set()).add(current_year_context)
                by_name_month.setdefault((name_key, month), set()).add((current_year_context, day))

    return by_name_month_day, by_name_month


def infer_full_date_from_history(name_keys, month, day, by_name_month_day, by_name_month, fallback_day_for_unknown=None):
    """Infer full date for malformed records using parsed document history."""
    all_matching_years = set()

    if day is not None:
        for name_key in name_keys:
            all_matching_years.update(by_name_month_day.get((name_key, month, day), set()))

        years = sorted(all_matching_years)
        if not years:
            return None, "no-match"
        if len(years) == 1:
            chosen_year = years[0]
            return f"{chosen_year:04d}-{month:02d}-{day:02d}", "exact"

        # Multiple matching years for same month/day; pick most recent and report.
        chosen_year = years[-1]
        return f"{chosen_year:04d}-{month:02d}-{day:02d}", "multiple-years-picked-latest"

    all_month_candidates = set()
    for name_key in name_keys:
        all_month_candidates.update(by_name_month.get((name_key, month), set()))

    candidates = sorted(all_month_candidates)
    if not candidates:
        return None, "no-match"
    if len(candidates) == 1:
        chosen_year, chosen_day = candidates[0]
        if fallback_day_for_unknown is not None:
            chosen_day = fallback_day_for_unknown
        return f"{chosen_year:04d}-{month:02d}-{chosen_day:02d}", "month-only-single-match"

    # Multiple entries for this month; pick most recent year and latest day.
    chosen_year, chosen_day = candidates[-1]
    if fallback_day_for_unknown is not None:
        chosen_day = fallback_day_for_unknown
    return f"{chosen_year:04d}-{month:02d}-{chosen_day:02d}", "month-only-multiple-picked-latest"


def build_repair_write_preview(note):
    """Return a concise preview of the values written for an UNKNOWN repair."""
    (
        client_id,
        attribute_name,
        _old_date,
        new_date,
        _old_first,
        new_first,
        _old_last,
        new_last,
        _reason,
    ) = note
    return {
        "Key": {"clientId": client_id},
        "FieldsToWrite": {
            attribute_name: new_date,
            "firstName": new_first,
            "lastName": new_last,
        },
    }


def to_iso_date(value):
    """Convert MM/DD/YYYY to YYYY-MM-DD. Return None when not convertible."""
    if not isinstance(value, str):
        return None

    match = MM_DD_YYYY_PATTERN.match(value.strip())
    if not match:
        return None

    month = int(match.group(1))
    day = int(match.group(2))
    year = int(match.group(3))

    # Basic calendar validation before writing back to DynamoDB.
    if month < 1 or month > 12:
        return None
    if day < 1 or day > 31:
        return None
    if year < 1:
        return None

    return f"{year:04d}-{month:02d}-{day:02d}"


def migrate_last_helped_dates(apply_changes=False, history_csv="parsed_budget.csv"):
    by_name_month_day, by_name_month = load_history_lookup(history_csv)

    scan_kwargs = {
        "ProjectionExpression": "clientId, firstName, lastName, lastHelpedDate, lastHelpDate"
    }

    scanned = 0
    convertible = 0
    updated = 0
    non_matching = []
    repaired_unknown = 0
    unresolved_unknown = []
    repair_notes = []

    while True:
        response = clients_table.scan(**scan_kwargs)
        items = response.get("Items", [])

        for item in items:
            scanned += 1
            client_id = item.get("clientId")
            if not client_id:
                continue

            first_name_raw = item.get("firstName", "")
            last_name_raw = item.get("lastName", "")

            for attribute_name in ("lastHelpedDate", "lastHelpDate"):
                current_value = item.get(attribute_name)
                if current_value is None:
                    continue

                if isinstance(current_value, str) and current_value.strip().upper() == "UNKNOWN":
                    partial = parse_partial_month_day(last_name_raw)
                    if not partial:
                        unresolved_unknown.append((client_id, "no-partial-date", first_name_raw, last_name_raw))
                        continue

                    month, day = partial
                    repaired_first, repaired_last = split_combined_name(first_name_raw)
                    name_keys = build_name_keys(
                        repaired_first,
                        repaired_last,
                        raw_full_name=first_name_raw,
                    )

                    if day is None and month != 8:
                        unresolved_unknown.append((client_id, "no-partial-date", first_name_raw, last_name_raw))
                        continue

                    fallback_day = 1 if day is None and month == 8 else None
                    inferred_date, infer_reason = infer_full_date_from_history(
                        name_keys,
                        month,
                        day,
                        by_name_month_day,
                        by_name_month,
                        fallback_day_for_unknown=fallback_day,
                    )

                    if not inferred_date:
                        unresolved_unknown.append((client_id, infer_reason, first_name_raw, last_name_raw))
                        continue

                    repaired_unknown += 1
                    repair_notes.append(
                        (
                            client_id,
                            attribute_name,
                            current_value,
                            inferred_date,
                            first_name_raw,
                            repaired_first,
                            last_name_raw,
                            repaired_last,
                            infer_reason,
                        )
                    )
                    print(
                        "clientId={} (repair): {} {} -> {}, firstName '{}' -> '{}', "
                        "lastName '{}' -> '{}' [{}]".format(
                            client_id,
                            attribute_name,
                            current_value,
                            inferred_date,
                            first_name_raw,
                            repaired_first,
                            last_name_raw,
                            repaired_last,
                            infer_reason,
                        )
                    )

                    if apply_changes:
                        clients_table.update_item(
                            Key={"clientId": client_id},
                            UpdateExpression=(
                                "SET #dateAttr = :newValue, #firstNameAttr = :newFirstName, "
                                "#lastNameAttr = :newLastName"
                            ),
                            ExpressionAttributeNames={
                                "#dateAttr": attribute_name,
                                "#firstNameAttr": "firstName",
                                "#lastNameAttr": "lastName",
                            },
                            ExpressionAttributeValues={
                                ":newValue": inferred_date,
                                ":newFirstName": repaired_first,
                                ":newLastName": repaired_last,
                            },
                        )
                        updated += 1
                    continue

                new_value = to_iso_date(current_value)
                if not new_value:
                    non_matching.append((client_id, attribute_name, current_value))
                    continue

                convertible += 1
                print(f"clientId={client_id}: {attribute_name} {current_value} -> {new_value}")

                if apply_changes:
                    clients_table.update_item(
                        Key={"clientId": client_id},
                        UpdateExpression="SET #dateAttr = :newValue",
                        ExpressionAttributeNames={"#dateAttr": attribute_name},
                        ExpressionAttributeValues={":newValue": new_value},
                    )
                    updated += 1

        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key

    return (
        scanned,
        convertible,
        repaired_unknown,
        updated,
        non_matching,
        unresolved_unknown,
        repair_notes,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Normalize DynamoDB date format from MM/DD/YYYY to YYYY-MM-DD."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist changes to DynamoDB (default is dry-run).",
    )
    parser.add_argument(
        "--history-csv",
        default="parsed_budget.csv",
        help="CSV generated from source documents for year inference (default: parsed_budget.csv)",
    )
    args = parser.parse_args()

    print("Scanning Clients table for legacy date values...")
    if not os.path.exists(args.history_csv):
        print(
            f"Warning: history CSV '{args.history_csv}' was not found. "
            "UNKNOWN repair path may not infer years."
        )

    (
        scanned_count,
        convertible_count,
        repaired_unknown_count,
        updated_count,
        non_matching_values,
        unresolved_unknown_values,
        repair_note_values,
    ) = migrate_last_helped_dates(
        apply_changes=args.apply,
        history_csv=args.history_csv,
    )

    print(f"\nScanned items: {scanned_count}")
    print(f"Convertible date values found: {convertible_count}")
    print(f"UNKNOWN records repaired via history lookup: {repaired_unknown_count}")
    print(f"Non-matching date values found: {len(non_matching_values)}")

    if repair_note_values:
        print("\nRepair details for UNKNOWN records:")
        for note in repair_note_values:
            (
                client_id,
                attribute_name,
                old_date,
                new_date,
                old_first,
                new_first,
                old_last,
                new_last,
                reason,
            ) = note
            print(
                "clientId={} {} {} -> {}, firstName '{}' -> '{}', "
                "lastName '{}' -> '{}' [{}]".format(
                    client_id,
                    attribute_name,
                    old_date,
                    new_date,
                    old_first,
                    new_first,
                    old_last,
                    new_last,
                    reason,
                )
            )

        print("\nWrite preview for UNKNOWN repairs (DynamoDB input values):")
        for note in repair_note_values:
            preview = build_repair_write_preview(note)
            print(preview)

    if non_matching_values:
        print("\nValues that do NOT match MM/DD/YYYY:")
        for client_id, attribute_name, raw_value in non_matching_values:
            print(f"clientId={client_id}: {attribute_name}={raw_value}")

    if unresolved_unknown_values:
        print("\nUNKNOWN records that could not be repaired:")
        for client_id, reason, raw_first_name, raw_last_name in unresolved_unknown_values:
            print(
                f"clientId={client_id}: reason={reason}, "
                f"firstName={raw_first_name}, lastName={raw_last_name}"
            )

    if args.apply:
        print(f"Updated date values: {updated_count}")
        print("Done.")
    else:
        print("Dry-run only. Re-run with --apply to write updates.")