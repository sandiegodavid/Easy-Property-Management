"""Verify demo relationships and counts against its actual persisted records."""

import argparse
import json
import sqlite3
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from app.bootstrap.api import create_app
from app.modules.workspace.application.service import WorkspaceService
from app.platform.testing_client import LocalApiClient

EXPECTED = {
    "properties": 14,
    "spaces": 15,
    "provider_profiles": 20,
    "leases": 9,
    "lease_term_recurring_charges": 2,
    "rent_expectation_adjustments": 1,
    "tenant_profiles": 12,
    "lease_participants": 12,
    "expenses": 40,
    "communications": 6,
    "owner_concerns": 2,
    "maintenance_issues": 9,
    "maintenance_quotes": 6,
    "maintenance_appointments": 3,
    "condition_reports": 1,
    "security_deposit_accounts": 9,
    "security_deposit_receipts": 9,
    "security_deposit_settlements": 4,
    "prepaid_checks": 6,
    "owner_rent_reports": 3,
    "late_fee_policy_versions": 5,
    "late_fee_assessments": 4,
    "late_fee_waivers": 2,
    "late_fee_receipts": 2,
    "tasks": 7,
}
OFFICE_SUITE_COUNT = 2
VACANT_SPACE_COUNT = 6
BIRCH_LATE_FEE_ASSESSED_MINOR = 10000
BIRCH_LATE_FEE_WAIVED_MINOR = 2000
BIRCH_LATE_FEE_PAID_MINOR = 8000
OFFICE_LATE_FEE_ASSESSED_MINOR = 16000
PROPERTY_LOCATIONS = {
    ("Portland", "OR"): (6, "America/Los_Angeles"),
    ("Austin", "TX"): (3, "America/Chicago"),
    ("Princeton", "NJ"): (2, "America/New_York"),
    ("New York", "NY"): (3, "America/New_York"),
}
ISSUES_BY_LOCATION = {
    ("Portland", "OR"): 1,
    ("Austin", "TX"): 3,
    ("Princeton", "NJ"): 3,
    ("New York", "NY"): 2,
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def database_checks(database, owners):
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        require(
            connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "Integrity failure"
        )
        require(
            not connection.execute("PRAGMA foreign_key_check").fetchall(), "Foreign-key failure"
        )
        counts = {
            table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in EXPECTED
        }
        require(counts == EXPECTED, f"Unexpected counts: {counts}")
        issue_locations = connection.execute(
            "SELECT p.city, p.region, count(*) FROM maintenance_issues i "
            "JOIN properties p ON p.id=i.property_id GROUP BY p.city, p.region"
        ).fetchall()
        require(
            {(city, region): count for city, region, count in issue_locations}
            == ISSUES_BY_LOCATION,
            f"Maintenance issue location counts mismatch: {issue_locations}",
        )
        expense_counts = connection.execute(
            "SELECT o.party_id, count(*) FROM expenses e "
            "JOIN property_ownerships o ON e.property_id=o.property_id "
            "WHERE o.party_id IS NULL OR o.party_id IN (?, ?) "
            "GROUP BY o.party_id",
            (owners["owner_1"], owners["owner_2"]),
        ).fetchall()
        require(
            dict(expense_counts) == {None: 12, owners["owner_1"]: 8, owners["owner_2"]: 20},
            "Expense group mismatch",
        )
        linked = connection.execute(
            "SELECT count(DISTINCT provider_party_id) FROM expenses"
        ).fetchone()[0]
        require(
            linked == EXPECTED["provider_profiles"], "Some providers lack property expense links"
        )
        funded = connection.execute(
            "SELECT a.id FROM security_deposit_accounts a "
            "LEFT JOIN security_deposit_receipts r ON r.account_id=a.id AND r.voided_at IS NULL "
            "GROUP BY a.id HAVING COALESCE(sum(r.amount_minor),0) != a.agreed_amount_minor"
        ).fetchall()
        require(not funded, "A deposit is not fully funded")
        nsf_count = connection.execute(
            "SELECT count(*) FROM rent_receipts WHERE reversal_kind = 'nsf_returned'"
        ).fetchone()[0]
        require(nsf_count == 1, f"Expected 1 NSF returned receipt, found {nsf_count}")
    return counts


def read(client, path, **params):
    response = client.get(path, params=params)
    response.raise_for_status()
    return response.json()


def unclassified_leasing_check(client, row, space):
    require(
        any(reason["code"] == "availability_unknown" for reason in space["attentionReasons"]),
        "Missing unclassified leasing attention reason",
    )
    review = read(client, "/api/operator/properties", needsAttention="true")
    require(
        any(item["id"] == row["id"] and item["needsAttention"] for item in review["items"]),
        "Unclassified leasing must appear in the property status-review filter",
    )


def identity_checks(client, catalog):
    assigned = set()
    for row in catalog["properties"]:
        property_record = read(client, f"/api/properties/{row['id']}")
        current = [item for item in property_record["ownerships"] if item.get("endsOn") is None]
        expected = dict(
            zip(
                row.get("coOwners", [row["owner"]]),
                row.get("ownershipShares", [100]),
                strict=True,
            )
        )
        by_party = {
            None if key == "operator" else catalog["owners"][key]: Decimal(share)
            for key, share in expected.items()
        }
        actual = {item.get("partyId"): item["sharePercent"] for item in current}
        require(
            set(actual) == set(by_party)
            and all(
                value is not None and Decimal(str(value)) == by_party[key]
                for key, value in actual.items()
            ),
            f"Ownership share mismatch: {row['key']}",
        )
        assigned.update(key for key in actual if key is not None)
    require(assigned == set(catalog["owners"].values()), "An owner has no property ownership")
    for party_id in catalog["providers"]:
        provider = read(client, f"/api/providers/{party_id}")
        require(
            bool(provider["profile"]["officialIds"]), "A provider has no license or official ID"
        )


def location_checks(client, catalog):
    locations = Counter()
    for row in catalog["properties"]:
        record = read(client, f"/api/properties/{row['id']}")
        location = (record["city"], record["region"])
        require(location in PROPERTY_LOCATIONS, f"Unexpected property location: {row['key']}")
        require(
            all(record[field] == row[field] for field in ("city", "region", "postalCode"))
            and record["addressLine1"] == row["address"]
            and record["countryCode"] == "US"
            and record["timeZone"] == PROPERTY_LOCATIONS[location][1],
            f"Property address or time zone mismatch: {row['key']}",
        )
        locations[location] += 1
    require(
        locations == Counter({key: value[0] for key, value in PROPERTY_LOCATIONS.items()}),
        f"Property location counts mismatch: {locations}",
    )


def api_checks(client, catalog):
    vacant = 0
    leasing_statuses = Counter()
    proration_methods = Counter()
    for row in catalog["properties"]:
        property_record = read(client, f"/api/properties/{row['id']}")
        expected_owners = {
            ("local_operator", None)
            if owner == "operator"
            else ("client_owner", catalog["owners"][owner])
            for owner in row.get("coOwners", [row["owner"]])
        }
        actual_owners = {
            (owner["ownerKind"], owner.get("partyId"))
            for owner in property_record["ownerships"]
            if owner.get("endsOn") is None
        }
        require(actual_owners == expected_owners, f"Ownership mismatch: {row['key']}")
        space = read(client, f"/api/spaces/{row['spaceId']}/status")
        vacant += space["currentOccupancy"]["occupancyStatus"] == "vacant"
        expected = (
            "unknown"
            if row.get("leasingUnclassified")
            else "available_now"
            if row.get("vacant")
            else "available_on"
            if row.get("openForLeasingLater")
            else "not_available"
        )
        availability = space["availability"]
        require(availability["effectiveStatus"] == expected, f"Leasing status: {row['key']}")
        leasing_statuses[expected] += 1
        if row.get("leasingUnclassified"):
            unclassified_leasing_check(client, row, space)
        if expected == "available_on":
            opening = date.fromisoformat(catalog["asOf"]).replace(day=1) + timedelta(days=365)
            expected_opening = row.get("leasingAvailableOn") or opening.isoformat()
            require(availability["availableOn"] == expected_opening, "Leasing opening date")
        if not row.get("vacant"):
            require(space["currentOccupancy"]["occupancyStatus"] == "occupied", "Occupancy")
        if not row.get("leaseId"):
            continue
        proration_methods[lease_checks(client, row)] += 1
    suites = next(row for row in catalog["properties"] if row["key"] == "op-office-suites")
    require(len(suites["spaceIds"]) == OFFICE_SUITE_COUNT, "Harbor Offices must have two spaces")
    for space_id in suites["spaceIds"][1:]:
        space = read(client, f"/api/spaces/{space_id}/status")
        require(space["currentOccupancy"]["occupancyStatus"] == "vacant", "Suite occupancy")
        require(space["availability"]["effectiveStatus"] == "available_now", "Suite leasing")
        vacant += 1
        leasing_statuses["available_now"] += 1
    require(vacant == VACANT_SPACE_COUNT, f"Expected six vacant spaces, found {vacant}")
    require(
        leasing_statuses
        == {"not_available": 7, "available_on": 2, "available_now": 5, "unknown": 1},
        f"Unexpected leasing mix: {dict(leasing_statuses)}",
    )
    birch_rent_timing_check(client, catalog)
    prepaid = next(row for row in catalog["properties"] if row.get("prepaid"))
    expectations = read(client, "/api/rent-expectations", leaseId=prepaid["leaseId"])["items"]
    require(
        any(
            row["dueOn"] > catalog["asOf"] and row["settlementStatus"] == "paid"
            for row in expectations
        ),
        "Missing prepaid future rent",
    )
    money_filters = money_filter_checks(client)
    return {
        "vacancies": vacant,
        "leasingStatuses": dict(leasing_statuses),
        "leaseProrationMethods": dict(proration_methods),
        "lateUnpaidRent": money_filters["rent:timeliness=late"],
        "prepaidRent": True,
        "lateFees": late_fee_checks(client, catalog),
        "moneyFilters": money_filters,
    }


def lease_checks(client, row):
    lease = read(client, f"/api/leases/{row['leaseId']}")
    require(lease["status"] == "executed", f"Unexecuted demo Lease: {row['key']}")
    term = lease["terms"][0]
    clauses = {"prorationMethod": "actual_days", **row.get("leaseTermClauses", {})}
    for field, value in clauses.items():
        require(
            term.get(field) == value,
            f"Signed lease clause mismatch for {row['key']}: {field}",
        )
    if row.get("leaseEndsOn"):
        require(lease["contractEndsOn"] == row["leaseEndsOn"], "Lease end date mismatch")
        require(term["endsOn"] == row["leaseEndsOn"], "Term end date mismatch")
        require(
            all(item["endsOn"] == row["leaseEndsOn"] for item in lease["participants"]),
            "Participant end date mismatch",
        )
    participants = lease["participants"]
    require(
        {item["tenantPartyId"] for item in participants} == set(row["tenantIds"]),
        f"Tenant membership mismatch: {row['key']}",
    )
    require(len(participants) == len(row["tenants"]), f"Tenant count mismatch: {row['key']}")
    expected_roles = {
        party_id: "business_signatory"
        if row["type"] == "office"
        else "primary_tenant"
        if index == 0
        else "co_tenant"
        for index, party_id in enumerate(row["tenantIds"])
    }
    require(
        all(
            item["participantRole"] == expected_roles[item["tenantPartyId"]]
            for item in participants
        ),
        f"Tenant role mismatch: {row['key']}",
    )
    for party_id, name in zip(row["tenantIds"], row["tenants"], strict=True):
        tenant = read(client, f"/api/tenants/{party_id}")
        require(
            tenant["displayName"] == name
            and len(tenant["profile"]["officialIds"])
            == (2 if row["key"] == "op-home" and party_id == row["tenantIds"][0] else 1),
            f"Tenant name or masked official ID mismatch: {row['key']}",
        )
    require(term["agreedSecurityDepositMinor"] > 0, "Missing agreed deposit")
    return term["prorationMethod"]


def birch_rent_timing_check(client, catalog):
    birch = next(row for row in catalog["properties"] if row.get("late"))
    birch_rent = read(client, "/api/rent-expectations", leaseId=birch["leaseId"])["items"]
    due_on = date.fromisoformat(catalog["asOf"]).replace(day=1)
    current_rent = next((row for row in birch_rent if row["dueOn"] == due_on.isoformat()), None)
    today = date.fromisoformat(
        read(client, f"/api/spaces/{birch['spaceId']}/status")["effectiveLocalDate"]
    )
    timing = "upcoming" if today < due_on else "due" if today == due_on else "late"
    require(
        current_rent is not None
        and current_rent["settlementStatus"] == "unpaid"
        and current_rent["timelinessStatus"] == timing,
        f"Expected Birch's unpaid rent dated {due_on} to be {timing} on {today}",
    )


def money_filter_checks(client):
    """Verify fixture coverage and compare date-sensitive filters to their current ledger."""
    filter_queries = [
        ("rent:status=paid", "/api/rent-expectations", {"status": "paid"}),
        ("rent:status=partial", "/api/rent-expectations", {"status": "partial"}),
        ("rent:status=unpaid", "/api/rent-expectations", {"status": "unpaid"}),
        ("rent:timeliness=upcoming", "/api/rent-expectations", {"timelinessStatus": "upcoming"}),
        ("rent:timeliness=due", "/api/rent-expectations", {"timelinessStatus": "due"}),
        ("rent:timeliness=late", "/api/rent-expectations", {"timelinessStatus": "late"}),
        ("rent:timeliness=missed", "/api/rent-expectations", {"timelinessStatus": "missed"}),
        (
            "rent:timeliness=paid_on_time",
            "/api/rent-expectations",
            {"timelinessStatus": "paid_on_time"},
        ),
        ("rent:timeliness=paid_late", "/api/rent-expectations", {"timelinessStatus": "paid_late"}),
        ("receipts:recorded", "/api/rent-receipts", {}),
        ("late_fees:paid", "/api/late-fee-assessments", {"settlementStatus": "paid"}),
        (
            "late_fees:partially_paid",
            "/api/late-fee-assessments",
            {"settlementStatus": "partially_paid"},
        ),
        ("late_fees:unpaid", "/api/late-fee-assessments", {"settlementStatus": "unpaid"}),
        ("late_fees:waived", "/api/late-fee-assessments", {"settlementStatus": "waived"}),
        ("expenses:paidByKind=local_operator", "/api/expenses", {"paidByKind": "local_operator"}),
        ("expenses:paidByKind=party", "/api/expenses", {"paidByKind": "party"}),
        ("expenses:hasEvidence=true", "/api/expenses", {"hasEvidence": "true"}),
        ("expenses:hasEvidence=false", "/api/expenses", {"hasEvidence": "false"}),
        (
            "deposits:settlementStatus=draft",
            "/api/security-deposits",
            {"settlementStatus": "draft"},
        ),
        (
            "deposits:settlementStatus=approved",
            "/api/security-deposits",
            {"settlementStatus": "approved"},
        ),
        (
            "deposits:settlementStatus=completed",
            "/api/security-deposits",
            {"settlementStatus": "completed"},
        ),
        ("deposits:deadlineState=due", "/api/security-deposits", {"deadlineState": "due"}),
        (
            "deposits:deadlineState=due_today",
            "/api/security-deposits",
            {"deadlineState": "due_today"},
        ),
        ("deposits:deadlineState=overdue", "/api/security-deposits", {"deadlineState": "overdue"}),
        (
            "deposits:deadlineState=complete",
            "/api/security-deposits",
            {"deadlineState": "complete"},
        ),
        (
            "deposits:unresolvedBalance=true",
            "/api/security-deposits",
            {"unresolvedBalance": "true"},
        ),
        (
            "deposits:unresolvedBalance=false",
            "/api/security-deposits",
            {"unresolvedBalance": "false"},
        ),
        ("checks:status=scheduled", "/api/prepaid-checks", {"status": "scheduled"}),
        ("checks:status=deposited", "/api/prepaid-checks", {"status": "deposited"}),
        ("checks:status=returned", "/api/prepaid-checks", {"status": "returned"}),
        ("checks:status=replaced", "/api/prepaid-checks", {"status": "replaced"}),
        ("checks:eligibility=eligible", "/api/prepaid-checks", {"eligibility": "eligible"}),
        (
            "checks:eligibility=not_yet_eligible",
            "/api/prepaid-checks",
            {"eligibility": "not_yet_eligible"},
        ),
        (
            "checks:eligibility=not_applicable",
            "/api/prepaid-checks",
            {"eligibility": "not_applicable"},
        ),
        ("reports:status=pending", "/api/owner-rent-reports", {"status": "pending"}),
        ("reports:status=verified", "/api/owner-rent-reports", {"status": "verified"}),
        ("reports:status=rejected", "/api/owner-rent-reports", {"status": "rejected"}),
    ]
    date_sensitive = {
        "rent:timeliness=due": "timelinessStatus",
        "rent:timeliness=late": "timelinessStatus",
        "deposits:deadlineState=due": "deadlineState",
        "deposits:deadlineState=due_today": "deadlineState",
        "checks:eligibility=not_yet_eligible": "depositEligibility",
    }
    ledgers = {}
    counts = {}
    for name, path, params in filter_queries:
        items = read(client, path, **params)["items"]
        if field := date_sensitive.get(name):
            if path not in ledgers:
                ledgers[path] = read(client, path)["items"]
            value = next(iter(params.values()))
            expected_ids = {item["id"] for item in ledgers[path] if item[field] == value}
            require({item["id"] for item in items} == expected_ids, f"Money filter {name} mismatch")
        else:
            require(items, f"Money filter {name} returned no cards")
        counts[name] = len(items)
    return counts


def late_fee_policy_checks(client, catalog):
    as_of = date.fromisoformat(catalog["asOf"])
    next_month = (as_of.replace(day=28) + timedelta(days=4)).replace(day=1)
    formulas = Counter()
    for row in catalog["properties"]:
        if not (scenario := row.get("lateFeeScenario")):
            continue
        policies = read(client, f"/api/leases/{row['leaseId']}/late-fee-policies")["items"]
        versions = {policy["versionNumber"]: policy for policy in policies}
        expected = [scenario["policy"]]
        if next_policy := scenario.get("nextPolicy"):
            expected.append(next_policy)
        require(
            set(versions) == set(range(1, len(expected) + 1)),
            f"Late-fee policy versions mismatch: {row['key']}",
        )
        for version, settings in enumerate(expected, 1):
            policy = versions[version]
            require(
                all(policy.get(field) == value for field, value in settings.items()),
                f"Late-fee policy settings mismatch: {row['key']} version {version}",
            )
            formulas[policy["formulaKind"]] += 1
        if next_policy:
            require(
                versions[2]["effectiveOn"] == next_month.isoformat()
                and versions[2]["supersedesPolicyVersionId"] == versions[1]["id"],
                f"Late-fee policy handoff mismatch: {row['key']}",
            )
    return dict(formulas)


def late_fee_checks(client, catalog):
    formulas = late_fee_policy_checks(client, catalog)
    birch = next(row for row in catalog["properties"] if row["key"] == "o1-late")
    o2_office = next(row for row in catalog["properties"] if row["key"] == "o2-office")
    assessments = read(client, "/api/late-fee-assessments")["items"]
    require(
        len(assessments) >= EXPECTED["late_fee_assessments"],
        f"Expected at least {EXPECTED['late_fee_assessments']} late-fee assessments, "
        f"found {len(assessments)}",
    )
    birch_fees = [item for item in assessments if item["leaseId"] == birch["leaseId"]]
    o2_fees = [item for item in assessments if item["leaseId"] == o2_office["leaseId"]]
    birch_paid = next((item for item in birch_fees if item["settlementStatus"] == "paid"), None)
    o2_fee = o2_fees[0] if o2_fees else None
    require(
        birch_paid is not None
        and birch_paid["assessedAmountMinor"] == BIRCH_LATE_FEE_ASSESSED_MINOR
        and birch_paid["waivedAmountMinor"] == BIRCH_LATE_FEE_WAIVED_MINOR
        and birch_paid["paidAmountMinor"] == BIRCH_LATE_FEE_PAID_MINOR
        and birch_paid["remainingBalanceMinor"] == 0,
        f"Unexpected Birch Townhome paid late-fee assessment state: {birch_fees}",
    )
    require(
        o2_fee is not None
        and o2_fee["settlementStatus"] == "unpaid"
        and o2_fee["assessedAmountMinor"] == OFFICE_LATE_FEE_ASSESSED_MINOR
        and o2_fee["waivedAmountMinor"] == 0
        and o2_fee["paidAmountMinor"] == 0
        and o2_fee["remainingBalanceMinor"] == OFFICE_LATE_FEE_ASSESSED_MINOR,
        f"Unexpected Owner 2 Office late-fee assessment state: {o2_fee}",
    )
    return {
        "policies": EXPECTED["late_fee_policy_versions"],
        "formulas": formulas,
        "assessments": len(assessments),
        "paid": sum(1 for item in assessments if item["settlementStatus"] == "paid"),
        "unpaid": sum(1 for item in assessments if item["settlementStatus"] == "unpaid"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).parent / "config.local.json")
    args = parser.parse_args()
    service = WorkspaceService.from_local_config(args.config)
    service.open(integrity_check=True)
    runtime = service.paths.root.parent / f"{service.paths.root.name}-demo-runtime"
    catalog = json.loads((runtime / "catalog.json").read_text())
    counts = database_checks(service.paths.database, catalog["owners"])
    with LocalApiClient(create_app(args.config)) as client:
        location_checks(client, catalog)
        identity_checks(client, catalog)
        scenarios = api_checks(client, catalog)
    report = {"counts": counts, "scenarios": scenarios, "asOf": catalog["asOf"]}
    (runtime / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
