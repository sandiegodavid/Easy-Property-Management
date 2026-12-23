export interface UploadPurposeChoice {
  id: string;
  label: string;
}

const UPLOAD_PURPOSE_CHOICES: Readonly<Record<string, readonly UploadPurposeChoice[]>> = {
  lease: [
    { id: "executed_lease", label: "Signed lease agreement" },
    { id: "addendum", label: "Lease addendum" },
    { id: "renewal_offer", label: "Renewal offer" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  lease_termination_case: [
    { id: "termination_request", label: "Termination request" },
    { id: "relocation_support", label: "Relocation or supporting notice" },
    { id: "termination_proposal", label: "Termination proposal" },
    { id: "signed_termination_agreement", label: "Signed termination agreement" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  maintenance_issue: [
    { id: "issue_photo", label: "Issue photo" },
    { id: "inspection_report", label: "Inspection report" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  maintenance_appointment: [
    { id: "appointment_document", label: "Appointment document" },
    { id: "access_document", label: "Access document" },
  ],
  maintenance_cost_context: [
    { id: "estimate_document", label: "Estimate document" },
    { id: "work_report_document", label: "Work report document" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  maintenance_quote: [
    { id: "quote_document", label: "Quote document" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  maintenance_assignment: [
    { id: "assignment_document", label: "Assignment document" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  maintenance_work_journal_entry: [
    { id: "completion_photo", label: "Completion photo" },
    { id: "work_report", label: "Work report" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  owner_concern: [{ id: "supporting_document", label: "Supporting document" }],
  expense: [
    { id: "receipt", label: "Receipt" },
    { id: "invoice", label: "Invoice" },
    { id: "proof_of_payment", label: "Proof of payment" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  security_deposit_receipt: [
    { id: "proof_of_deposit", label: "Proof of deposit" },
    { id: "payment_confirmation", label: "Payment confirmation" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  security_deposit_deduction: [
    { id: "invoice", label: "Invoice" },
    { id: "receipt", label: "Receipt" },
    { id: "estimate", label: "Estimate" },
    { id: "condition_evidence", label: "Condition evidence" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  security_deposit_refund: [
    { id: "proof_of_refund", label: "Proof of refund" },
    { id: "payment_confirmation", label: "Payment confirmation" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  security_deposit_settlement: [
    { id: "settlement_statement", label: "Settlement statement" },
    { id: "correspondence", label: "Correspondence" },
    { id: "supporting_document", label: "Supporting document" },
  ],
  owner_rent_report: [
    { id: "owner_statement", label: "Owner statement" },
    { id: "payment_confirmation", label: "Payment confirmation" },
    { id: "deposit_confirmation", label: "Deposit confirmation" },
    { id: "correspondence", label: "Correspondence" },
    { id: "supporting_document", label: "Supporting document" },
  ],
};

export function uploadPurposeChoicesFor(entityType: string): UploadPurposeChoice[] | undefined {
  const choices = UPLOAD_PURPOSE_CHOICES[entityType];
  return choices ? choices.map((choice) => ({ ...choice })) : undefined;
}

export function defaultUploadPurpose(entityType: string, requestedPurpose: string | null): string {
  const choices = UPLOAD_PURPOSE_CHOICES[entityType];
  if (!choices?.length) return requestedPurpose ?? "supporting_document";
  if (requestedPurpose && choices.some((choice) => choice.id === requestedPurpose)) {
    return requestedPurpose;
  }
  return choices.find((choice) => choice.id === "supporting_document")?.id ?? choices[0].id;
}
