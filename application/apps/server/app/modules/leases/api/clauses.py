"""Lease clause shapes shared by typed API and incomplete saved forms."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

Utility = Literal[
    "water",
    "sewer",
    "trash",
    "electricity",
    "gas",
    "internet",
    "cable",
    "lawn_care",
    "snow_removal",
    "hoa_dues",
]
Responsibility = Literal["included_in_rent", "tenant_paid", "shared_or_other"]
ConsentPolicy = Literal["not_allowed", "with_written_consent", "allowed"]


class DraftParticipantDates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participantId: UUID
    startsOn: date
    endsOn: date | None = None


class SignedLeaseClauses(BaseModel):
    model_config = ConfigDict(extra="forbid")

    utilities: dict[Utility, Responsibility] | None = None
    maxOccupants: StrictInt | None = Field(None, ge=1, le=100)
    petPolicy: Literal["not_allowed", "allowed", "allowed_with_approval"] | None = None
    smokingPolicy: Literal["not_allowed", "outdoor_only", "allowed"] | None = None
    sublettingPolicy: ConsentPolicy | None = None
    shortStayPolicy: ConsentPolicy | None = None
    rentersInsuranceRequired: StrictBool | None = None
    rentersInsuranceMinLiabilityMinor: StrictInt | None = Field(None, ge=1, le=9999999999)
    earlyTerminationTerms: str | None = Field(None, max_length=1000)
    policyNotes: str | None = Field(None, max_length=2000)


class SignedTermClauses(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prorationMethod: Literal["actual_days", "thirty_day_month", "none"] | None = None
    noticeClause: str | None = Field(None, max_length=1000)
    endOfTermBehavior: Literal["month_to_month", "fixed_end", "renewal_required"] | None = None
    depositReturnWindowDays: StrictInt | None = Field(None, ge=0, le=365)
    depositInterestRateBasisPoints: StrictInt | None = Field(None, ge=0, le=100000)
    depositRuleReference: str | None = Field(None, max_length=500)
