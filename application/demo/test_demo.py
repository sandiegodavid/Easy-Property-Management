"""Focused regression checks for the synthetic identity and ownership plan."""

import json
from collections import Counter
from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from demo.seed import prepare, DemoSeedError
import pytest
from types import SimpleNamespace
import shutil
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from demo.seed import Seeder, month_before, save_json, tenant_ids
from demo.verify import (
    EXPECTED,
    ISSUES_BY_LOCATION,
    PROPERTY_LOCATIONS,
    identity_checks,
    location_checks,
)

from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver


class DemoIdentityTests(TestCase):
    def setUp(self):
        self.plan = json.loads(Path(__file__).with_name("dataset.json").read_text())
        self.catalog = {
            "owners": {row["key"]: row["key"] for row in self.plan["owners"]},
            "providers": ["provider"],
            "properties": [dict(row, id=row["key"]) for row in self.plan["properties"]],
        }
        self.records = {"/api/providers/provider": {"profile": {"officialIds": ["license"]}}}
        for row in self.catalog["properties"]:
            self.records[f"/api/properties/{row['id']}"] = {
                "ownerships": [
                    {"partyId": None if owner == "operator" else owner, "sharePercent": share}
                    for owner, share in zip(
                        row.get("coOwners", [row["owner"]]),
                        row.get("ownershipShares", [100]),
                        strict=True,
                    )
                ]
            }

    def verify(self):
        with patch("demo.verify.read", side_effect=lambda _client, path: self.records[path]):
            identity_checks(None, self.catalog)

    def test_every_owner_has_a_recorded_share_and_properties_total_100(self):
        self.verify()
        for record in self.records.values():
            if "ownerships" in record:
                self.assertEqual(sum(item["sharePercent"] for item in record["ownerships"]), 100)

    def test_unassigned_owner_is_rejected(self):
        self.catalog["owners"]["unassigned"] = "unassigned"
        with self.assertRaisesRegex(RuntimeError, "no property ownership"):
            self.verify()

    def test_missing_or_changed_share_is_rejected(self):
        original = deepcopy(self.records)
        for share in (None, 99):
            self.records = deepcopy(original)
            record = self.records["/api/properties/shared-ten-owner-home"]
            record["ownerships"][0]["sharePercent"] = share
            with self.assertRaisesRegex(RuntimeError, "Ownership share mismatch"):
                self.verify()

    def test_provider_without_id_is_rejected(self):
        self.records["/api/providers/provider"]["profile"]["officialIds"] = []
        with self.assertRaisesRegex(RuntimeError, "no license or official ID"):
            self.verify()

    def test_all_tenants_have_ids_including_a_multiple_id_example(self):
        for row in self.plan["properties"]:
            for index, _name in enumerate(row["tenants"]):
                identifiers = tenant_ids(row, index)
                self.assertTrue(identifiers)
                for item in identifiers:
                    self.assertEqual(len(item["lastFour"]), 4)
        home = next(row for row in self.plan["properties"] if row["key"] == "op-home")
        self.assertEqual(
            {item["documentType"] for item in tenant_ids(home, 0)},
            {"passport", "drivers_license"},
        )


class DemoLocationTests(TestCase):
    def setUp(self):
        self.plan = json.loads(Path(__file__).with_name("dataset.json").read_text())
        self.catalog = {"properties": [dict(row, id=row["key"]) for row in self.plan["properties"]]}
        resolver = BundledAddressTimeZoneResolver()
        self.records = {
            f"/api/properties/{row['id']}": {
                "addressLine1": row["address"],
                "city": row["city"],
                "region": row["region"],
                "postalCode": row["postalCode"],
                "countryCode": "US",
                "timeZone": resolver.resolve(
                    address_line_1=row["address"],
                    city=row["city"],
                    region=row["region"],
                    postal_code=row["postalCode"],
                    country_code="US",
                ),
            }
            for row in self.catalog["properties"]
        }

    def verify(self):
        with patch("demo.verify.read", side_effect=lambda _client, path: self.records[path]):
            location_checks(None, self.catalog)

    def test_location_distribution_and_resolved_zones(self):
        self.verify()

    def test_maintenance_issue_distribution_includes_existing_issues(self):
        properties = {row["key"]: row for row in self.plan["properties"]}
        locations = Counter(
            (properties[issue["property"]]["city"], properties[issue["property"]]["region"])
            for issue in self.plan["issues"]
        )
        self.assertEqual(locations, ISSUES_BY_LOCATION)
        self.assertEqual(len(self.plan["issues"]), EXPECTED["maintenance_issues"])
        self.assertEqual(len({row["key"] for row in self.plan["issues"]}), len(self.plan["issues"]))

    def test_changed_address_or_zone_is_rejected(self):
        record = self.records["/api/properties/o1-late"]
        for field, wrong in (("postalCode", "97205"), ("timeZone", "America/Los_Angeles")):
            with self.subTest(field=field):
                original = record[field]
                record[field] = wrong
                with self.assertRaisesRegex(RuntimeError, "address or time zone mismatch"):
                    self.verify()
                record[field] = original

    def test_missing_property_is_rejected(self):
        self.catalog["properties"].pop()
        with self.assertRaisesRegex(RuntimeError, "location counts mismatch"):
            self.verify()

    def test_property_local_scheduled_instants_cover_standard_and_daylight_time(self):
        seed = object.__new__(Seeder)
        for day in (date(2026, 1, 15), date(2026, 7, 15)):
            seed.today = day
            for _count, zone in PROPERTY_LOCATIONS.values():
                with self.subTest(day=day, zone=zone):
                    instant = datetime.fromisoformat(seed.instant(0, zone=zone))
                    local = instant.astimezone(ZoneInfo(zone))
                    self.assertEqual(local.date(), day)
                    self.assertEqual(local.hour, 10)

    def test_owner_paid_expense_uses_property_local_date(self):
        seed = Seeder(None, Path("unused-journal.json"), date(2026, 12, 1))
        seed.catalog = {
            "owners": {"owner_1": "owner-party"},
            "providers": ["provider"],
            "properties": [
                {"owner": owner, "id": owner, "spaceId": f"{owner}-space", "name": owner}
                for owner in ("operator", "owner_1", "owner_2")
            ],
        }
        with (
            patch.object(
                seed,
                "get",
                side_effect=[
                    [{"id": "repair", "displayName": "Repair"}],
                    {"effectiveLocalDate": "2026-12-02"},
                ],
            ) as get,
            patch.object(seed, "write", return_value={"id": "expense", "amount": "85.00"}) as write,
            patch.object(seed, "upload_file"),
        ):
            seed.expenses()

        payloads = {call.kwargs["label"]: call.args[1] for call in write.call_args_list}
        owner_payment = payloads["expense-owner_1-0"]
        self.assertEqual(owner_payment["paidOn"], "2026-12-02")
        self.assertEqual(owner_payment["paidByPartyId"], "owner-party")
        self.assertEqual(payloads["expense-operator-0"]["paidOn"], "2026-12-01")
        self.assertEqual(payloads["expense-owner_1-1"]["paidOn"], "2026-12-01")
        get.assert_called_with("/api/spaces/owner_1-space/status")

    def test_office_check_deposit_does_not_match_seeded_bank_transfer_date(self):
        seed = Seeder(None, Path("unused-journal.json"), date(2026, 12, 1))
        seed.catalog["properties"] = [
            {"key": key, "leaseId": key, "spaceId": key, "tenantId": f"{key}-tenant"}
            for key in ("o2-condo-101", "op-home", "op-office", "o2-condo-103", "o2-office")
        ]
        with (
            patch.object(seed, "get", return_value={"rentLedgerRevision": 1}),
            patch.object(seed, "_property_local_today", return_value=date(2026, 12, 2)),
            patch.object(seed, "_next_month_expectation", return_value={"id": "expectation"}),
            patch.object(
                seed, "write", return_value={"id": "check", "rentLedgerRevision": 2}
            ) as write,
        ):
            seed.prepaid_checks()

        payloads = {call.kwargs["label"]: call.args[1] for call in write.call_args_list}
        self.assertEqual(payloads["check-deposited-create"]["checkDatedOn"], "2026-11-30")
        self.assertEqual(payloads["check-deposited-deposit"]["occurredOn"], "2026-11-30")

    def test_demo_lease_uses_property_date_and_repairs_an_interrupted_draft(self):
        record = next(row for row in self.plan["properties"] if row["key"] == "op-office")
        scenario_date = "2026-11-28"
        property_date = "2026-11-29"
        for move_in in (property_date, scenario_date):
            with self.subTest(move_in=move_in):
                seed = Seeder(None, Path("unused-journal.json"), date.fromisoformat(scenario_date))
                draft = {"id": "lease", "terms": [{"id": "term"}]}
                current = {
                    "status": "draft",
                    "occupancyStartsOn": move_in,
                    "contractEndsOn": "2027-11-01",
                    "leaseRevision": 1,
                }
                space = {"revision": 2, "effectiveLocalDate": property_date}
                recovering = move_in == scenario_date
                responses = [{"id": "tenant"}, draft]
                if recovering:
                    responses.append({"leaseRevision": 2})
                with (
                    patch.object(seed, "get", side_effect=[space, current, space]),
                    patch.object(seed, "write", side_effect=[*responses, {}]) as write,
                    patch.object(seed, "money"),
                ):
                    seed.lease(dict(record, spaceId="space"))
                lease_request = write.call_args_list[1].args[1]
                self.assertEqual(lease_request["occupancyStartsOn"], property_date)
                for field, value in record["leaseTermClauses"].items():
                    self.assertEqual(lease_request["initialTerm"][field], value)
                if recovering:
                    correction = write.call_args_list[2]
                    self.assertEqual(correction.kwargs["method"], "patch")
                    self.assertEqual(correction.args[1]["occupancyStartsOn"], property_date)
                self.assertEqual(write.call_count, 4 if recovering else 3)
                self.assertEqual(
                    write.call_args.args[1]["expectedLeaseRevision"], 2 if recovering else 1
                )
                self.assertEqual(write.call_args.args[1]["executedOn"], property_date)

    def test_rejected_pending_lease_clears_the_failed_journal_entry(self):
        client = Mock()
        client.post.return_value = Mock(
            status_code=400,
            text="The occupancy record conflicts with this lease.",
        )
        path = "/api/leases/lease/execute"
        request = {"idempotencyKey": "original-attempt"}
        with TemporaryDirectory() as root:
            journal = Path(root) / "seed-journal.json"
            save_json(
                journal,
                {"op-office-execute": {"path": path, "method": "post", "request": request}},
            )
            seed = Seeder(client, journal, date(2026, 11, 28))
            reads = [
                {"status": "draft", "occupancyStartsOn": "2026-11-28", "leaseRevision": 1},
                {"revision": 2, "effectiveLocalDate": "2026-11-29"},
            ]
            with (
                patch.object(seed, "get", side_effect=reads),
                self.assertRaisesRegex(
                    RuntimeError,
                    "op-office-execute: 400 The occupancy record conflicts",
                ),
            ):
                seed.execute_lease(
                    "lease", {"key": "op-office", "name": "Operator Office"}, "/space/status"
                )
            client.post.assert_called_once_with(path, json=request)
            self.assertEqual(json.loads(journal.read_text()), {})

    def test_late_fee_scenarios_match_expected_counts_and_month_before_rolls_year(self):
        scenarios = [
            row["lateFeeScenario"] for row in self.plan["properties"] if row.get("lateFeeScenario")
        ]
        self.assertEqual(
            sum(1 + bool(item.get("nextPolicy")) for item in scenarios),
            EXPECTED["late_fee_policy_versions"],
        )
        self.assertEqual(len(scenarios), EXPECTED["late_fee_assessments"])
        self.assertEqual(
            sum(
                1
                for item in scenarios
                if item.get("priorMonthWaiverMinor") or item.get("priorMonthFullWaiver")
            ),
            EXPECTED["late_fee_waivers"],
        )
        self.assertEqual(
            sum(
                1
                for item in scenarios
                if item.get("priorMonthCombinedPayment")
                or item.get("priorMonthPartialFeePaymentMinor")
            ),
            EXPECTED["late_fee_receipts"],
        )
        self.assertEqual(month_before(date(2026, 1, 1)), date(2025, 12, 1))
        self.assertEqual(month_before(date(2026, 3, 1)), date(2026, 2, 1))


def test_demo_ownership_precedes_reset_and_resume(tmp_path):

    root = tmp_path / "sample"
    args = SimpleNamespace(workspace=root, reset=True, as_of=None)
    runtime = tmp_path / "sample-demo-runtime"
    runtime.mkdir()
    unrelated = runtime / "other"
    unrelated.write_text("keep")
    with pytest.raises(DemoSeedError):
        prepare(args)
    assert unrelated.read_text() == "keep"
    runtime.rename(tmp_path / "unrelated")
    prepare(args)
    args.reset = False
    prepare(args)
    copy = tmp_path / "copy"
    shutil.copytree(root, copy)
    shutil.copytree(runtime, tmp_path / "copy-demo-runtime")
    args.workspace = copy
    with pytest.raises(DemoSeedError):
        prepare(args)
    args.workspace = root
    args.reset = True
    manifest = root / "workspace.json"
    old = manifest.read_text()
    manifest.write_text("{}")
    with pytest.raises(DemoSeedError):
        prepare(args)
    assert manifest.is_file()
    manifest.write_text(old)
    prepare(args)
    assert manifest.read_text() != old
