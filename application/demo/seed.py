"""Create a synthetic demo through the real API, with resumable safe writes."""

import argparse
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
import importlib
import json
from pathlib import Path
import shutil
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from app.bootstrap.api import create_app
from app.modules.workspace.application.service import WorkspaceService

HERE = Path(__file__).resolve().parent
TIMEZONE = "America/Los_Angeles"
OWNER_GROUPS = ("operator", "owner_1", "owner_2")
EXPENSE_COUNTS = (12, 8, 20)


class DemoSeedError(RuntimeError):
    """A seed failure with a recovery step for the operator."""


def save_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def month_after(day):
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def month_before(day):
    return (day.replace(day=1) - timedelta(days=1)).replace(day=1)


def tenant_ids(record, index):
    identifiers = [
        {
            "documentType": "business_registration" if record["type"] == "office" else "passport",
            "issuingCountry": "US",
            "lastFour": "DEMO",
        }
    ]
    if record["key"] == "op-home" and index == 0:
        identifiers.append(
            {
                "documentType": "drivers_license",
                "issuingCountry": "US",
                "issuingRegion": "OR",
                "lastFour": "TEST",
            }
        )
    return identifiers


class Seeder:
    """Journal original requests before dispatch; never recreate a populated workspace."""

    def __init__(self, client, journal_path, as_of):
        self.client = client
        self.path = journal_path
        self.journal = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.today = as_of
        self.start = as_of.replace(day=1)
        self.prev_month = month_before(self.start)
        self.next_month = month_after(as_of)
        self.catalog = {"owners": {}, "providers": [], "properties": [], "issues": []}
        self.created_count = 0
        self.reused_count = 0

    def run(self, plan):
        """Populate all workflows in the canonical local and hosted seed order."""
        self.owners(plan)
        self.providers(plan)
        for item in plan["properties"]:
            self.property(item)
        self.expenses()
        self.deposit_settlements()
        self.prepaid_checks()
        self.owner_reports()
        for item in plan["issues"]:
            self.issue(item)
        self.communications(plan)
        self.owner_concerns(plan)
        self.inspection()
        self.rent_follow_up()

    def get(self, path, **params):
        response = self.client.get(path, params=params)
        if response.status_code != HTTPStatus.OK:
            raise RuntimeError(f"GET {path}: {response.status_code} {response.text}")
        return response.json()

    def write(self, path, payload, *, label, method="post"):
        key = str(uuid5(NAMESPACE_URL, f"epm-synthetic-demo-v1/{label}"))
        previous = self.journal.get(label)
        if previous:
            if previous["path"] != path or previous["method"] != method:
                raise RuntimeError(f"Demo plan changed for {label}; choose a new destination.")
            if "result" in previous:
                self.reused_count += 1
                return previous["result"]
            payload = previous["request"]
        else:
            payload = {**payload, "idempotencyKey": key}
            self.journal[label] = {"path": path, "method": method, "request": payload}
            save_json(self.path, self.journal)
        response = getattr(self.client, method)(path, json=payload)
        if not HTTPStatus.OK <= response.status_code < HTTPStatus.MULTIPLE_CHOICES:
            # Known rejections may be corrected on the next run; unknown writes retain identity.
            if response.status_code < HTTPStatus.INTERNAL_SERVER_ERROR:
                del self.journal[label]
                save_json(self.path, self.journal)
            raise RuntimeError(f"{label}: {response.status_code} {response.text}")
        result = response.json()
        self.journal[label]["result"] = result
        save_json(self.path, self.journal)
        self.created_count += 1
        return result

    def upload_file(self, *, target, attachment, label):
        entity_type, entity_id, purpose = target
        filename, content = attachment
        key = str(uuid5(NAMESPACE_URL, f"epm-synthetic-demo-v1/{label}"))
        previous = self.journal.get(label)
        if previous and "result" in previous:
            self.reused_count += 1
            return previous["result"]
        form = {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "purpose": purpose,
            "idempotency_key": key,
        }
        self.journal[label] = {"path": "/api/files", "method": "post", "request": form}
        save_json(self.path, self.journal)
        response = self.client.post(
            "/api/files",
            data=form,
            files={"file": (filename, content, "text/plain")},
        )
        if not HTTPStatus.OK <= response.status_code < HTTPStatus.MULTIPLE_CHOICES:
            if response.status_code < HTTPStatus.INTERNAL_SERVER_ERROR:
                del self.journal[label]
                save_json(self.path, self.journal)
            raise RuntimeError(f"{label}: {response.status_code} {response.text}")
        result = response.json()
        self.journal[label]["result"] = result
        save_json(self.path, self.journal)
        self.created_count += 1
        return result

    def owners(self, plan):
        for owner in plan["owners"]:
            result = self.write(
                "/api/parties",
                {
                    "expectedRevision": 0,
                    "confirmedNewParty": True,
                    "partyKind": owner.get("partyKind", "individual"),
                    "displayName": owner["name"],
                    "contacts": [{"methodKind": "email", "value": owner["email"]}],
                },
                label=owner["key"],
            )
            self.catalog["owners"][owner["key"]] = result["id"]

    def providers(self, plan):
        categories = {row["displayName"]: row["id"] for row in self.get("/api/provider-categories")}
        for index, provider in enumerate(plan["providers"]):
            result = self.write(
                "/api/providers",
                {
                    "expectedRevision": 0,
                    "confirmedNewParty": True,
                    "party": {"partyKind": "organization", "displayName": provider["name"]},
                    "contacts": [{"methodKind": "email", "value": provider["email"]}],
                    "categoryIds": [categories[provider["category"]]],
                    "services": [{"displayName": provider["service"]}],
                    "serviceAreas": [{"displayName": "Portland metro", "countryCode": "US"}],
                    "selectionStatus": "preferred" if index % 4 == 0 else "neutral",
                    "selectionReason": "Synthetic demo shortlist" if index % 4 == 0 else None,
                    "notes": "Fictional provider; do not contact.",
                    "officialIds": [
                        {
                            "documentType": "license",
                            "issuingCountry": "US",
                            "issuingRegion": "OR",
                            "lastFour": "DEMO",
                        }
                    ],
                },
                label=f"provider-{index}",
            )
            self.catalog["providers"].append(result["party"]["id"])

    def property(self, item):
        space_names = item.get("spaceNames") or [
            item.get("unit", "Whole office" if item["type"] == "office" else "Whole home")
        ]
        ownerships = [
            {"ownerKind": "local_operator", "sharePercent": share}
            if owner == "operator"
            else {
                "ownerKind": "client_owner",
                "partyId": self.catalog["owners"][owner],
                "sharePercent": share,
            }
            for owner, share in zip(
                item.get("coOwners", [item["owner"]]),
                item.get("ownershipShares", [100]),
                strict=True,
            )
        ]
        result = self.write(
            "/api/properties",
            {
                "expectedPropertyRevision": 0,
                "displayName": item["name"],
                "addressLine1": item["address"],
                "addressLine2": item.get("unit"),
                "city": item["city"],
                "region": item["region"],
                "postalCode": item["postalCode"],
                "countryCode": "US",
                "propertyType": item["type"],
                "inventoryLayout": "office_suites"
                if item.get("spaceNames")
                else "whole_office"
                if item["type"] == "office"
                else "single_space",
                "ownerships": ownerships,
                "notes": item["notes"],
                "spaces": [
                    {
                        "displayName": name,
                        "occupancy": {
                            "occupancyStatus": "vacant",
                            "effectiveOn": self.today.isoformat(),
                        },
                        "availability": self.leasing_availability(item),
                    }
                    for name in space_names
                ],
            },
            label=item["key"],
        )
        record = {
            **item,
            "id": result["id"],
            "timeZone": result["timeZone"],
            "spaceId": result["spaces"][0]["id"],
            "spaceIds": [space["id"] for space in result["spaces"]],
        }
        if not item.get("vacant"):
            self.lease(record)
        self.update_leasing_status(record)
        self.catalog["properties"].append(record)

    def leasing_availability(self, item):
        if item.get("leasingUnclassified"):
            return {"availabilityStatus": "unknown"}
        if item.get("vacant"):
            return {"availabilityStatus": "available_now"}
        if item.get("openForLeasingLater"):
            return {
                "availabilityStatus": "available_on",
                "availableOn": item.get("leasingAvailableOn")
                or (self.start + timedelta(days=365)).isoformat(),
            }
        return {"availabilityStatus": "not_available"}

    def update_leasing_status(self, record):
        """Bring an older demo's availability up to date without changing its leases."""
        desired = self.leasing_availability(record)
        current = self.get(f"/api/spaces/{record['spaceId']}/status")
        availability = current["availability"]
        if availability["recordedStatus"] == desired["availabilityStatus"] and availability.get(
            "availableOn"
        ) == desired.get("availableOn"):
            return
        self.write(
            f"/api/spaces/{record['spaceId']}/availability",
            {**desired, "expectedRevision": current["revision"]},
            method="put",
            label=(
                f"{record['key']}-leasing-status-{desired['availabilityStatus']}-"
                f"{desired.get('availableOn', 'undated')}"
            ),
        )

    def lease(self, record):
        tenants = [
            self.write(
                "/api/tenants",
                {
                    "expectedRevision": 0,
                    "confirmedNewParty": True,
                    "partyKind": "organization" if record["type"] == "office" else "individual",
                    "displayName": name,
                    "officialIds": tenant_ids(record, index),
                    "contacts": [
                        {
                            "methodKind": "email",
                            "value": f"{record['key']}-tenant-{index + 1}@example.invalid",
                        }
                    ],
                },
                label=f"{record['key']}-tenant-{index + 1}",
            )
            for index, name in enumerate(record["tenants"])
        ]
        lease_start = self.prev_month if record.get("lateFeeScenario") else self.start
        space_path = f"/api/spaces/{record['spaceId']}/status"
        property_today = self.get(space_path)["effectiveLocalDate"]
        if record.get("dueToday"):
            # Align the first regular rent period with its due day, including
            # when the property has already entered the next calendar day.
            lease_start = date.fromisoformat(property_today)
        lease_label = f"{record['key']}-lease"
        clauses = record.get("leaseTermClauses", {})
        recurring_charges = record.get("recurringCharges", [])
        if previous := self.journal.get(lease_label):
            original_term = previous["request"]["initialTerm"]
            # A resumed workspace keeps the clauses from the original request.
            clauses = {key: original_term[key] for key in clauses if key in original_term}
            recurring_charges = original_term.get("recurringCharges", [])
        draft = self.write(
            "/api/leases",
            {
                "expectedLeaseRevision": 0,
                "spaceId": record["spaceId"],
                "leaseKind": "commercial" if record["type"] == "office" else "residential",
                "contractStartsOn": lease_start.isoformat(),
                "contractEndsOn": record.get("leaseEndsOn")
                or (self.start + timedelta(days=365)).isoformat(),
                "occupancyStartsOn": max(self.today.isoformat(), property_today),
                "initialTerm": {
                    "baseRentMinor": record["rentMinor"],
                    "agreedSecurityDepositMinor": record["rentMinor"],
                    "currencyCode": "USD",
                    "paymentFrequency": "monthly",
                    "paymentDueDay": (
                        date.fromisoformat(property_today).day if record.get("dueToday") else 1
                    ),
                    **({"recurringCharges": recurring_charges} if recurring_charges else {}),
                    **clauses,
                },
                "participants": [
                    {
                        "tenantPartyId": tenant["id"],
                        "participantRole": (
                            "business_signatory"
                            if record["type"] == "office"
                            else "primary_tenant"
                            if index == 0
                            else "co_tenant"
                        ),
                    }
                    for index, tenant in enumerate(tenants)
                ],
                "notes": (
                    "Synthetic lease; contract begins last month to demonstrate late-fee history. "
                    f"{record['notes']}"
                    if record.get("lateFeeScenario")
                    else (
                        f"Synthetic lease; contract begins {lease_start.isoformat()}. "
                        f"{record['notes']}"
                    )
                ),
            },
            label=lease_label,
        )
        self.execute_lease(draft["id"], record, space_path)
        record.update(
            leaseId=draft["id"],
            leaseTermClauses=clauses,
            tenantId=tenants[0]["id"],
            tenantIds=[tenant["id"] for tenant in tenants],
            termId=draft["terms"][0]["id"],
        )
        if record.get("dueToday"):
            lease_start = date.fromisoformat(draft["contractStartsOn"])
        self.money(record, lease_start)

    def execute_lease(self, lease_id, record, space_path):
        key, name = record["key"], record["name"]
        lease_path = f"/api/leases/{lease_id}"
        current = self.get(lease_path)
        space = self.get(space_path)
        property_today = space["effectiveLocalDate"]
        execute_label = f"{key}-execute"
        # Replay any journaled execution with its original request and revision.
        if (
            current["status"] == "draft"
            and current["occupancyStartsOn"] < property_today
            and execute_label not in self.journal
        ):
            if current["contractEndsOn"] and property_today >= current["contractEndsOn"]:
                raise DemoSeedError(
                    f"The demo lease for {name} ended on {current['contractEndsOn']}. "
                    "Rerun with a new, empty workspace folder to create a current demo."
                )
            current = self.write(
                lease_path,
                {
                    "expectedLeaseRevision": current["leaseRevision"],
                    "occupancyStartsOn": property_today,
                },
                method="patch",
                label=f"{key}-move-in-{property_today}",
            )
        self.write(
            f"{lease_path}/execute",
            {
                "expectedLeaseRevision": current["leaseRevision"],
                "expectedRevision": space["revision"],
                "confirmed": True,
                "executedOn": max(self.today.isoformat(), property_today),
            },
            label=execute_label,
        )

    def money(self, record, contract_start):
        if record.get("dueToday"):
            schedule_start = contract_start
            through_on = month_after(month_after(month_after(schedule_start))) - timedelta(days=1)
        elif record.get("lateFeeScenario"):
            schedule_start = self.prev_month
            through_on = month_after(self.next_month) - timedelta(days=1)
        else:
            schedule_start = self.start
            through_on = month_after(self.next_month) - timedelta(days=1)
        self.write(
            f"/api/leases/{record['leaseId']}/rent-expectations/synchronize",
            {
                "expectedRevision": 0,
                "leaseTermId": record["termId"],
                "scheduleAnchorOn": schedule_start.isoformat(),
                "throughOn": through_on.isoformat(),
            },
            label=f"{record['key']}-schedule",
        )
        expectations = self.get("/api/rent-expectations", leaseId=record["leaseId"])["items"]
        prior = [row for row in expectations if row["dueOn"] < self.start.isoformat()]
        current = [
            row
            for row in expectations
            if self.start.isoformat() <= row["dueOn"] < self.next_month.isoformat()
        ]
        if record.get("lateFeeScenario"):
            self.late_fees(record, prior)
        if credit := record.get("currentMonthCredit"):
            if current:
                ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
                self.write(
                    f"/api/rent-expectations/{current[0]['id']}/adjustments",
                    {
                        "expectedRevision": ledger["rentLedgerRevision"],
                        "adjustmentKind": "credit",
                        "category": credit["category"],
                        "amountMinor": credit["amountMinor"],
                        "effectiveOn": self.today.isoformat(),
                        "reason": credit["reason"],
                        "notes": "Synthetic rent credit adjustment.",
                    },
                    label=f"{record['key']}-current-credit",
                )
        if record.get("nsfReturnedCheck") and current:
            nsf_receipt = self.rent_receipt(
                record,
                current,
                "nsf-check",
                paymentMethodKind="check",
                paymentMethodLabel="Demo business check",
                maskedReference="Check •••• 7731",
            )
            ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
            self.write(
                f"/api/rent-receipts/{nsf_receipt['id']}/return-nsf",
                {
                    "expectedRevision": ledger["rentLedgerRevision"],
                    "confirmed": True,
                    "returnedOn": self.today.isoformat(),
                    "reason": "Insufficient funds — bank return R01",
                },
                label=f"{record['key']}-nsf-return",
            )
        if (
            not record.get("late")
            and not record.get("dueToday")
            and not record.get("ownerReportedCurrentRent")
        ):
            extra_credit = record.get("unappliedCreditMinor", 0)
            self.rent_receipt(
                record,
                current,
                "rent",
                **({"extraCreditMinor": extra_credit} if extra_credit else {}),
            )
        if record.get("prepaid"):
            future = [row for row in expectations if row["dueOn"] >= self.next_month.isoformat()]
            self.rent_receipt(record, future, "prepaid")
        if record.get("partialNextMonth"):
            future = [row for row in expectations if row["dueOn"] >= self.next_month.isoformat()]
            self.rent_receipt(
                record,
                future[:1],
                "partial-next",
                amount_minor=future[0]["expectedAmountMinor"] // 2,
            )
        account = self.write(
            f"/api/leases/{record['leaseId']}/security-deposit",
            {"expectedRevision": 0, "leaseTermId": record["termId"]},
            label=f"{record['key']}-deposit",
        )
        record["depositAccountId"] = account["id"]
        self.write(
            f"/api/security-deposits/{account['id']}/receipts",
            {
                "expectedRevision": account["depositAccountRevision"],
                "receivedOn": self.today.isoformat(),
                "amount": f"{record['rentMinor'] / 100:.2f}",
                "currencyCode": "USD",
                "receivedByKind": "local_operator",
                "receivedFromPartyId": record["tenantId"],
                "reference": f"DEMO-DEPOSIT-{record['key']}",
            },
            label=f"{record['key']}-deposit-receipt",
        )

    def create_late_fee_policy(self, record, policy, effective_on, *, supersedes=None):
        lease_id = record["leaseId"]
        ledger = self.get(f"/api/leases/{lease_id}/rent-ledger")
        return self.write(
            f"/api/leases/{lease_id}/late-fee-policies",
            {
                "expectedRevision": ledger["rentLedgerRevision"],
                "effectiveOn": effective_on.isoformat(),
                "minimumUnpaidThresholdMinor": 0,
                "roundingMode": "half_up",
                "appliesToProratedPeriods": False,
                "supersedesPolicyVersionId": supersedes,
                "operatorConfirmed": True,
                **policy,
            },
            label=f"{record['key']}-late-fee-policy" + ("-next" if supersedes else ""),
        )

    def late_fees(self, record, prior_expectations):
        scenario = record["lateFeeScenario"]
        policy = self.create_late_fee_policy(record, scenario["policy"], self.prev_month)
        prior_expectation = prior_expectations[0]
        assess_after_days = scenario.get("assessAfterDays", 7)
        assess_on = self.prev_month + timedelta(days=assess_after_days)
        assess_label = f"{record['key']}-late-fee-assess"
        if assess_label in self.journal and "result" in self.journal[assess_label]:
            assessment = self.journal[assess_label]["result"]
        else:
            preview_response = self.client.post(
                f"/api/leases/{record['leaseId']}/late-fees/preview",
                json={
                    "asOfDate": assess_on.isoformat(),
                    "rentExpectationId": prior_expectation["id"],
                },
            )
            if preview_response.status_code != HTTPStatus.OK:
                raise RuntimeError(
                    f"{record['key']}-late-fee-preview: {preview_response.status_code} "
                    f"{preview_response.text}"
                )
            preview = preview_response.json()
            eligible = next(
                item for item in preview["items"] if item["eligibilityStatus"] == "eligible"
            )
            assessment = self.write(
                f"/api/leases/{record['leaseId']}/late-fee-assessments",
                {
                    "expectedRevision": preview["rentLedgerRevision"],
                    "rentExpectationId": prior_expectation["id"],
                    "asOfDate": preview["asOfDate"],
                    "previewFingerprint": eligible["previewFingerprint"],
                    "operatorConfirmed": True,
                    "acknowledgeProcessingPayments": False,
                    "processingAcknowledgmentReason": None,
                    "internalNotes": "Synthetic late-fee assessment for prior rent period.",
                    "replacesAssessmentId": None,
                },
                label=assess_label,
            )
        remaining_fee_minor = assessment["remainingBalanceMinor"]
        if scenario.get("priorMonthFullWaiver"):
            ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
            waived = self.write(
                f"/api/late-fee-assessments/{assessment['id']}/waive",
                {
                    "expectedRevision": ledger["rentLedgerRevision"],
                    "waivedAmountMinor": remaining_fee_minor,
                    "waivedOn": (assess_on + timedelta(days=1)).isoformat(),
                    "reason": scenario["priorMonthWaiverReason"],
                    "internalNotes": "Synthetic courtesy full waiver.",
                    "confirmed": True,
                },
                label=f"{record['key']}-late-fee-full-waive",
            )
            remaining_fee_minor = waived["remainingBalanceMinor"]
        elif scenario.get("priorMonthWaiverMinor"):
            ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
            waived = self.write(
                f"/api/late-fee-assessments/{assessment['id']}/waive",
                {
                    "expectedRevision": ledger["rentLedgerRevision"],
                    "waivedAmountMinor": scenario["priorMonthWaiverMinor"],
                    "waivedOn": (assess_on + timedelta(days=1)).isoformat(),
                    "reason": scenario["priorMonthWaiverReason"],
                    "internalNotes": "Synthetic courtesy partial waiver.",
                    "confirmed": True,
                },
                label=f"{record['key']}-late-fee-waive",
            )
            remaining_fee_minor = waived["remainingBalanceMinor"]
        if scenario.get("priorMonthPartialFeePaymentMinor"):
            ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
            partial_minor = scenario["priorMonthPartialFeePaymentMinor"]
            self.write(
                f"/api/leases/{record['leaseId']}/late-fee-receipts",
                {
                    "expectedRevision": ledger["rentLedgerRevision"],
                    "receivedOn": (assess_on + timedelta(days=2)).isoformat(),
                    "amountMinor": partial_minor,
                    "currencyCode": "USD",
                    "allocations": [
                        {"assessmentId": assessment["id"], "amountMinor": partial_minor}
                    ],
                    "paymentMethodKind": "bank_transfer",
                    "paymentMethodLabel": "Demo bank transfer",
                    "notes": "Synthetic partial late-fee payment.",
                },
                label=f"{record['key']}-late-fee-partial-payment",
            )
        if scenario.get("priorMonthMissed"):
            ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
            self.write(
                f"/api/rent-expectations/{prior_expectation['id']}/timeliness-reviews",
                {
                    "expectedRevision": ledger["rentLedgerRevision"],
                    "decision": "mark_missed",
                    "reason": "Prior-month rent remained unpaid past follow-up window.",
                    "confirmed": True,
                },
                label=f"{record['key']}-prior-missed-review",
            )
        if scenario.get("priorMonthCombinedPayment"):
            ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
            self.write(
                f"/api/leases/{record['leaseId']}/combined-receipts",
                {
                    "expectedRevision": ledger["rentLedgerRevision"],
                    "receivedOn": self.start.isoformat(),
                    "currencyCode": "USD",
                    "paymentMethodKind": "check",
                    "paymentMethodLabel": "Demo check",
                    "maskedReference": scenario["maskedReference"],
                    "notes": "Synthetic combined prior-month rent and late-fee payment.",
                    "rentAllocations": [
                        {
                            "expectationId": prior_expectation["id"],
                            "amountMinor": prior_expectation["expectedAmountMinor"],
                        }
                    ],
                    "lateFeeAllocations": [
                        {
                            "assessmentId": assessment["id"],
                            "amountMinor": remaining_fee_minor,
                        }
                    ],
                },
                label=f"{record['key']}-prior-combined-receipt",
            )
        elif scenario.get("priorMonthLeaveFeeUnpaid"):
            self.rent_receipt(
                record,
                prior_expectations,
                "prior-rent",
                received_on=(self.prev_month + timedelta(days=10)).isoformat(),
            )

        if next_policy := scenario.get("nextPolicy"):
            self.create_late_fee_policy(
                record, next_policy, self.next_month, supersedes=policy["id"]
            )

    def rent_receipt(
        self, record, expectations, suffix, *, received_on=None, amount_minor=None, **overrides
    ):
        opts = dict(overrides)
        extra_credit_minor = int(opts.pop("extraCreditMinor", 0))
        ledger = self.get(f"/api/leases/{record['leaseId']}/rent-ledger")
        allocations = (
            [{"expectationId": expectations[0]["id"], "amountMinor": amount_minor}]
            if amount_minor is not None
            else [
                {"expectationId": row["id"], "amountMinor": row["expectedAmountMinor"]}
                for row in expectations
            ]
        )
        total_minor = sum(item["amountMinor"] for item in allocations) + extra_credit_minor
        return self.write(
            "/api/rent-receipts",
            {
                "expectedRevision": ledger["rentLedgerRevision"],
                "leaseId": record["leaseId"],
                "receivedOn": received_on or self.today.isoformat(),
                "currencyCode": "USD",
                "amountMinor": total_minor,
                "paymentMethodKind": "bank_transfer",
                "paymentMethodLabel": "Demo bank transfer",
                "duplicateConfirmed": suffix == "prepaid",
                "duplicateReason": (
                    "Separate payment of next month's rent on the same day."
                    if suffix == "prepaid"
                    else None
                ),
                **({"allowUnappliedCredit": True} if extra_credit_minor > 0 else {}),
                **opts,
                "allocations": allocations,
                "notes": "Next month's rent paid early."
                if suffix == "prepaid"
                else "Synthetic partial prepayment toward next month's rent."
                if suffix == "partial-next"
                else "Synthetic late prior-month rent payment."
                if suffix == "prior-rent"
                else "Synthetic check returned unpaid (NSF)."
                if suffix == "nsf-check"
                else "Synthetic rent payment with USD 100.00 tenant overpayment credit."
                if extra_credit_minor > 0
                else "Synthetic rent payment.",
            },
            label=f"{record['key']}-{suffix}",
        )

    def expenses(self):
        categories = self.get("/api/expense-categories")
        for group, count in zip(OWNER_GROUPS, EXPENSE_COUNTS, strict=True):
            properties = [row for row in self.catalog["properties"] if row["owner"] == group]
            for index in range(count):
                row = properties[index % len(properties)]
                provider = self.catalog["providers"][index % len(self.catalog["providers"])]
                category = categories[index % len(categories)]
                owner_paid = group == "owner_1" and index == 0
                # The owner recorded at setup is effective from the property's local date.
                paid_on = self._property_local_today(row) if owner_paid else self.today
                expense_payload = {
                    "expectedRevision": 0,
                    "propertyId": row["id"],
                    "spaceId": row["spaceId"],
                    "categoryId": category["id"],
                    "paidByKind": "party" if owner_paid else "local_operator",
                    "paidOn": paid_on.isoformat(),
                    "amount": f"{85 + index * 37}.00",
                    "currencyCode": "USD",
                    "providerPartyId": provider,
                    "description": (
                        f"{category['displayName']} — {row['name']} — demo {index + 1}"
                    ),
                    "reference": f"DEMO-{group}-{index + 1:02}",
                    "notes": (
                        "Fictional paid expense; client owner paid directly."
                        if owner_paid
                        else "Fictional paid expense; operator paid on behalf of portfolio."
                    ),
                }
                if owner_paid:
                    expense_payload["paidByPartyId"] = self.catalog["owners"]["owner_1"]
                created = self.write(
                    "/api/expenses",
                    expense_payload,
                    label=f"expense-{group}-{index}",
                )
                if group == "operator" and index == 0:
                    self.upload_file(
                        target=("expense", created["id"], "receipt"),
                        attachment=(
                            "demo-expense-receipt.txt",
                            (
                                f"Synthetic demo expense receipt for {row['name']} "
                                f"({created['amount']} USD).\n"
                            ).encode("utf-8"),
                        ),
                        label="expense-operator-0-receipt",
                    )

    def issue(self, item):
        row = next(p for p in self.catalog["properties"] if p["key"] == item["property"])
        result = self.write(
            "/api/maintenance-issues",
            {
                "expectedRevision": 0,
                "propertyId": row["id"],
                "spaceId": row["spaceId"],
                "summary": item["summary"],
                "description": item["description"],
                "category": item["category"],
                "priority": item["priority"],
                "reportedAtUtc": self.instant(-1, zone=row["timeZone"]),
                "reporter": {"role": "manager", "subjectKind": "local_operator"},
            },
            label=item["key"],
        )
        self.catalog["issues"].append({**item, "id": result["id"]})
        for index, amount in enumerate(item.get("quotes", [])):
            current = self.get(f"/api/maintenance-issues/{result['id']}")
            self.write(
                f"/api/maintenance-issues/{result['id']}/quotes",
                {
                    "expectedRevision": current["revision"],
                    "providerPartyId": self.catalog["providers"][item["providerIndexes"][index]],
                    "label": f"Option {index + 1}",
                    "scopeSummary": item["description"],
                    "amount": f"{amount}.00",
                    "receivedOn": self.today.isoformat(),
                    "validThrough": (self.today + timedelta(days=14)).isoformat(),
                },
                label=f"{item['key']}-quote-{index}",
            )
        if item.get("appointmentDays") is not None:
            current = self.get(f"/api/maintenance-issues/{result['id']}")
            self.write(
                f"/api/maintenance-issues/{result['id']}/appointments",
                {
                    "expectedRevision": current["revision"],
                    "startsAtUtc": self.instant(item["appointmentDays"], zone=row["timeZone"]),
                    "endsAtUtc": self.instant(
                        item["appointmentDays"], hour=12, zone=row["timeZone"]
                    ),
                    "purpose": item["summary"],
                    "instructions": "Demo access confirmed; no actual visit.",
                },
                label=f"{item['key']}-appointment",
            )

    def instant(self, days, *, hour=10, zone):
        local = datetime.combine(self.today + timedelta(days=days), datetime.min.time())
        return local.replace(hour=hour, tzinfo=ZoneInfo(zone)).astimezone(UTC).isoformat()

    def communications(self, plan):
        for index, item in enumerate(plan["communications"]):
            row = next(p for p in self.catalog["properties"] if p["key"] == item["property"])
            party = row.get("tenantId") or self.catalog["owners"].get(row["owner"])
            if not party:
                party = self.catalog["providers"][0]
            links = [{"entityType": "property", "entityId": row["id"]}]
            if row.get("leaseId"):
                links.append({"entityType": "lease", "entityId": row["leaseId"]})
            self.write(
                "/api/communications",
                {
                    "expectedRevision": 0,
                    "direction": "inbound",
                    "channel": "email",
                    "subject": item["subject"],
                    "body": item["body"],
                    "occurredAtUtc": self.instant(-1, zone=row["timeZone"]),
                    "occurredTimezone": row["timeZone"],
                    "participants": [{"partyId": party, "role": "sender"}],
                    "links": links,
                    "record": True,
                },
                label=f"communication-{index}",
            )

    def inspection(self):
        row = next(p for p in self.catalog["properties"] if p["key"] == "o2-condo-101")
        self.write(
            f"/api/leases/{row['leaseId']}/condition-reports",
            {
                "expectedRevision": 0,
                "reportKind": "pre_move_in",
                "walkthroughOn": self.today.isoformat(),
                "conductedBy": "Demo operator",
                "tenantPresence": "present",
                "generalNotes": "Draft walkthrough ready for operator review.",
                "areas": [
                    {
                        "displayName": "Kitchen",
                        "observations": [
                            {
                                "itemName": "Sink and plumbing",
                                "conditionState": "good",
                                "isCompleted": True,
                            },
                            {
                                "itemName": "Cabinets",
                                "conditionState": "fair",
                                "isCompleted": True,
                                "notes": "Minor cosmetic wear; no repair needed.",
                            },
                        ],
                    }
                ],
            },
            label="owner-2-inspection",
        )

    def rent_follow_up(self):
        row = next(p for p in self.catalog["properties"] if p["key"] == "o1-late")
        self.write(
            "/api/tasks",
            {
                "expectedRevision": 0,
                "title": "Follow up unpaid rent — Birch Townhome",
                "priority": "high",
                "dueAtUtc": self.instant(0, zone=row["timeZone"]),
                "dueTimezone": row["timeZone"],
                "relatedEntityType": "lease",
                "relatedEntityId": row["leaseId"],
                "relatedLabel": row["name"],
                "notes": "Current month's rent remains unpaid. Contact tenant.",
            },
            label="owner-1-rent-follow-up",
        )

    def _property_local_today(self, row):
        return date.fromisoformat(
            self.get(f"/api/spaces/{row['spaceId']}/status")["effectiveLocalDate"]
        )

    def _next_month_expectation(self, row):
        expectations = self.get("/api/rent-expectations", leaseId=row["leaseId"])["items"]
        return next(item for item in expectations if item["dueOn"] >= self.next_month.isoformat())

    def deposit_settlements(self):
        by_key = {p["key"]: p for p in self.catalog["properties"]}

        # 1. Draft settlement, deadline due in future (unresolvedBalance=true)
        maple = by_key["op-home"]
        maple_today = self._property_local_today(maple)
        maple_account = self.get(f"/api/security-deposits/{maple['depositAccountId']}")
        self.write(
            f"/api/security-deposits/{maple['depositAccountId']}/settlements",
            {
                "expectedRevision": maple_account["depositAccountRevision"],
                "settlementDueOn": (maple_today + timedelta(days=14)).isoformat(),
                "legalRuleReference": "OR ORS 90.300 (demo)",
                "reviewNotes": "Synthetic draft deposit settlement with upcoming deadline.",
                "eligibilityOverrideConfirmed": True,
                "eligibilityOverrideReason": "Synthetic demo early settlement review.",
            },
            label="op-home-deposit-settlement",
        )

        # 2. Approved settlement, deadline due today (unresolvedBalance=true)
        office = by_key["op-office"]
        office_today = self._property_local_today(office)
        office_account = self.get(f"/api/security-deposits/{office['depositAccountId']}")
        office_settlement = self.write(
            f"/api/security-deposits/{office['depositAccountId']}/settlements",
            {
                "expectedRevision": office_account["depositAccountRevision"],
                "settlementDueOn": office_today.isoformat(),
                "legalRuleReference": "TX Prop Code 92.103 (demo)",
                "reviewNotes": "Synthetic approved settlement due today.",
                "eligibilityOverrideConfirmed": True,
                "eligibilityOverrideReason": "Synthetic demo early settlement review.",
            },
            label="op-office-deposit-settlement",
        )
        self.write(
            f"/api/security-deposit-settlements/{office_settlement['id']}/approve",
            {
                "expectedRevision": office_settlement["depositAccountRevision"],
                "approvalFingerprint": office_settlement["approvalFingerprint"],
                "confirmed": True,
            },
            label="op-office-deposit-settlement-approve",
        )

        # 3. Draft settlement, deadline overdue (unresolvedBalance=true)
        condo1 = by_key["o2-condo-101"]
        condo1_today = self._property_local_today(condo1)
        condo1_account = self.get(f"/api/security-deposits/{condo1['depositAccountId']}")
        self.write(
            f"/api/security-deposits/{condo1['depositAccountId']}/settlements",
            {
                "expectedRevision": condo1_account["depositAccountRevision"],
                "settlementDueOn": (condo1_today - timedelta(days=3)).isoformat(),
                "legalRuleReference": "NY GOL 7-108 (demo)",
                "reviewNotes": "Synthetic draft settlement past recorded deadline.",
                "eligibilityOverrideConfirmed": True,
                "eligibilityOverrideReason": "Synthetic demo early settlement review.",
                "deadlineOverrideConfirmed": True,
                "deadlineOverrideReason": "Synthetic overdue deadline for Money filter demo.",
            },
            label="o2-condo-101-deposit-settlement",
        )

        # 4. Completed settlement, deadline complete (unresolvedBalance=false)
        condo2 = by_key["o2-condo-102"]
        condo2_today = self._property_local_today(condo2)
        condo2_account = self.get(f"/api/security-deposits/{condo2['depositAccountId']}")
        condo2_settlement = self.write(
            f"/api/security-deposits/{condo2['depositAccountId']}/settlements",
            {
                "expectedRevision": condo2_account["depositAccountRevision"],
                "settlementDueOn": (condo2_today + timedelta(days=14)).isoformat(),
                "legalRuleReference": "NY GOL 7-108 (demo)",
                "reviewNotes": "Synthetic completed deposit settlement with full refund.",
                "eligibilityOverrideConfirmed": True,
                "eligibilityOverrideReason": "Synthetic demo completed settlement.",
            },
            label="o2-condo-102-deposit-settlement",
        )
        approved = self.write(
            f"/api/security-deposit-settlements/{condo2_settlement['id']}/approve",
            {
                "expectedRevision": condo2_settlement["depositAccountRevision"],
                "approvalFingerprint": condo2_settlement["approvalFingerprint"],
                "confirmed": True,
            },
            label="o2-condo-102-deposit-settlement-approve",
        )
        refunded = self.write(
            f"/api/security-deposit-settlements/{condo2_settlement['id']}/refunds",
            {
                "expectedRevision": approved["depositAccountRevision"],
                "recipientPartyId": condo2["tenantId"],
                "paidOn": condo2_today.isoformat(),
                "amount": f"{condo2['rentMinor'] / 100:.2f}",
                "currencyCode": "USD",
                "reference": "DEMO-REFUND-CONDO102",
                "notes": "Synthetic full security deposit refund.",
            },
            label="o2-condo-102-deposit-refund",
        )
        self.write(
            f"/api/security-deposit-settlements/{condo2_settlement['id']}/complete",
            {
                "expectedRevision": refunded["depositAccountRevision"],
                "confirmed": True,
            },
            label="o2-condo-102-deposit-settlement-complete",
        )

    def prepaid_checks(self):
        by_key = {p["key"]: p for p in self.catalog["properties"]}

        # 1. Scheduled + eligible (checkDatedOn == property_today)
        condo1 = by_key["o2-condo-101"]
        condo1_today = self._property_local_today(condo1)
        condo1_exp = self._next_month_expectation(condo1)
        ledger = self.get(f"/api/leases/{condo1['leaseId']}/rent-ledger")
        self.write(
            "/api/prepaid-checks",
            {
                "expectedRevision": ledger["rentLedgerRevision"],
                "expectationId": condo1_exp["id"],
                "payerPartyId": condo1["tenantId"],
                "receivedOn": (condo1_today - timedelta(days=2)).isoformat(),
                "checkDatedOn": condo1_today.isoformat(),
                "maskedReference": "Check •••• 7101",
            },
            label="check-scheduled-eligible",
        )

        # 2. Scheduled + not_yet_eligible (checkDatedOn > property_today)
        maple = by_key["op-home"]
        maple_today = self._property_local_today(maple)
        maple_exp = self._next_month_expectation(maple)
        future_check_date = max(self.next_month, maple_today + timedelta(days=5))
        ledger = self.get(f"/api/leases/{maple['leaseId']}/rent-ledger")
        self.write(
            "/api/prepaid-checks",
            {
                "expectedRevision": ledger["rentLedgerRevision"],
                "expectationId": maple_exp["id"],
                "payerPartyId": maple["tenantId"],
                "receivedOn": maple_today.isoformat(),
                "checkDatedOn": future_check_date.isoformat(),
                "maskedReference": "Check •••• 7102",
            },
            label="check-scheduled-not-yet-eligible",
        )

        # 3. Deposited (not_applicable)
        office = by_key["op-office"]
        office_today = self._property_local_today(office)
        # A one-day offset from the office date can land on the seed's bank transfer date.
        office_deposit_date = min(office_today, self.today) - timedelta(days=1)
        office_exp = self._next_month_expectation(office)
        ledger = self.get(f"/api/leases/{office['leaseId']}/rent-ledger")
        dep_check = self.write(
            "/api/prepaid-checks",
            {
                "expectedRevision": ledger["rentLedgerRevision"],
                "expectationId": office_exp["id"],
                "payerPartyId": office["tenantId"],
                "receivedOn": (office_today - timedelta(days=3)).isoformat(),
                "checkDatedOn": office_deposit_date.isoformat(),
                "maskedReference": "Check •••• 7103",
            },
            label="check-deposited-create",
        )
        self.write(
            f"/api/prepaid-checks/{dep_check['id']}/deposit",
            {
                "expectedRevision": dep_check["rentLedgerRevision"],
                "confirmed": True,
                "occurredOn": office_deposit_date.isoformat(),
            },
            label="check-deposited-deposit",
        )

        # 4. Returned (not_applicable)
        condo3 = by_key["o2-condo-103"]
        condo3_today = self._property_local_today(condo3)
        condo3_exp = self._next_month_expectation(condo3)
        ledger = self.get(f"/api/leases/{condo3['leaseId']}/rent-ledger")
        ret_check = self.write(
            "/api/prepaid-checks",
            {
                "expectedRevision": ledger["rentLedgerRevision"],
                "expectationId": condo3_exp["id"],
                "payerPartyId": condo3["tenantId"],
                "receivedOn": (condo3_today - timedelta(days=2)).isoformat(),
                "checkDatedOn": condo3_today.isoformat(),
                "maskedReference": "Check •••• 7104",
            },
            label="check-returned-create",
        )
        ret_deposited = self.write(
            f"/api/prepaid-checks/{ret_check['id']}/deposit",
            {
                "expectedRevision": ret_check["rentLedgerRevision"],
                "confirmed": True,
                "occurredOn": condo3_today.isoformat(),
            },
            label="check-returned-deposit",
        )
        self.write(
            f"/api/prepaid-checks/{ret_check['id']}/return",
            {
                "expectedRevision": ret_deposited["rentLedgerRevision"],
                "confirmed": True,
                "reason": "Synthetic NSF bank return notice.",
                "returnedOn": condo3_today.isoformat(),
            },
            label="check-returned-return",
        )

        # 5. Replaced (not_applicable) — deposit, return, then replace with a fresh scheduled check
        o2_office = by_key["o2-office"]
        o2_today = self._property_local_today(o2_office)
        o2_exp = self._next_month_expectation(o2_office)
        o2_check_date = max(self.next_month, o2_today + timedelta(days=5))
        # Use a different date from the seeded current-month bank transfer.
        o2_deposit_date = min(o2_today, self.today) - timedelta(days=1)
        ledger = self.get(f"/api/leases/{o2_office['leaseId']}/rent-ledger")
        rep_check = self.write(
            "/api/prepaid-checks",
            {
                "expectedRevision": ledger["rentLedgerRevision"],
                "expectationId": o2_exp["id"],
                "payerPartyId": o2_office["tenantId"],
                "receivedOn": (o2_today - timedelta(days=3)).isoformat(),
                "checkDatedOn": o2_deposit_date.isoformat(),
                "maskedReference": "Check •••• 7105",
            },
            label="check-replaced-create",
        )
        rep_deposited = self.write(
            f"/api/prepaid-checks/{rep_check['id']}/deposit",
            {
                "expectedRevision": rep_check["rentLedgerRevision"],
                "confirmed": True,
                "occurredOn": o2_deposit_date.isoformat(),
            },
            label="check-replaced-deposit",
        )
        rep_returned = self.write(
            f"/api/prepaid-checks/{rep_check['id']}/return",
            {
                "expectedRevision": rep_deposited["rentLedgerRevision"],
                "confirmed": True,
                "reason": "Synthetic returned check awaiting tenant replacement.",
                "returnedOn": o2_today.isoformat(),
            },
            label="check-replaced-return",
        )
        self.write(
            f"/api/prepaid-checks/{rep_check['id']}/replace",
            {
                "expectedRevision": rep_returned["rentLedgerRevision"],
                "expectationId": o2_exp["id"],
                "payerPartyId": o2_office["tenantId"],
                "receivedOn": o2_today.isoformat(),
                "checkDatedOn": (o2_check_date + timedelta(days=1)).isoformat(),
                "maskedReference": "Check •••• 7106",
                "confirmed": True,
                "reason": "Tenant issued a replacement check with updated date.",
            },
            label="check-replaced-replace",
        )

    def owner_reports(self):
        by_key = {p["key"]: p for p in self.catalog["properties"]}
        owner2_id = self.catalog["owners"]["owner_2"]

        # 1. Verified owner report (creates linked active receipt for o2-condo-101 current month)
        condo1 = by_key["o2-condo-101"]
        condo1_today = self._property_local_today(condo1)
        condo1_exps = self.get("/api/rent-expectations", leaseId=condo1["leaseId"])["items"]
        condo1_current = next(
            row
            for row in condo1_exps
            if self.start.isoformat() <= row["dueOn"] < self.next_month.isoformat()
        )
        verified_report = self.write(
            "/api/owner-rent-reports",
            {
                "expectedRevision": 0,
                "leaseId": condo1["leaseId"],
                "ownerPartyId": owner2_id,
                "receivedOn": condo1_today.isoformat(),
                "amountMinor": condo1_current["expectedAmountMinor"],
                "paymentMethodKind": "bank_transfer",
                "paymentMethodLabel": "Owner direct transfer",
                "maskedReference": "Wire •••• 8801",
                "sourceNote": "Synthetic owner-reported direct rent payment.",
            },
            label="owner-report-verified-create",
        )
        self.upload_file(
            target=("owner_rent_report", verified_report["id"], "payment_confirmation"),
            attachment=(
                "demo-owner-payment-confirmation.txt",
                b"Synthetic owner deposit confirmation for Riverbend Condo 101.\n",
            ),
            label="owner-report-verified-evidence",
        )
        refreshed_report = self.get(f"/api/owner-rent-reports/{verified_report['id']}")
        ledger = self.get(f"/api/leases/{condo1['leaseId']}/rent-ledger")
        self.write(
            f"/api/owner-rent-reports/{verified_report['id']}/verify",
            {
                "expectedRevision": refreshed_report["reportRevision"],
                "expectedRentLedgerRevision": ledger["rentLedgerRevision"],
                "confirmed": True,
                "reviewNote": "Confirmed against owner deposit confirmation.",
                "receiptIdempotencyKey": str(
                    uuid5(NAMESPACE_URL, "epm-synthetic-demo-v1/owner-report-verified-receipt")
                ),
                "allocations": [
                    {
                        "expectationId": condo1_current["id"],
                        "amountMinor": condo1_current["expectedAmountMinor"],
                    }
                ],
            },
            label="owner-report-verified-verify",
        )

        # 2. Pending owner report
        spruce = by_key["o2-home"]
        spruce_today = self._property_local_today(spruce)
        self.write(
            "/api/owner-rent-reports",
            {
                "expectedRevision": 0,
                "leaseId": spruce["leaseId"],
                "ownerPartyId": owner2_id,
                "receivedOn": spruce_today.isoformat(),
                "amountMinor": spruce["rentMinor"],
                "paymentMethodKind": "check",
                "paymentMethodLabel": "Owner-collected check",
                "maskedReference": "Check •••• 8802",
                "sourceNote": "Synthetic pending owner report awaiting deposit proof.",
            },
            label="owner-report-pending-create",
        )

        # 3. Rejected owner report
        condo3 = by_key["o2-condo-103"]
        condo3_today = self._property_local_today(condo3)
        rejected_report = self.write(
            "/api/owner-rent-reports",
            {
                "expectedRevision": 0,
                "leaseId": condo3["leaseId"],
                "ownerPartyId": owner2_id,
                "receivedOn": condo3_today.isoformat(),
                "amountMinor": condo3["rentMinor"],
                "paymentMethodKind": "cash",
                "sourceNote": "Synthetic duplicate owner report submitted in error.",
            },
            label="owner-report-rejected-create",
        )
        self.write(
            f"/api/owner-rent-reports/{rejected_report['id']}/reject",
            {
                "expectedRevision": rejected_report["reportRevision"],
                "confirmed": True,
                "reason": "No matching payment received; reported in error.",
            },
            label="owner-report-rejected-reject",
        )

    def owner_concerns(self, plan):
        by_key = {p["key"]: p for p in self.catalog["properties"]}
        for item in plan.get("ownerConcerns", []):
            row = by_key[item["property"]]
            payload = {
                "expectedRevision": 0,
                "ownerPartyId": self.catalog["owners"][item["owner"]],
                "propertyId": row["id"],
                "spaceId": row["spaceId"],
                "concernType": item["concernType"],
                "priority": item["priority"],
                "summary": item["summary"],
                "description": item["description"],
                "raisedAtUtc": datetime.now(UTC).isoformat(),
            }
            if item.get("linkLease") and row.get("leaseId"):
                payload["leaseId"] = row["leaseId"]
            self.write("/api/owner-concerns", payload, label=item["key"])


def _verify_demo(args, root, runtime, metadata, config):
    journal = runtime / "seed-journal.json"
    manifest = root / "workspace.json"
    if runtime.is_symlink() or runtime.exists():
        if runtime.is_symlink() or not all(
            p.is_file() and not p.is_symlink() for p in (journal, metadata, config, manifest)
        ):
            raise DemoSeedError("Cannot verify demo ownership. Choose a new empty folder.")
        owner = json.loads(metadata.read_text())
        if (
            owner.get("datasetVersion") != 1
            or owner.get("workspacePath") != str(root)
            or owner.get("runtimePath") != str(runtime)
            or not owner.get("workspaceId")
            or owner["workspaceId"] != json.loads(manifest.read_text()).get("workspaceId")
            or json.loads(config.read_text()).get("localWorkspacePath") != str(root)
        ):
            raise DemoSeedError(
                "Demo paths or workspace identity changed. Choose a new empty folder."
            )
        if getattr(args, "reset", False):
            WorkspaceService.from_local_config(config).open(integrity_check=True)


def prepare(args):
    if args.workspace.expanduser().is_symlink():
        raise DemoSeedError("Choose a real demo directory.")
    root = args.workspace.expanduser().resolve()
    runtime = root.parent / f"{root.name}-demo-runtime"
    journal = runtime / "seed-journal.json"
    if root.exists() and any(root.iterdir()) and not journal.exists():
        raise RuntimeError(
            "Destination is populated without a demo journal; choose an empty folder."
        )
    metadata = runtime / "seed-metadata.json"
    config = runtime / "config.json"
    manifest = root / "workspace.json"
    _verify_demo(args, root, runtime, metadata, config)
    if getattr(args, "reset", False) and runtime.exists():
        if root.exists():
            shutil.rmtree(root)
        if runtime.exists():
            shutil.rmtree(runtime)
    runtime.mkdir(parents=True, exist_ok=True)
    config = runtime / "config.json"
    if not config.exists():
        save_json(config, {"localWorkspacePath": str(root)})
    service = WorkspaceService.from_local_config(config)
    assigned_id = getattr(args, "workspace_id", None)
    service.initialize(assigned_id=assigned_id)
    if metadata.exists():
        as_of = date.fromisoformat(json.loads(metadata.read_text())["asOf"])
    else:
        as_of = args.as_of or datetime.now(ZoneInfo(TIMEZONE)).date()
        save_json(
            metadata,
            {
                "asOf": as_of.isoformat(),
                "datasetVersion": 1,
                "workspacePath": str(root),
                "runtimePath": str(runtime),
                "workspaceId": json.loads(manifest.read_text())["workspaceId"],
            },
        )
        save_json(journal, {})
    return service, config, journal, runtime, as_of


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace", type=Path, required=True, help="Empty external workspace path"
    )
    parser.add_argument(
        "--as-of", type=date.fromisoformat, help="Demo date; default: today in Pacific time"
    )
    parser.add_argument("--local-config", type=Path, default=HERE / "config.local.json")
    parser.add_argument(
        "--workspace-id",
        type=UUID,
        default=None,
        help="Assign a specific workspace UUID instead of generating a random one",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Wipe an existing demo workspace and runtime directory before reseeding",
    )
    args = parser.parse_args()
    service, config, journal, runtime, as_of = prepare(args)
    plan = json.loads((HERE / "dataset.json").read_text())
    local_client_cls = importlib.import_module("app.platform.testing_client").LocalApiClient
    with local_client_cls(create_app(config)) as client:
        seed = Seeder(client, journal, as_of)
        seed.run(plan)
        save_json(runtime / "catalog.json", {"asOf": as_of.isoformat(), **seed.catalog})
    service.open(integrity_check=True)
    save_json(args.local_config, {"localWorkspacePath": str(service.paths.root)})
    if seed.reused_count:
        status = (
            f"Demo resumed ({seed.created_count} new, {seed.reused_count} reused "
            "— pass --reset to overwrite)"
        )
    else:
        status = f"Demo ready ({seed.created_count} created)"
    print(f"{status}: {service.paths.root}\nConfig: {config}\nCatalog: {runtime / 'catalog.json'}")


if __name__ == "__main__":
    try:
        main()
    except DemoSeedError as error:
        raise SystemExit(f"Demo setup paused. {error}") from None
