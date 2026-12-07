// Delivered browser command allowlist. Every request schema comes from OpenAPI;
// the form key names the independently registered OPS recovery contract.
export const workflowDefinitions = [
  ["intake.source.admit", "Retain source", "post", "/api/intake/sources", null],
  ["intake.source.import", "Import source evidence", "post", "/api/intake/sources/import", null],
  ...["correct", "supersede", "dismiss", "reopen"].map((action) => [
    `intake.source.${action}`,
    `${action[0].toUpperCase()}${action.slice(1)} source`,
    "post",
    `/api/intake/sources/{source_id}/${action}`,
    "intake_source",
  ]),
  ["task.create", "Create task", "post", "/api/tasks", null],
  ["task.edit", "Edit task", "patch", "/api/tasks/{task_id}", "task", "financialChanges"],
  ["task.delete", "Delete task", "delete", "/api/tasks/{task_id}", "task"],
  ...["start", "complete", "cancel", "reopen"].map((action) => [
    `task.${action}`,
    `${action[0].toUpperCase()}${action.slice(1)} task`,
    "post",
    `/api/tasks/{task_id}/${action}`,
    "task",
  ]),
  ["task.reminder.add", "Add task reminder", "post", "/api/tasks/{task_id}/reminders", "task"],
  ...["acknowledge", "dismiss"].map((action) => [
    `task.reminder.${action}`,
    `${action[0].toUpperCase()}${action.slice(1)} reminder`,
    "post",
    `/api/tasks/{task_id}/reminders/{reminder_id}/${action}`,
    "task",
    null,
    "reminderId",
  ]),
  ["task.waiting.set", "Set waiting context", "post", "/api/tasks/{task_id}/waiting", "task"],
  [
    "task.waiting.clear",
    "Clear waiting context",
    "post",
    "/api/tasks/{task_id}/waiting/clear",
    "task",
  ],
  [
    "task.waiting.reschedule",
    "Reschedule follow-up",
    "post",
    "/api/tasks/{task_id}/waiting/follow-up",
    "task",
  ],
  ["communication.create", "Create conversation", "post", "/api/communications", null],
  [
    "communication.patch",
    "Edit conversation draft",
    "patch",
    "/api/communications/{communication_id}",
    "communication",
  ],
  [
    "communication.draft.record",
    "Record conversation",
    "post",
    "/api/communications/{communication_id}/record",
    "communication",
  ],
  [
    "communication.correct",
    "Correct recorded conversation",
    "post",
    "/api/communications/{communication_id}/correct",
    "communication",
  ],
  ["maintenance.issue.create", "Report maintenance issue", "post", "/api/maintenance-issues", null],
  [
    "maintenance.issue.patch",
    "Edit maintenance issue",
    "patch",
    "/api/maintenance-issues/{issue_id}",
    "maintenance_issue",
    "financialChanges",
  ],
  [
    "maintenance.reporter.correct",
    "Correct issue reporter",
    "post",
    "/api/maintenance-issues/{issue_id}/reporter/correct",
    "maintenance_issue",
  ],
  ...["start", "resolve", "cancel", "reopen"].map((action) => [
    `maintenance.issue.${action}`,
    `${action[0].toUpperCase()}${action.slice(1)} maintenance issue`,
    "post",
    `/api/maintenance-issues/{issue_id}/${action}`,
    "maintenance_issue",
  ]),
  [
    "maintenance.issue.return_to_open",
    "Return issue to open",
    "post",
    "/api/maintenance-issues/{issue_id}/return-to-open",
    "maintenance_issue",
  ],
  ...[
    ["appointment.create", "Schedule appointment", "appointments"],
    ["cost.create", "Record cost context", "cost-contexts"],
    ["expense.link", "Link paid expense", "expense-links"],
    ["quote.create", "Record provider quote", "quotes"],
    ["assignment.create", "Assign provider", "assignments"],
    ["follow_up.create", "Create issue follow-up", "follow-ups"],
    ["journal.record", "Record work journal entry", "work-journal"],
  ].map(([key, title, segment]) => [
    `maintenance.${key}`,
    title,
    "post",
    `/api/maintenance-issues/{issue_id}/${segment}`,
    "maintenance_issue",
  ]),
  [
    "maintenance.appointment.update",
    "Reschedule appointment",
    "patch",
    "/api/maintenance-appointments/{appointment_id}",
    "maintenance_issue",
    null,
    "targetId",
  ],
  [
    "maintenance.appointment.finish",
    "Finish appointment",
    "post",
    "/api/maintenance-appointments/{appointment_id}/complete",
    "maintenance_issue",
    null,
    "targetId",
  ],
  ...[
    ["cost.void", "Void cost context", "cost-contexts", "context_id", "void"],
    ["expense.archive", "Archive expense association", "expense-links", "link_id", "archive"],
    ["quote.withdraw", "Withdraw quote", "quotes", "quote_id", "withdraw"],
    ["quote.decline", "Decline quote", "quotes", "quote_id", "decline"],
    ["assignment.end", "End provider assignment", "assignments", "assignment_id", "end"],
  ].map(([key, title, segment, parameter, action]) => [
    `maintenance.${key}`,
    title,
    "post",
    `/api/maintenance-${segment}/{${parameter}}/${action}`,
    "maintenance_issue",
    null,
    "targetId",
  ]),
  ["owner_concern.create", "Record owner concern", "post", "/api/owner-concerns", null],
  [
    "owner_concern.patch",
    "Edit owner concern",
    "patch",
    "/api/owner-concerns/{concern_id}",
    "owner_concern",
  ],
  ...[
    ["in_progress", "start"],
    ["open", "reopen"],
    ["resolved", "resolve"],
    ["dismissed", "dismiss"],
  ].map(([key, action]) => [
    `owner_concern.${key}`,
    `${action[0].toUpperCase()}${action.slice(1)} owner concern`,
    "post",
    `/api/owner-concerns/{concern_id}/${action}`,
    "owner_concern",
  ]),
  [
    "owner_concern.follow_up",
    "Create concern follow-up",
    "post",
    "/api/owner-concerns/{concern_id}/follow-ups",
    "owner_concern",
  ],
  ["file.upload", "Attach supporting evidence", "post", "/api/files", null],
  [
    "finance.rent_expectation.synchronize",
    "Synchronize rent schedule",
    "post",
    "/api/leases/{lease_id}/rent-expectations/synchronize",
    "lease",
  ],
  [
    "finance.rent_adjustment.create",
    "Record rent adjustment",
    "post",
    "/api/rent-expectations/{expectation_id}/adjustments",
    "lease",
    null,
    "expectationId",
  ],
  [
    "finance.rent_adjustment.void",
    "Void rent adjustment",
    "post",
    "/api/rent-adjustments/{adjustment_id}/void",
    "lease",
    null,
    "adjustmentId",
  ],
  [
    "finance.rent_receipt.return_nsf",
    "Record bank return",
    "post",
    "/api/rent-receipts/{receipt_id}/return-nsf",
    "lease",
    null,
    "receiptId",
  ],
  [
    "finance.rent_credit.apply",
    "Apply tenant credit",
    "post",
    "/api/leases/{lease_id}/rent-credits/apply",
    "lease",
  ],
  [
    "finance.rent_expectation.void",
    "Void rent expectation",
    "post",
    "/api/rent-expectations/{expectation_id}/void",
    "lease",
    null,
    "expectationId",
  ],
  [
    "finance.rent_expectation.timeliness_review",
    "Review rent timeliness",
    "post",
    "/api/rent-expectations/{expectation_id}/timeliness-reviews",
    "lease",
    null,
    "expectationId",
  ],
  ["finance.rent_receipt.create", "Record rent receipt", "post", "/api/rent-receipts", "lease"],
  [
    "finance.rent_receipt.void",
    "Void rent receipt",
    "post",
    "/api/rent-receipts/{receipt_id}/void",
    "lease",
    null,
    "receiptId",
  ],
  [
    "finance.prepaid_check.create",
    "Schedule prepaid check",
    "post",
    "/api/prepaid-checks",
    "lease",
  ],
  ...["deposit", "return", "void", "replace"].map((action) => [
    `finance.prepaid_check.${action}`,
    `${action[0].toUpperCase()}${action.slice(1)} prepaid check`,
    "post",
    `/api/prepaid-checks/{check_id}/${action}`,
    "lease",
    null,
    "prepaidCheckId",
  ]),
  ["finance.expense.create", "Record paid expense", "post", "/api/expenses", null],
  [
    "finance.expense.patch",
    "Edit expense context",
    "patch",
    "/api/expenses/{expense_id}",
    "expense",
    "financialChanges",
  ],
  ["finance.expense.void", "Void expense", "post", "/api/expenses/{expense_id}/void", "expense"],
  [
    "finance.expense_refund.create",
    "Record expense refund",
    "post",
    "/api/expenses/{expense_id}/refunds",
    "expense",
  ],
  [
    "finance.expense_refund.void",
    "Void expense refund",
    "post",
    "/api/expense-refunds/{refund_id}/void",
    "expense",
    null,
    "targetId",
  ],
  [
    "finance.expense_category.create",
    "Create expense category",
    "post",
    "/api/expense-categories",
    null,
  ],
  [
    "finance.expense_category.patch",
    "Edit expense category",
    "patch",
    "/api/expense-categories/{category_id}",
    "expense_category",
    "financialChanges",
  ],
  ...["archive", "restore"].map((action) => [
    `finance.expense_category.${action}`,
    `${action[0].toUpperCase()}${action.slice(1)} expense category`,
    "post",
    `/api/expense-categories/{category_id}/${action}`,
    "expense_category",
  ]),
  [
    "finance.deposit_account.create",
    "Create deposit account",
    "post",
    "/api/leases/{lease_id}/security-deposit",
    null,
  ],
  [
    "finance.deposit_receipt.create",
    "Record deposit payment",
    "post",
    "/api/security-deposits/{account_id}/receipts",
    "security_deposit_account",
  ],
  [
    "finance.deposit_receipt.create_for_lease",
    "Record deposit payment",
    "post",
    "/api/leases/{lease_id}/security-deposit/receipts",
    null,
  ],
  [
    "finance.deposit_receipt.void",
    "Void deposit receipt",
    "post",
    "/api/security-deposit-receipts/{receipt_id}/void",
    "security_deposit_account",
    null,
    "targetId",
  ],
  [
    "finance.deposit_settlement.create",
    "Prepare deposit settlement",
    "post",
    "/api/security-deposits/{account_id}/settlements",
    "security_deposit_account",
  ],
  [
    "finance.deposit_settlement.create_for_lease",
    "Prepare deposit settlement",
    "post",
    "/api/leases/{lease_id}/security-deposit/settlements",
    null,
  ],
  [
    "finance.deposit_settlement.patch",
    "Edit deposit settlement",
    "patch",
    "/api/security-deposit-settlements/{settlement_id}",
    "security_deposit_account",
    "financialChanges",
    "targetId",
  ],
  ...["approve", "complete", "void"].map((action) => [
    `finance.deposit_settlement.${action}`,
    `${action[0].toUpperCase()}${action.slice(1)} deposit settlement`,
    "post",
    `/api/security-deposit-settlements/{settlement_id}/${action}`,
    "security_deposit_account",
    null,
    "targetId",
  ]),
  ...["deduction", "credit"].flatMap((kind) => [
    [
      `finance.deposit_${kind}.create`,
      `Add settlement ${kind}`,
      "post",
      `/api/security-deposit-settlements/{settlement_id}/${kind}s`,
      "security_deposit_account",
      null,
      "targetId",
    ],
    [
      `finance.deposit_${kind}.update`,
      `Edit settlement ${kind}`,
      "patch",
      `/api/security-deposit-${kind}s/{${kind}_id}`,
      "security_deposit_account",
      null,
      "targetId",
    ],
    [
      `finance.deposit_${kind}.delete`,
      `Delete settlement ${kind}`,
      "delete",
      `/api/security-deposit-${kind}s/{${kind}_id}`,
      "security_deposit_account",
      null,
      "targetId",
    ],
  ]),
  [
    "finance.deposit_deduction_source.add",
    "Add deduction source",
    "post",
    "/api/security-deposit-deductions/{deduction_id}/sources",
    "security_deposit_account",
    null,
    "targetId",
  ],
  [
    "finance.deposit_deduction_source.delete",
    "Delete deduction source",
    "delete",
    "/api/security-deposit-deduction-sources/{source_id}",
    "security_deposit_account",
    null,
    "targetId",
  ],
  [
    "finance.deposit_refund.create",
    "Record deposit refund",
    "post",
    "/api/security-deposit-settlements/{settlement_id}/refunds",
    "security_deposit_account",
    null,
    "targetId",
  ],
  [
    "finance.deposit_refund.void",
    "Void deposit refund",
    "post",
    "/api/security-deposit-refunds/{refund_id}/void",
    "security_deposit_account",
    null,
    "targetId",
  ],
  ["owner_rent_report.create", "Record owner rent report", "post", "/api/owner-rent-reports", null],
  [
    "owner_rent_report.patch",
    "Edit owner rent report",
    "patch",
    "/api/owner-rent-reports/{report_id}",
    "owner_rent_report",
    "financialChanges",
  ],
  [
    "owner_rent_report.verify",
    "Verify owner rent report",
    "post",
    "/api/owner-rent-reports/{report_id}/verify",
    "owner_rent_report",
  ],
  [
    "owner_rent_report.reject",
    "Reject owner rent report",
    "post",
    "/api/owner-rent-reports/{report_id}/reject",
    "owner_rent_report",
  ],
  [
    "file.link.archive",
    "Archive evidence link",
    "post",
    "/api/file-links/{link_id}/archive",
    "file_link",
  ],
  ["lease.create", "Create lease draft", "post", "/api/leases", null],
  ["lease.patch", "Edit lease draft", "patch", "/api/leases/{lease_id}", "lease"],
  [
    "lease.operating_note.record",
    "Record operating note",
    "post",
    "/api/leases/{lease_id}/operating-notes",
    "lease",
  ],
  [
    "lease.term.replace",
    "Replace draft rent terms",
    "put",
    "/api/leases/{lease_id}/initial-term",
    "lease",
  ],
  [
    "lease.participant.add",
    "Add lease participant",
    "post",
    "/api/leases/{lease_id}/participants",
    "lease",
  ],
  [
    "lease.participant.update",
    "Edit lease participant",
    "patch",
    "/api/leases/{lease_id}/participants/{participant_id}",
    "lease",
    null,
    "participantId",
  ],
  [
    "lease.participant.remove",
    "Remove lease participant",
    "delete",
    "/api/leases/{lease_id}/participants/{participant_id}",
    "lease",
    null,
    "participantId",
  ],
  ...["execute", "end", "terminate", "void"].map((action) => [
    `lease.${action}`,
    action === "execute"
      ? "Record signed lease"
      : `${action[0].toUpperCase()}${action.slice(1)} lease`,
    "post",
    `/api/leases/{lease_id}/${action}`,
    "lease",
  ]),
  [
    "lease.early_move_out",
    "Record early move-out",
    "post",
    "/api/leases/{lease_id}/early-move-out",
    "lease",
  ],
  [
    "lease.correct_move_out",
    "Correct move-out date",
    "post",
    "/api/leases/{lease_id}/correct-move-out",
    "lease",
  ],
  [
    "lease.correct_start_date",
    "Correct start date",
    "post",
    "/api/leases/{lease_id}/correct-start-date",
    "lease",
  ],
  [
    "lease.renewal.add",
    "Add renewal option",
    "post",
    "/api/leases/{lease_id}/renewal-options",
    "lease",
  ],
  [
    "lease.renewal.update",
    "Edit renewal option",
    "patch",
    "/api/leases/{lease_id}/renewal-options/{option_id}",
    "lease",
    null,
    "optionId",
  ],
  [
    "lease.renewal.decide",
    "Decide renewal option",
    "patch",
    "/api/leases/{lease_id}/renewal-options/{option_id}",
    "lease",
    null,
    "optionId",
  ],
  [
    "lease.termination.create",
    "Request termination",
    "post",
    "/api/leases/{lease_id}/termination-cases",
    "lease",
  ],
  [
    "lease.termination.proposal.add",
    "Add termination proposal",
    "post",
    "/api/termination-cases/{case_id}/proposals",
    "lease",
    null,
    "caseId",
  ],
  [
    "lease.termination.proposal.accept",
    "Accept termination proposal",
    "post",
    "/api/termination-cases/{case_id}/accept",
    "lease",
    null,
    "caseId",
  ],
  [
    "lease.termination.transition",
    "Review termination request",
    "patch",
    "/api/termination-cases/{case_id}",
    "lease",
    null,
    "caseId",
  ],
  [
    "lease.termination.complete",
    "Complete termination",
    "post",
    "/api/termination-cases/{case_id}/complete",
    "lease",
    null,
    "caseId",
  ],
  [
    "inspection.report.create",
    "Create inspection draft",
    "post",
    "/api/leases/{lease_id}/condition-reports",
    "inspection_lease",
  ],
  [
    "inspection.report.patch",
    "Edit inspection draft",
    "patch",
    "/api/condition-reports/{report_id}",
    "condition_report",
  ],
  [
    "inspection.report.areas.replace",
    "Edit inspection checklist",
    "put",
    "/api/condition-reports/{report_id}/areas",
    "condition_report",
  ],
  [
    "inspection.report.acknowledge",
    "Record inspection acknowledgments",
    "put",
    "/api/condition-reports/{report_id}/acknowledgments",
    "condition_report",
  ],
  [
    "inspection.report.finalize",
    "Finalize inspection",
    "post",
    "/api/condition-reports/{report_id}/finalize",
    "condition_report",
  ],
  [
    "inspection.report.correct",
    "Correct finalized inspection",
    "post",
    "/api/condition-reports/{report_id}/corrections",
    "condition_report",
  ],
  [
    "inspection.evidence.attach",
    "Attach inspection evidence",
    "post",
    "/api/condition-observations/{observation_id}/evidence",
    "condition_observation",
  ],
  [
    "inspection.comparison.review",
    "Review condition comparison",
    "put",
    "/api/leases/{lease_id}/condition-comparison",
    "inspection_lease",
  ],
  [
    "inspection.template.create",
    "Create inspection template",
    "post",
    "/api/condition-checklist-templates",
    null,
  ],
  [
    "inspection.template.patch",
    "Edit inspection template",
    "patch",
    "/api/condition-checklist-templates/{template_id}",
    "condition_template",
  ],
  ["portfolio.property.create", "Create property", "post", "/api/properties", null],
  [
    "portfolio.property.patch",
    "Edit property",
    "patch",
    "/api/properties/{property_id}",
    "property",
    "changes",
  ],
  [
    "portfolio.property.archive",
    "Archive property",
    "post",
    "/api/properties/{property_id}/archive",
    "property",
  ],
  [
    "portfolio.property.restore",
    "Restore property",
    "post",
    "/api/properties/{property_id}/restore",
    "property",
  ],
  [
    "portfolio.ownerships.replace",
    "Change ownership",
    "put",
    "/api/properties/{property_id}/ownerships",
    "property",
  ],
  [
    "portfolio.space.create",
    "Add office suite",
    "post",
    "/api/properties/{property_id}/spaces",
    "property",
  ],
  [
    "portfolio.space.patch",
    "Edit space",
    "patch",
    "/api/spaces/{space_id}",
    "property",
    "changes",
    "spaceId",
  ],
  [
    "portfolio.space.archive",
    "Archive space",
    "post",
    "/api/spaces/{space_id}/archive",
    "property",
    null,
    "spaceId",
  ],
  [
    "portfolio.space.restore",
    "Restore space",
    "post",
    "/api/spaces/{space_id}/restore",
    "property",
    null,
    "spaceId",
  ],
  [
    "portfolio.occupancy.change",
    "Change occupancy",
    "put",
    "/api/spaces/{space_id}/occupancy",
    "space",
  ],
  [
    "portfolio.availability.change",
    "Change availability",
    "put",
    "/api/spaces/{space_id}/availability",
    "space",
  ],
  [
    "portfolio.space.classify",
    "Classify space",
    "put",
    "/api/spaces/{space_id}/classification",
    "space",
  ],
  [
    "portfolio.occupancy.cancel",
    "Cancel scheduled occupancy",
    "post",
    "/api/spaces/{space_id}/occupancy/scheduled/{period_id}/cancel",
    "space",
    null,
    "periodId",
  ],
  [
    "portfolio.occupancy.replace",
    "Replace scheduled occupancy",
    "put",
    "/api/spaces/{space_id}/occupancy/scheduled/{period_id}/replace",
    "space",
    null,
    "periodId",
  ],
  [
    "portfolio.occupancy.reschedule",
    "Reschedule occupancy",
    "put",
    "/api/spaces/{space_id}/occupancy/scheduled/{period_id}/reschedule",
    "space",
    null,
    "periodId",
  ],
  [
    "portfolio.occupancy.correct",
    "Correct occupancy",
    "post",
    "/api/spaces/{space_id}/occupancy/{period_id}/correct",
    "space",
    "occupancy",
    "periodId",
  ],
  ["party.create", "Create identity", "post", "/api/parties", null],
  ["party.patch", "Edit identity", "patch", "/api/parties/{party_id}", "party"],
  ["party.archive", "Archive identity", "post", "/api/parties/{party_id}/archive", "party"],
  ["party.restore", "Restore identity", "post", "/api/parties/{party_id}/restore", "party"],
  ["party.contact.add", "Add contact", "post", "/api/parties/{party_id}/contact-methods", "party"],
  [
    "party.contact.update",
    "Edit contact",
    "patch",
    "/api/parties/{party_id}/contact-methods/{method_id}",
    "party",
    null,
    "methodId",
  ],
  [
    "party.contact.archive",
    "Archive contact",
    "post",
    "/api/parties/{party_id}/contact-methods/{method_id}/archive",
    "party",
    null,
    "methodId",
  ],
  [
    "party.contact.restore",
    "Restore contact",
    "post",
    "/api/parties/{party_id}/contact-methods/{method_id}/restore",
    "party",
    null,
    "methodId",
  ],
  ["tenant.create", "Create tenant", "post", "/api/tenants", null],
  [
    "tenant.designate",
    "Use identity as tenant",
    "post",
    "/api/tenants/from-party/{party_id}",
    "tenant",
  ],
  ["tenant.profile.patch", "Edit tenant preferences", "patch", "/api/tenants/{party_id}", "tenant"],
  ["tenant.archive", "Archive tenant", "post", "/api/tenants/{party_id}/archive", "tenant"],
  ["tenant.restore", "Restore tenant", "post", "/api/tenants/{party_id}/restore", "tenant"],
  ["provider.create", "Create provider", "post", "/api/providers", null],
  [
    "provider.designate",
    "Use identity as provider",
    "post",
    "/api/providers/from-party/{party_id}",
    "provider",
  ],
  [
    "provider.profile.patch",
    "Edit provider profile",
    "patch",
    "/api/providers/{party_id}",
    "provider",
  ],
  ["provider.archive", "Archive provider", "post", "/api/providers/{party_id}/archive", "provider"],
  ["provider.restore", "Restore provider", "post", "/api/providers/{party_id}/restore", "provider"],
  [
    "provider.category.create",
    "Create provider category",
    "post",
    "/api/provider-categories",
    null,
  ],
  [
    "provider.category.patch",
    "Edit provider category",
    "patch",
    "/api/provider-categories/{category_id}",
    "provider_category",
  ],
  [
    "provider.category.archive",
    "Archive provider category",
    "post",
    "/api/provider-categories/{category_id}/archive",
    "provider_category",
  ],
  [
    "provider.category.restore",
    "Restore provider category",
    "post",
    "/api/provider-categories/{category_id}/restore",
    "provider_category",
  ],
  [
    "provider.category_assignment.assign",
    "Assign category",
    "post",
    "/api/providers/{party_id}/category-assignments",
    "provider",
  ],
  [
    "provider.category_assignment.archive",
    "Archive category assignment",
    "post",
    "/api/providers/{party_id}/category-assignments/{assignment_id}/archive",
    "provider",
    null,
    "assignmentId",
  ],
  [
    "provider.category_assignment.restore",
    "Restore category assignment",
    "post",
    "/api/providers/{party_id}/category-assignments/{assignment_id}/restore",
    "provider",
    null,
    "assignmentId",
  ],
  ...[
    ["service", "service", "services", "item_id"],
    ["area", "service area", "service-areas", "item_id"],
    ["work_history", "work history", "work-history", "item_id"],
    ["reference", "reference", "references", "item_id"],
    ["reputation_link", "reputation link", "reputation-links", "link_id"],
  ].flatMap(([key, label, segment, parameter]) => [
    [
      `provider.${key}.add`,
      `Add ${label}`,
      "post",
      `/api/providers/{party_id}/${segment}`,
      "provider",
    ],
    [
      `provider.${key}.update`,
      `Edit ${label}`,
      "patch",
      `/api/providers/{party_id}/${segment}/{${parameter}}`,
      "provider",
      null,
      "itemId",
    ],
    [
      `provider.${key}.archive`,
      `Archive ${label}`,
      "post",
      `/api/providers/{party_id}/${segment}/{${parameter}}/archive`,
      "provider",
      null,
      "itemId",
    ],
    [
      `provider.${key}.restore`,
      `Restore ${label}`,
      "post",
      `/api/providers/{party_id}/${segment}/{${parameter}}/restore`,
      "provider",
      null,
      "itemId",
    ],
  ]),
];

export function workflowContracts(openapi) {
  const inline = (schema) => {
    if (schema.$ref) return inline(openapi.components.schemas[schema.$ref.split("/").at(-1)]);
    return Object.fromEntries(
      Object.entries(schema).map(([key, value]) => [
        key,
        key === "properties"
          ? Object.fromEntries(Object.entries(value).map(([name, child]) => [name, inline(child)]))
          : key === "items" || (key === "additionalProperties" && typeof value === "object")
            ? inline(value)
            : key === "anyOf" || key === "oneOf"
              ? value.map(inline)
              : value,
      ]),
    );
  };
  return (
    JSON.stringify(
      workflowDefinitions
        .map(([formKey, title, method, path, sourceKind, nesting, childKey]) => {
          if (!openapi.components.schemas.RecoveryInput.properties.formKey.enum.includes(formKey))
            throw new Error(`Unregistered OPS form: ${formKey}`);
          const sources = openapi.components.schemas.RecoveryInput.properties.sourceKind.anyOf;
          if (sourceKind && !sources.some((entry) => entry.enum?.includes(sourceKind)))
            throw new Error(`Unsupported recovery source for ${formKey}: ${sourceKind}`);
          const operation = openapi.paths[path][method];
          return {
            formKey,
            title,
            method,
            path,
            sourceKind,
            nesting: nesting ?? null,
            childKey: childKey ?? null,
            operationId: operation.operationId,
            schema:
              formKey === "inspection.evidence.attach" || formKey === "file.upload"
                ? {
                    type: "object",
                    additionalProperties: false,
                    required: [
                      "purpose",
                      "expectedRevision",
                      "idempotencyKey",
                      "originalName",
                      "mediaType",
                      "sizeBytes",
                      "contentSha256",
                      ...(formKey === "file.upload" ? ["entityType", "entityId"] : []),
                    ],
                    properties: {
                      purpose: inline(operation.requestBody.content["multipart/form-data"].schema)
                        .properties.purpose,
                      ...(formKey === "file.upload"
                        ? {
                            entityType: {
                              type: "string",
                              enum: [
                                "lease",
                                "lease_termination_case",
                                "expense",
                                "owner_rent_report",
                                "owner_concern",
                                "security_deposit_deduction",
                                "maintenance_issue",
                                "maintenance_appointment",
                                "maintenance_cost_context",
                                "maintenance_quote",
                                "maintenance_assignment",
                                "maintenance_work_journal_entry",
                              ],
                            },
                            entityId: { type: "string", format: "uuid" },
                          }
                        : {}),
                      expectedRevision: { type: "integer", minimum: 0 },
                      idempotencyKey: { type: "string", format: "uuid" },
                      originalName: { type: "string", minLength: 1, maxLength: 255 },
                      mediaType: { type: "string", minLength: 1, maxLength: 255 },
                      sizeBytes: { type: "integer", minimum: 1, maximum: 50 * 1024 * 1024 },
                      contentSha256: { type: "string", pattern: "^[0-9a-f]{64}$" },
                    },
                  }
                : inline(
                    (formKey === "intake.source.import"
                      ? openapi.paths["/api/intake/sources"].post
                      : operation
                    ).requestBody.content["application/json"].schema,
                  ),
          };
        })
        .map((definition) => {
          // Browser event times are assigned by the source service, not by the operator.
          // The API still permits explicit historical times for application integrations.
          const serverTimeField = {
            "maintenance.issue.create": "reportedAtUtc",
            "owner_concern.create": "raisedAtUtc",
            "communication.create": "occurredAtUtc",
            "communication.patch": "occurredAtUtc",
            "communication.correct": "occurredAtUtc",
            "owner_rent_report.create": "reportedAtUtc",
            "owner_rent_report.patch": "reportedAtUtc",
          }[definition.formKey];
          if (serverTimeField) {
            delete definition.schema.properties[serverTimeField];
            definition.schema.required = (definition.schema.required ?? []).filter(
              (key) => key !== serverTimeField,
            );
          }
          if (definition.formKey.startsWith("communication.")) {
            delete definition.schema.properties.occurredTimezone;
            definition.schema.required = (definition.schema.required ?? []).filter(
              (key) => key !== "occurredTimezone",
            );
          }
          if (definition.formKey.startsWith("intake.")) {
            const properties = definition.schema.properties;
            properties.expectedRevision = {
              type: "integer",
              minimum: definition.sourceKind ? 1 : 0,
            };
            definition.schema.required = definition.schema.required.filter(
              (key) => key !== "expectedSourceRevision",
            );
            delete properties.expectedSourceRevision;
            if (["intake.source.dismiss", "intake.source.reopen"].includes(definition.formKey)) {
              properties.expectedEvidenceRevisionId = { type: "string", format: "uuid" };
              definition.schema.required.push("expectedEvidenceRevisionId");
            }
            if (!definition.schema.required.includes("expectedRevision"))
              definition.schema.required.push("expectedRevision");
            if (definition.formKey === "intake.source.import") {
              properties.attachments = {
                type: "array",
                maxItems: 20,
                items: {
                  type: "object",
                  additionalProperties: false,
                  required: ["role", "contentSha256"],
                  properties: {
                    role: { type: "string", enum: ["source_attachment", "raw_source"] },
                    contentSha256: { type: "string", pattern: "^[0-9a-f]{64}$" },
                  },
                },
              };
              definition.schema.required.push("attachments");
            }
          }
          if (definition.formKey === "task.create") {
            delete definition.schema.properties.status;
            definition.schema.properties.relatedLabel = {
              anyOf: [{ type: "string", maxLength: 255 }, { type: "null" }],
              default: null,
              title: "Related label",
            };
          }
          if (definition.formKey === "maintenance.appointment.finish") {
            definition.schema.properties.cancelled = { type: "boolean", default: false };
            definition.schema.properties.reason = { type: "string", maxLength: 1000 };
            delete definition.schema.properties.outcomeNote;
          }
          if (
            [
              "finance.deposit_account.create",
              "finance.deposit_receipt.create_for_lease",
              "finance.deposit_settlement.create_for_lease",
            ].includes(definition.formKey)
          ) {
            definition.schema.properties.leaseId = { type: "string", format: "uuid" };
            definition.schema.required.push("leaseId");
          }
          if (definition.formKey === "lease.renewal.update")
            definition.schema.properties = Object.fromEntries(
              Object.entries(definition.schema.properties).filter(
                ([key]) => !["status", "decidedOn", "correctDecision"].includes(key),
              ),
            );
          if (definition.formKey === "lease.renewal.decide") {
            definition.schema.properties = Object.fromEntries(
              Object.entries(definition.schema.properties).filter(([key]) =>
                [
                  "status",
                  "decidedOn",
                  "correctDecision",
                  "notes",
                  "expectedLeaseRevision",
                  "idempotencyKey",
                ].includes(key),
              ),
            );
            definition.schema.required = [
              "status",
              "decidedOn",
              "expectedLeaseRevision",
              "idempotencyKey",
            ];
          }
          return definition;
        }),
      null,
      2,
    ) + "\n"
  );
}

export function workflowDispatch(openapi) {
  const cases = workflowDefinitions
    .map(([key, , method, path, , , childKey]) => {
      if (key === "maintenance.appointment.finish")
        return `    case "maintenance.appointment.finish": { const { cancelled, reason, ...request } = body; return cancelled ? api.POST("/api/maintenance-appointments/{appointment_id}/cancel", { params: { path: { appointment_id: child } }, headers, body: { ...request, reason } as components["schemas"]["Reason"] }) : api.POST("/api/maintenance-appointments/{appointment_id}/complete", { params: { path: { appointment_id: child } }, headers, body: { ...request, outcomeNote: reason } as components["schemas"]["AppointmentFinish"] }); }`;
      if (
        key === "inspection.evidence.attach" ||
        key === "file.upload" ||
        key === "intake.source.import"
      )
        return `    case ${JSON.stringify(key)}: throw new Error("Reselect verified evidence in the owning workflow editor.");`;
      const schema = openapi.paths[path][method].requestBody.content["application/json"].schema.$ref
        .split("/")
        .at(-1);
      const placeholders = [...path.matchAll(/\{([^}]+)\}/g)];
      const parameters = placeholders.map(
        (match, index) =>
          `${match[1]}: ${key === "finance.deposit_account.create" ? "String(body.leaseId)" : index === 0 && !(childKey && placeholders.length === 1) ? "target" : "child"}`,
      );
      if (key.startsWith("intake.")) {
        const attention = ["intake.source.dismiss", "intake.source.reopen"].includes(key);
        const request = attention
          ? "{ ...request, expectedSourceRevision: expectedRevision, expectedRevision: expectedEvidenceRevisionId }"
          : key === "intake.source.admit"
            ? "request"
            : "{ ...request, expectedSourceRevision: expectedRevision, expectedEvidenceRevisionId }";
        return `    case ${JSON.stringify(key)}: { const { expectedRevision, expectedEvidenceRevisionId, ...request } = body; return api.POST(${JSON.stringify(path)}, { ${parameters.length ? `params: { path: { ${parameters.join(", ")} } }, ` : ""}headers, body: ${request} as components["schemas"][${JSON.stringify(schema)}] }); }`;
      }
      if (
        [
          "finance.deposit_account.create",
          "finance.deposit_receipt.create_for_lease",
          "finance.deposit_settlement.create_for_lease",
        ].includes(key)
      )
        return `    case ${JSON.stringify(key)}: { const { leaseId, ...request } = body; return api.POST(${JSON.stringify(path)}, { params: { path: { lease_id: String(leaseId) } }, headers, body: request as components["schemas"][${JSON.stringify(schema)}] }); }`;
      return `    case ${JSON.stringify(key)}: return api.${method.toUpperCase()}(${JSON.stringify(path)}, { ${parameters.length ? `params: { path: { ${parameters.join(", ")} } }, ` : ""}headers, body: body as components["schemas"][${JSON.stringify(schema)}] });`;
    })
    .join("\n");
  return `// Generated by npm run contracts:generate. Do not edit.\nimport { api } from "../client";\nimport type { components } from "./schema";\nimport { workflows, validateRequest } from "../workflows";\n\n/** Runtime validation precedes the generated type assertion for recovered JSON. */\nexport function dispatchWorkflow(key: string, target: string, child: string, body: Record<string, unknown>, headers?: Record<string, string>) {\n  const definition = workflows.find((item) => item.formKey === key);\n  if (!definition) throw new Error("Unknown workflow.");\n  validateRequest(definition.schema, body);\n  switch (key) {\n${cases}\n    default: throw new Error("Unsupported workflow.");\n  }\n}\n`;
}
