# Module complexity inventory

[Remediation plan](MODULE_COMPLEXITY_REMEDIATION_PLAN.md) · 2026-12-12 · Ruff 0.16.10

Snapshot of the working tree after W0–W7 follow-up. Each heading names the batch and module under `application/apps/server/app/modules/`. Each row combines all flagged rules at one definition. Values are observed counts, with limits in the plan. Use the current scan to locate moved definitions. Keep this baseline unchanged for comparison.

## 1 · hosted_access (75 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/admin_identity.py:25` | `build_admin_identity_app` | C901 34, PLR0913 7, PLR0915 85 |
| `api/central_identity.py:44` | `build_central_identity_app` | PLR0913 10 |
| `api/central_identity.py:302` | `_register_email` | C901 11 |
| `api/destination_identity.py:58` | `destination_router` | C901 26, PLR0915 79 |
| `api/managed_business.py:71` | `__init__` | PLR0913 8 |
| `api/managed_business.py:94` | `_request` | C901 14, PLR0912 13 |
| `api/managed_business.py:150` | `dispatch` | C901 20, PLR0915 62 |
| `api/middleware.py:104` | `__init__` | PLR0913 6 |
| `api/middleware.py:211` | `_dispatch` | C901 20, PLR0912 16, PLR0915 72 |
| `api/operator_recovery.py:156` | `operator_recovery_router` | C901 31, PLR0915 112 |
| `api/operator_security.py:52` | `operator_security_router` | C901 21 |
| `api/request_body.py:31` | `bounded_body` | C901 13 |
| `application/draft_leases.py:11` | `claim` | PLR0913 7 |
| `application/draft_leases.py:29` | `claim` | PLR0913 6 |
| `application/ui_contracts.py:63` | `gated_recovery` | C901 17, PLR0912 16 |
| `infrastructure/admin_entry.py:227` | `build_admin_runtime` | PLR0913 7 |
| `infrastructure/admin_principals.py:32` | `change_admin_principal` | PLR0913 6 |
| `infrastructure/central_handoffs.py:247` | `_issuing_attempt` | PLR0913 6 |
| `infrastructure/central_handoffs.py:327` | `_command` | PLR0913 8 |
| `infrastructure/central_invitations.py:121` | `_claim` | C901 14, PLR0912 13, PLR0915 52 |
| `infrastructure/central_login.py:134` | `_persist` | C901 14, PLR0913 6, PLR0912 13 |
| `infrastructure/cloudflare_identity.py:49` | `redirect_request` | PLR0913 6 |
| `infrastructure/destination_identity.py:71` | `__init__` | PLR0913 6 |
| `infrastructure/destination_identity.py:111` | `begin` | PLR0913 7 |
| `infrastructure/destination_identity.py:303` | `redeem` | PLR0913 6 |
| `infrastructure/destination_identity.py:539` | `_commit` | PLR0913 8 |
| `infrastructure/draft_leases.py:73` | `claim` | PLR0913 7 |
| `infrastructure/firebase_rest.py:40` | `redirect_request` | PLR0913 6 |
| `infrastructure/firebase_rest.py:75` | `request` | C901 13 |
| `infrastructure/firebase_rest.py:217` | `__init__` | PLR0913 6 |
| `infrastructure/firebase_tokens.py:82` | `key` | C901 13, PLR0912 13 |
| `infrastructure/handoff_channel.py:45` | `__init__` | PLR0913 8 |
| `infrastructure/handoff_channel.py:64` | `__call__` | C901 18, PLR0912 17 |
| `infrastructure/identity_cleanup.py:74` | `cleanup_identity` | C901 12, PLR0913 6 |
| `infrastructure/mail_rate_store.py:37` | `__init__` | PLR0913 6 |
| `infrastructure/mail_rate_store.py:97` | `_reserve` | C901 12 |
| `infrastructure/managed_draft_leases.py:27` | `claim` | PLR0913 6 |
| `infrastructure/managed_draft_leases.py:38` | `_claim` | C901 12, PLR0913 6 |
| `infrastructure/operator_entry.py:268` | `candidate` | C901 15, PLR0915 77 |
| `infrastructure/operator_identity_runtime.py:117` | `build_nightly_late_fee_callback` | C901 11, PLR0913 7 |
| `infrastructure/operator_identity_runtime.py:386` | `_integrity_handlers` | C901 13 |
| `infrastructure/operator_security.py:55` | `__init__` | PLR0913 6 |
| `infrastructure/operator_security.py:140` | `sign_out` | PLR0913 6 |
| `infrastructure/provider_configuration.py:98` | `build_central_provider` | PLR0913 6 |
| `infrastructure/shared_identity_entry.py:286` | `create_app` | C901 23, PLR0915 92 |
| `infrastructure/source_lifecycle.py:144` | `execute` | C901 15, PLR0913 6, PLR0912 15 |
| `infrastructure/source_lifecycle.py:350` | `_logout_actor` | PLR0913 7 |
| `infrastructure/source_lifecycle.py:375` | `_changes` | C901 14, PLR0912 13 |
| `infrastructure/source_lifecycle.py:518` | `_commit` | PLR0913 6 |
| `infrastructure/source_sessions.py:58` | `session_row` | PLR0913 6 |
| `infrastructure/source_sessions.py:330` | `consume_recent` | PLR0913 6 |
| `infrastructure/storage_budget.py:69` | `validate_storage_volume` | C901 11 |

## 1 · host_agent (30 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `application/service.py:137` | `_verify` | C901 13 |
| `infrastructure/auth_projection.py:257` | `auth_config` | C901 11, PLR0913 6 |
| `infrastructure/auth_registration.py:63` | `__init__` | PLR0913 7 |
| `infrastructure/auth_registration.py:101` | `load` | PLR0913 7 |
| `infrastructure/backup_proxy.py:98` | `__init__` | PLR0913 6 |
| `infrastructure/backup_proxy.py:228` | `dispatch` | C901 22, PLR0912 21, PLR0915 62 |
| `infrastructure/backup_proxy.py:728` | `_resolve_cli_settings` | C901 11 |
| `infrastructure/container_policy.py:93` | `container_spec` | PLR0913 6 |
| `infrastructure/gateway.py:171` | `__init__` | PLR0913 6 |
| `infrastructure/gateway.py:358` | `apply` | C901 12 |
| `infrastructure/gateway.py:491` | `__call__` | C901 11 |
| `infrastructure/identity_relay.py:82` | `_decode_result` | C901 11 |
| `infrastructure/ingress_bootstrap.py:70` | `__init__` | PLR0913 7 |
| `infrastructure/inventory.py:48` | `__init__` | PLR0913 8 |
| `infrastructure/inventory.py:223` | `_current` | C901 12 |
| `infrastructure/inventory.py:823` | `_apply_observed` | C901 11 |
| `infrastructure/repair_runtime.py:86` | `__init__` | PLR0913 7 |
| `infrastructure/runtime_effects.py:39` | `__init__` | PLR0913 8 |
| `infrastructure/runtime_effects.py:100` | `_sandbox` | C901 13 |
| `infrastructure/runtime_effects.py:140` | `apply` | C901 15, PLR0912 15 |
| `infrastructure/service_runtime.py:244` | `run` | C901 14, PLR0912 14 |
| `infrastructure/shared_identity_probe.py:27` | `read` | PLR0913 6 |
| `infrastructure/tls_hello.py:25` | `server_name` | C901 11 |
| `infrastructure/tls_hello.py:58` | `read_client_hello` | C901 12 |
| `infrastructure/unix_transport.py:37` | `invoke` | C901 11 |

## 1 · hosted_admin (14 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/recovery_router.py:74` | `build_admin_recovery_router` | C901 13 |
| `infrastructure/admin_control.py:327` | `__init__` | PLR0913 6 |
| `infrastructure/admin_recovery.py:211` | `__init__` | PLR0913 13 |
| `infrastructure/admin_recovery.py:276` | `_record_audit` | PLR0913 6 |
| `infrastructure/admin_recovery.py:510` | `_execute_capture_control` | PLR0915 55 |
| `infrastructure/admin_recovery.py:783` | `confirm_control_restore` | C901 19, PLR0913 6, PLR0912 22, PLR0915 103 |
| `infrastructure/admin_recovery.py:1396` | `reconstruct_on_clean_host` | PLR0913 11 |
| `infrastructure/quota_actor.py:54` | `attacks` | PLR0915 53 |
| `infrastructure/recovery_status_ingest.py:331` | `_read_bounded_http_request` | C901 16, PLR0912 15 |
| `infrastructure/recovery_status_ingest.py:383` | `handle_recovery_status_connection` | C901 12 |

## 1 · hosted_recovery (12 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `infrastructure/alerting.py:26` | `redirect_request` | PLR0913 6 |
| `infrastructure/alerting.py:158` | `notify_recovered` | PLR0913 6 |
| `infrastructure/engine.py:147` | `_upload_file_chunks` | PLR0913 7 |
| `infrastructure/engine.py:236` | `create_point` | PLR0913 11 |
| `infrastructure/engine.py:381` | `load_manifest` | C901 14, PLR0913 8, PLR0912 13 |
| `infrastructure/engine.py:523` | `restore_point` | PLR0913 8 |
| `infrastructure/engine.py:592` | `_restore_chunks_to_file` | PLR0913 6 |
| `infrastructure/kms_provider.py:49` | `redirect_request` | PLR0913 6 |
| `infrastructure/scheduler.py:133` | `__init__` | PLR0913 10 |
| `infrastructure/scheduler.py:278` | `__init__` | PLR0913 6 |

## 1 · workspace (20 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:24` | `build_router` | C901 24, PLR0915 51 |
| `application/archive_service.py:72` | `create` | PLR0913 6 |
| `application/archive_service.py:187` | `_validate_managed_file_records` | C901 14, PLR0912 13 |
| `application/backup_service.py:45` | `__init__` | PLR0913 6 |
| `application/backup_service.py:449` | `_audit` | PLR0913 7 |
| `application/backup_state.py:562` | `apply_retention` | C901 11 |
| `application/backup_state.py:645` | `_write_retention_journal` | PLR0913 6 |
| `infrastructure/encrypted_archive.py:182` | `inspect_payload_zip` | C901 17, PLR0912 16 |
| `infrastructure/encrypted_archive.py:328` | `_validate_header` | C901 12 |
| `infrastructure/encrypted_archive.py:380` | `_validate_manifest_consistency` | C901 12 |
| `infrastructure/hosted_recovery.py:398` | `__init__` | PLR0913 21 |
| `infrastructure/hosted_recovery.py:479` | `_record_audit` | PLR0913 6 |
| `infrastructure/hosted_recovery.py:699` | `reconcile_startup` | C901 11 |
| `infrastructure/hosted_recovery.py:1069` | `_run_capture_locked` | PLR0915 67 |
| `infrastructure/hosted_recovery.py:1373` | `_fail_capture` | PLR0913 6 |
| `infrastructure/hosted_recovery.py:2044` | `confirm_restore` | PLR0913 8, PLR0915 75 |

## 1 · audit (7 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:58` | `activity` | PLR0913 7 |
| `application/recorder.py:42` | `record_change` | PLR0913 12 |
| `application/recorder.py:76` | `record_many` | PLR0913 6 |
| `domain/models.py:125` | `change` | PLR0913 12 |
| `infrastructure/schema_validation.py:11` | `validate_audit_schema` | C901 14, PLR0912 13 |
| `infrastructure/sqlite_repository.py:35` | `history` | PLR0913 9 |

## 2 · finance (185 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/deposit_router.py:711` | `accounts` | PLR0913 11 |
| `api/expense_router.py:342` | `build_router` | C901 35, PLR0915 73 |
| `api/expense_router.py:520` | `expenses` | PLR0913 18 |
| `api/expense_router.py:587` | `link_retained_evidence` | C901 11 |
| `api/late_fee_router.py:536` | `build_router` | C901 28, PLR0915 57 |
| `api/late_fee_router.py:742` | `list_portfolio_assessments` | PLR0913 8 |
| `api/prepaid_check_router.py:153` | `build_router` | C901 19 |
| `api/prepaid_check_router.py:217` | `list_checks` | PLR0913 12 |
| `api/router.py:636` | `build_router` | C901 34, PLR0915 68 |
| `api/router.py:747` | `expectations` | PLR0913 12 |
| `api/router.py:979` | `receipts` | PLR0913 12 |
| `application/commands.py:104` | `__init__` | PLR0913 6 |
| `application/deposit_service.py:247` | `_lease_command_write` | PLR0913 8 |
| `application/deposit_service.py:325` | `_command_write` | PLR0913 10 |
| `application/deposit_service.py:439` | `list_accounts` | PLR0913 11 |
| `application/deposit_service.py:748` | `return_nsf_receipt` | PLR0913 7 |
| `application/deposit_service.py:972` | `_copy_settlement_lines` | C901 13 |
| `application/deposit_service.py:1269` | `patch_settlement` | C901 16, PLR0913 9 |
| `application/deposit_service.py:1501` | `add_deduction_source` | C901 13, PLR0913 9 |
| `application/deposit_service.py:1664` | `approve_settlement` | C901 23, PLR0913 7, PLR0915 80 |
| `application/deposit_service.py:1685` | `operation` | C901 19, PLR0912 20, PLR0915 71 |
| `application/deposit_service.py:2127` | `_record_settlement_ledger_change` | PLR0913 7 |
| `application/deposit_service.py:2246` | `carry_over_deposit` | C901 14, PLR0913 9 |
| `application/deposit_service.py:2402` | `void_transfer` | PLR0913 6 |
| `application/deposit_service.py:2523` | `record_settlement_notice` | PLR0913 7 |
| `application/deposit_service.py:2619` | `record_settlement_dispute` | PLR0913 7 |
| `application/deposit_service.py:2710` | `update_refund_delivery` | PLR0913 7 |
| `application/deposit_service.py:2945` | `_queue_draft_blockers` | PLR0913 6 |
| `application/deposit_service.py:2959` | `_queue_account_view` | PLR0913 9 |
| `application/deposit_service.py:3036` | `deduction_reviews` | C901 15, PLR0912 14 |
| `application/deposit_service.py:3232` | `_audit` | PLR0913 7 |
| `application/deposit_service.py:3255` | `_deduction_source_problem` | PLR0913 6 |
| `application/deposit_service.py:3334` | `draft_approval_blockers` | PLR0913 6 |
| `application/deposit_service.py:3379` | `deposit_queue_step` | C901 15, PLR0913 9, PLR0912 14 |
| `application/expense_service.py:286` | `record_expense` | C901 18, PLR0915 51 |
| `application/expense_service.py:290` | `operation` | C901 17, PLR0912 16 |
| `application/expense_service.py:530` | `record_refund` | C901 14 |
| `application/expense_service.py:539` | `operation` | C901 13 |
| `application/expense_service.py:657` | `_command_write` | PLR0913 10 |
| `application/late_fee_ports.py:67` | `list_assessed_late_fees_for_lease` | PLR0913 7 |
| `application/late_fee_service.py:146` | `preview_late_fees` | C901 20, PLR0915 63 |
| `application/late_fee_service.py:179` | `operation` | C901 12, PLR0912 13 |
| `application/late_fee_service.py:274` | `create_policy` | C901 17 |
| `application/late_fee_service.py:293` | `operation` | C901 16 |
| `application/late_fee_service.py:294` | `mutate` | C901 15, PLR0912 16 |
| `application/late_fee_service.py:501` | `assess_late_fee` | C901 21, PLR0915 57 |
| `application/late_fee_service.py:520` | `operation` | C901 20, PLR0915 53 |
| `application/late_fee_service.py:521` | `mutate` | C901 19, PLR0912 18, PLR0915 52 |
| `application/late_fee_service.py:876` | `create_lease_waiver` | C901 12 |
| `application/late_fee_service.py:887` | `operation` | C901 11 |
| `application/late_fee_service.py:1169` | `_voided_receipt_changed_fee` | PLR0913 16 |
| `application/late_fee_service.py:1240` | `_auto_assess_lease` | C901 22, PLR0915 67 |
| `application/late_fee_service.py:1248` | `operation` | C901 20, PLR0912 16, PLR0915 65 |
| `application/late_fee_service.py:1480` | `list_assessments` | C901 22, PLR0913 8, PLR0915 68 |
| `application/late_fee_service.py:1544` | `operation` | C901 12 |
| `application/late_fee_service.py:1771` | `_record_late_fee_receipt_in_tx` | C901 15, PLR0913 8, PLR0912 14 |
| `application/money_models.py:76` | `__post_init__` | C901 12 |
| `application/money_service.py:108` | `read` | PLR0913 6 |
| `application/money_service.py:145` | `read` | PLR0913 6 |
| `application/money_service.py:174` | `read` | PLR0913 6 |
| `application/money_service.py:278` | `_summary` | PLR0913 6 |
| `application/money_service.py:401` | `_decode_cursor` | C901 16, PLR0912 16 |
| `application/pay001_late_fee_adapter.py:62` | `build_charge_allocation_preview` | C901 19, PLR0913 6, PLR0912 19, PLR0915 56 |
| `application/pay001_late_fee_adapter.py:234` | `plan_autopay_occurrence` | PLR0913 6 |
| `application/pay001_late_fee_adapter.py:305` | `apply_provider_payment_outcome_in_transaction` | C901 15, PLR0912 15, PLR0915 72 |
| `application/pay001_late_fee_adapter.py:575` | `apply_provider_return_in_transaction` | PLR0913 6 |
| `application/ports.py:73` | `record_receipt` | PLR0913 7 |
| `application/ports.py:136` | `expectation_page` | PLR0913 11 |
| `application/ports.py:163` | `receipt_page` | PLR0913 10 |
| `application/ports.py:177` | `receipt_chain_page` | PLR0913 11 |
| `application/ports.py:227` | `prepaid_check_page` | PLR0913 12 |
| `application/prepaid_check_service.py:145` | `_command_write` | PLR0913 7 |
| `application/prepaid_check_service.py:194` | `list` | C901 15, PLR0913 12 |
| `application/prepaid_check_service.py:297` | `deposit` | C901 12 |
| `application/prepaid_check_service.py:302` | `operation` | C901 11 |
| `application/prepaid_check_service.py:681` | `_select_or_create_receipt` | PLR0913 7 |
| `application/prepaid_check_service.py:780` | `_record_operation` | PLR0913 9 |
| `application/prepaid_check_service.py:839` | `_deposit_actions` | C901 13, PLR0912 13 |
| `application/receipt_handoff.py:23` | `record_receipt_in_transaction` | C901 19, PLR0913 9, PLR0912 18 |
| `application/receipt_handoff.py:180` | `void_receipt_in_transaction` | PLR0913 7 |
| `application/service.py:53` | `__init__` | PLR0913 7 |
| `application/service.py:371` | `list_expectations` | PLR0913 12 |
| `application/service.py:591` | `list_receipts` | PLR0913 12 |
| `application/service.py:1077` | `ensure_rent_schedule` | C901 14 |
| `application/service.py:1101` | `synchronize` | C901 11 |
| `application/service.py:1315` | `_record_command_write` | PLR0913 9 |
| `application/service.py:1356` | `_expectation_view` | C901 11 |
| `application/service.py:1654` | `_schedule` | C901 19, PLR0912 19, PLR0915 51 |
| `application/service.py:1749` | `_expectation` | PLR0913 10 |
| `application/service.py:1995` | `_plan_credit_allocations` | C901 13 |
| `application/service.py:2058` | `_append_scheduled_period` | C901 13 |
| `domain/expense_models.py:379` | `__post_init__` | C901 18, PLR0912 17 |
| `domain/late_fee_calculator.py:76` | `compute_preview_fingerprint` | PLR0913 10 |
| `domain/late_fee_calculator.py:196` | `calculate_late_fee_preview` | PLR0913 12, PLR0915 52 |
| `domain/late_fee_calculator.py:224` | `_result` | PLR0913 12 |
| `domain/late_fee_models.py:100` | `__post_init__` | C901 17, PLR0912 16 |
| `domain/late_fee_models.py:157` | `_validate_formula_pairing` | C901 15, PLR0912 14 |
| `domain/models.py:171` | `__post_init__` | C901 20, PLR0912 19 |
| `infrastructure/command_validation.py:204` | `_rent_result` | C901 36, PLR0912 37, PLR0915 83 |
| `infrastructure/consumer_command_validation.py:8` | `validate_consumer_result` | C901 11 |
| `infrastructure/consumer_command_validation.py:439` | `_late_fee_assessment` | C901 11 |
| `infrastructure/coverage_reader.py:184` | `_relational_facts` | PLR0913 7 |
| `infrastructure/coverage_reader.py:193` | `_fact` | PLR0913 6 |
| `infrastructure/deposit_attention_reader.py:55` | `attention` | C901 13, PLR0912 13 |
| `infrastructure/deposit_attention_reader.py:161` | `_fact` | PLR0913 7 |
| `infrastructure/deposit_unit_of_work.py:60` | `__init__` | PLR0913 7 |
| `infrastructure/deposit_unit_of_work.py:104` | `__init__` | PLR0913 7 |
| `infrastructure/deposit_unit_of_work.py:320` | `queue_page_ids` | PLR0913 12 |
| `infrastructure/deposit_unit_of_work.py:348` | `classify` | PLR0913 11 |
| `infrastructure/deposit_unit_of_work.py:806` | `apply_rent_deduction_credit` | PLR0913 6 |
| `infrastructure/deposit_unit_of_work.py:838` | `apply_late_fee_deduction_receipt` | PLR0913 6 |
| `infrastructure/expense_unit_of_work.py:35` | `__init__` | PLR0913 6 |
| `infrastructure/expense_unit_of_work.py:89` | `__init__` | PLR0913 6 |
| `infrastructure/expense_unit_of_work.py:176` | `expenses` | C901 14, PLR0912 14 |
| `infrastructure/late_fee_read_adapter.py:46` | `list_assessed_late_fees_for_lease` | PLR0913 7 |
| `infrastructure/late_fee_read_adapter.py:146` | `_hydrate_and_project` | C901 11 |
| `infrastructure/money_unit_of_work.py:84` | `__init__` | PLR0913 6 |
| `infrastructure/receipt_transaction_operations.py:45` | `record_receipt` | PLR0913 7 |
| `infrastructure/schema_validation.py:88` | `validate_finance_schema` | C901 14, PLR0912 13 |
| `infrastructure/schema_validation.py:200` | `validate_finance_data` | C901 19, PLR0912 18 |
| `infrastructure/unit_of_work.py:78` | `__init__` | PLR0913 8 |
| `infrastructure/unit_of_work.py:149` | `__init__` | PLR0913 8 |
| `infrastructure/unit_of_work.py:410` | `expectation_page` | PLR0913 11 |
| `infrastructure/unit_of_work.py:634` | `receipt_page` | PLR0913 10 |
| `infrastructure/unit_of_work.py:686` | `receipt_chain_page` | C901 15, PLR0913 11, PLR0912 14 |
| `infrastructure/unit_of_work.py:1226` | `prepaid_check_page` | C901 15, PLR0913 12, PLR0912 13 |
| `infrastructure/unit_of_work.py:2162` | `late_fee_assessment_page` | C901 16, PLR0913 8, PLR0912 15 |

## 2 · owner_accounting (9 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:226` | `build_router` | C901 19 |
| `api/router.py:294` | `reports` | PLR0913 12 |
| `application/ports.py:36` | `record_receipt` | PLR0913 6 |
| `application/service.py:184` | `verify` | C901 12 |
| `application/service.py:197` | `operation` | C901 11 |
| `application/service.py:342` | `_command_write` | PLR0913 8 |
| `infrastructure/schema_validation.py:15` | `validate_owner_accounting_structure` | C901 12 |
| `infrastructure/unit_of_work.py:20` | `__init__` | PLR0913 7 |
| `infrastructure/unit_of_work.py:118` | `report_page` | PLR0913 12 |

## 3 · leases (60 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:576` | `list_leases` | PLR0913 7 |
| `api/router.py:601` | `directory` | PLR0913 7 |
| `application/ports.py:168` | `record_change` | PLR0913 7 |
| `application/ports.py:182` | `lease_directory_page` | PLR0913 8 |
| `application/ports.py:211` | `lease_views` | PLR0913 7 |
| `application/service.py:370` | `create` | C901 14 |
| `application/service.py:377` | `write` | C901 12 |
| `application/service.py:494` | `directory_page` | PLR0913 8 |
| `application/service.py:587` | `list` | PLR0913 7 |
| `application/service.py:655` | `patch` | C901 13 |
| `application/service.py:667` | `write` | C901 11 |
| `application/service.py:1109` | `action_readiness` | C901 27, PLR0915 92 |
| `application/service.py:1110` | `read` | C901 26, PLR0912 28, PLR0915 91 |
| `application/service.py:1308` | `execute` | PLR0913 6 |
| `application/service.py:1387` | `record_early_move_out` | PLR0913 6 |
| `application/service.py:1408` | `end` | PLR0913 6 |
| `application/service.py:1429` | `terminate` | PLR0913 7 |
| `application/service.py:1650` | `accept_termination_proposal` | C901 13, PLR0913 6 |
| `application/service.py:1665` | `write` | C901 11 |
| `application/service.py:1758` | `transition_termination_case` | C901 13 |
| `application/service.py:1772` | `write` | C901 11 |
| `application/service.py:1877` | `complete_termination_case` | PLR0913 6 |
| `application/service.py:1908` | `void` | C901 17 |
| `application/service.py:1922` | `write` | C901 15, PLR0912 15 |
| `application/service.py:2072` | `correct_start_date` | PLR0913 7 |
| `application/service.py:2274` | `decide_renewal_option` | PLR0913 8 |
| `application/service.py:2423` | `_retire_termination_proposal` | PLR0913 6 |
| `application/service.py:2443` | `_close_open_termination_proposals` | PLR0913 6 |
| `application/service.py:2458` | `_withdraw_pending_terminations` | PLR0913 6 |
| `application/service.py:2525` | `correct_move_out` | C901 12, PLR0913 7 |
| `application/service.py:2672` | `_close` | C901 25, PLR0913 9, PLR0915 69 |
| `application/service.py:2691` | `write` | C901 23, PLR0912 22, PLR0915 63 |
| `application/service.py:3074` | `_begin_lease_occupancy` | PLR0913 8 |
| `application/service.py:3166` | `_apply_lease_timeline` | PLR0913 11 |
| `application/service.py:3283` | `_command_write` | C901 19, PLR0915 73 |
| `application/service.py:3298` | `write` | C901 17, PLR0912 16, PLR0915 67 |
| `application/service.py:3537` | `_lease_policies` | C901 13 |
| `application/service.py:3706` | `_view` | PLR0913 8 |
| `infrastructure/command_validation.py:61` | `_schema` | C901 11 |
| `infrastructure/command_validation.py:211` | `_history` | C901 13 |
| `infrastructure/command_validation.py:223` | `prove` | C901 12 |
| `infrastructure/schema_validation.py:336` | `validate_lease_structure` | C901 14, PLR0912 13 |
| `infrastructure/unit_of_work.py:69` | `__init__` | PLR0913 7 |
| `infrastructure/unit_of_work.py:123` | `lease_directory_page` | PLR0913 8 |
| `infrastructure/unit_of_work.py:281` | `lease_views` | PLR0913 7 |
| `infrastructure/unit_of_work.py:482` | `__init__` | PLR0913 7 |

## 3 · portfolio (39 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:375` | `build_router` | C901 38, PLR0915 77 |
| `api/router.py:452` | `list_properties` | PLR0913 7 |
| `application/attention_ports.py:87` | `inventory_spaces` | PLR0913 6 |
| `application/ports.py:147` | `property_page_ids` | PLR0913 8 |
| `application/ports.py:166` | `record_change` | PLR0913 7 |
| `application/service.py:448` | `list_properties` | PLR0913 6 |
| `application/service.py:508` | `page_properties` | PLR0913 7 |
| `application/service.py:945` | `_prepare_status_mutation` | PLR0913 6 |
| `application/service.py:1054` | `_status_mutation_finish` | PLR0913 6 |
| `application/service.py:1089` | `_finish_manual_status` | PLR0913 7 |
| `application/service.py:1130` | `_change_property_status` | C901 12 |
| `application/service.py:1141` | `write` | C901 11 |
| `application/service.py:1293` | `replace_ownerships` | C901 15, PLR0913 8 |
| `application/service.py:1318` | `write` | C901 12 |
| `application/service.py:1458` | `_edit_scheduled_ownership` | PLR0913 8 |
| `application/service.py:1602` | `change_occupancy` | C901 11 |
| `application/service.py:1954` | `reschedule_scheduled_occupancy` | C901 11 |
| `application/service.py:2146` | `classify_space` | C901 17 |
| `application/service.py:2157` | `write` | C901 16, PLR0912 16 |
| `application/service.py:2318` | `_inventory_write` | C901 16, PLR0915 52 |
| `application/service.py:2339` | `write` | C901 12 |
| `application/service.py:2545` | `_insert_initial_statuses` | PLR0913 6 |
| `application/service.py:2930` | `_validate_inventory` | C901 11 |
| `application/source_timeline.py:101` | `apply` | C901 11 |
| `infrastructure/attention_reader.py:177` | `inventory_spaces` | C901 11, PLR0913 6 |
| `infrastructure/directory_reader.py:43` | `properties` | C901 11 |
| `infrastructure/directory_reader.py:294` | `_previews` | PLR0913 6 |
| `infrastructure/inventory_validation.py:124` | `_validate_inventory_request` | C901 13 |
| `infrastructure/inventory_validation.py:125` | `_validate` | C901 12 |
| `infrastructure/schema_validation.py:199` | `_validate_receipt` | C901 13 |
| `infrastructure/unit_of_work.py:122` | `__init__` | PLR0913 6 |
| `infrastructure/unit_of_work.py:442` | `__init__` | PLR0913 6 |
| `infrastructure/unit_of_work.py:588` | `property_page_ids` | PLR0913 8 |
| `infrastructure/unit_of_work.py:965` | `record_change` | PLR0913 7 |

## 3 · parties (14 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:168` | `build_router` | C901 27, PLR0915 54 |
| `application/command_execution.py:62` | `finish_command` | PLR0913 6 |
| `application/ports.py:24` | `resolve_before_archive` | PLR0913 6 |
| `application/service.py:227` | `archive` | C901 12, PLR0913 6 |
| `application/service.py:337` | `_finish` | PLR0913 7 |
| `domain/contact_values.py:29` | `normalize_contact_value` | C901 12 |
| `infrastructure/schema_validation.py:113` | `validate_party_data` | C901 28, PLR0912 29, PLR0915 72 |
| `infrastructure/schema_validation.py:261` | `_payload` | C901 13 |
| `infrastructure/schema_validation.py:424` | `_contact_audits` | C901 20, PLR0912 19 |

## 3 · tenants (9 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:155` | `build_router` | C901 20 |
| `application/commands.py:90` | `finish` | PLR0913 6 |
| `application/ports.py:32` | `record_change` | PLR0913 7 |
| `infrastructure/command_validation.py:202` | `_transition` | C901 23, PLR0912 24, PLR0915 53 |
| `infrastructure/schema_validation.py:11` | `validate_tenant_structure` | C901 18, PLR0912 17 |
| `infrastructure/unit_of_work.py:265` | `resolve_before_archive` | PLR0913 6 |

## 4 · inspections (32 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:397` | `build_router` | C901 39, PLR0915 84 |
| `application/service.py:188` | `_command` | PLR0913 9 |
| `application/service.py:391` | `create_template` | PLR0913 6 |
| `application/service.py:480` | `patch_template` | PLR0913 9 |
| `application/service.py:586` | `create` | C901 18, PLR0913 13, PLR0915 53 |
| `application/service.py:613` | `write` | C901 14, PLR0912 13 |
| `application/service.py:763` | `patch_report` | PLR0913 8 |
| `application/service.py:840` | `patch_observation` | PLR0913 10 |
| `application/service.py:1005` | `finalize` | C901 11 |
| `application/service.py:1168` | `save_comparisons` | C901 18 |
| `application/service.py:1171` | `write` | C901 17, PLR0912 17 |
| `application/service.py:1295` | `attach_evidence` | C901 13, PLR0913 7 |
| `application/service.py:1411` | `_replace_areas` | C901 21, PLR0912 21, PLR0915 60 |
| `application/service.py:1625` | `_audit` | PLR0913 7 |
| `infrastructure/attention_reader.py:161` | `base_query` | PLR0913 6 |
| `infrastructure/attention_reader.py:320` | `attention` | C901 13, PLR0912 14 |
| `infrastructure/schema_validation.py:63` | `validate_inspection_structure` | C901 11 |
| `infrastructure/schema_validation.py:149` | `validate_inspection_commands` | C901 36, PLR0912 36, PLR0915 79 |
| `infrastructure/unit_of_work.py:42` | `__init__` | PLR0913 6 |
| `infrastructure/unit_of_work.py:99` | `work_page` | C901 11 |
| `infrastructure/unit_of_work.py:757` | `_report_views_for_rows` | C901 11 |

## 4 · files (22 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:148` | `build_router` | C901 26, PLR0915 71 |
| `application/commands.py:34` | `upload_request` | PLR0913 6 |
| `application/service.py:87` | `add` | PLR0913 8 |
| `application/service.py:220` | `upload` | C901 15, PLR0913 7, PLR0912 13, PLR0915 64 |
| `application/service.py:412` | `_receipt` | PLR0913 7 |
| `application/service.py:429` | `add` | PLR0913 7 |
| `application/service.py:488` | `add_in_transaction` | PLR0913 10 |
| `application/service.py:525` | `link_existing_file` | PLR0913 6 |
| `application/verification.py:51` | `verify` | C901 22, PLR0912 23, PLR0915 71 |
| `infrastructure/content_store.py:443` | `materialize` | PLR0913 6 |
| `infrastructure/file_link_reader.py:296` | `_links_for_entities` | PLR0913 6 |
| `infrastructure/schema_validation.py:22` | `validate_file_structure` | C901 14, PLR0912 13 |
| `infrastructure/schema_validation.py:175` | `validate_file_data` | C901 23, PLR0912 23, PLR0915 59 |

## 4 · intake (29 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:118` | `build_router` | C901 29, PLR0915 63 |
| `api/router.py:234` | `list_sources` | PLR0913 11 |
| `application/ports.py:86` | `add` | PLR0913 8 |
| `application/ports.py:126` | `exact_source_for_evidence` | PLR0913 6 |
| `application/ports.py:158` | `record` | PLR0913 9 |
| `application/service.py:102` | `_admit` | C901 30, PLR0915 100 |
| `application/service.py:144` | `operation` | C901 17, PLR0912 16, PLR0915 60 |
| `application/service.py:513` | `list` | PLR0913 11 |
| `application/service.py:551` | `correct` | PLR0913 6 |
| `application/service.py:690` | `attention` | PLR0913 7 |
| `infrastructure/schema_validation.py:141` | `validate_intake_data` | C901 36, PLR0912 35, PLR0915 84 |
| `infrastructure/schema_validation.py:353` | `_validate_operations` | C901 20, PLR0912 21, PLR0915 72 |
| `infrastructure/schema_validation.py:488` | `_validate_duplicate_candidates` | C901 11 |
| `infrastructure/schema_validation.py:584` | `_validate_operation_payload` | C901 11, PLR0913 6 |
| `infrastructure/schema_validation.py:807` | `_validate_lifecycle_consequences` | C901 25, PLR0912 24, PLR0915 71 |
| `infrastructure/unit_of_work.py:129` | `exact_source_for_evidence` | PLR0913 6 |
| `infrastructure/unit_of_work.py:244` | `record` | PLR0913 9 |
| `infrastructure/unit_of_work.py:288` | `list_projections` | PLR0913 11 |

## 5 · maintenance (43 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:745` | `list_issues` | PLR0913 24 |
| `application/commands.py:78` | `execute_command` | C901 13, PLR0913 9 |
| `application/service.py:331` | `transition` | C901 14, PLR0913 8 |
| `application/service.py:343` | `op` | C901 12 |
| `application/service.py:586` | `link_expense` | PLR0913 7 |
| `application/service.py:679` | `update_appointment` | PLR0913 6 |
| `application/service.py:768` | `finish_appointment` | PLR0913 7 |
| `application/service.py:831` | `void_cost` | PLR0913 6 |
| `application/service.py:877` | `archive_expense_link` | PLR0913 6 |
| `application/service.py:998` | `withdraw_quote` | PLR0913 6 |
| `application/service.py:1050` | `decline_quote` | PLR0913 6 |
| `application/service.py:1102` | `create_assignment` | C901 11 |
| `application/service.py:1218` | `end_assignment` | PLR0913 6 |
| `application/service.py:1262` | `create_follow_up` | PLR0913 9 |
| `application/service.py:1363` | `list_issues` | C901 22, PLR0913 24, PLR0912 13 |
| `application/service.py:1577` | `_validated_reporter` | PLR0913 6 |
| `application/service.py:1927` | `_audit` | PLR0913 9 |
| `application/work_journal_service.py:68` | `record` | C901 13 |
| `application/work_journal_service.py:77` | `operation` | C901 12 |
| `domain/models.py:134` | `__post_init__` | C901 11 |
| `domain/work_journal.py:35` | `__post_init__` | C901 13 |
| `infrastructure/command_validation.py:128` | `_validate_receipt` | C901 29, PLR0912 28, PLR0915 62 |
| `infrastructure/schema_validation.py:52` | `validate_maintenance_structure` | C901 14, PLR0912 13 |
| `infrastructure/schema_validation.py:290` | `_validate_reporter_history` | C901 11 |
| `infrastructure/schema_validation.py:599` | `_validate_entity_history` | C901 11 |
| `infrastructure/schema_validation.py:664` | `_validate_identifiers_and_instants` | C901 13 |
| `infrastructure/schema_validation.py:779` | `_validate_values` | C901 12 |
| `infrastructure/unit_of_work.py:45` | `__init__` | PLR0913 11 |
| `infrastructure/unit_of_work.py:559` | `issues_page` | C901 30, PLR0913 24, PLR0912 25, PLR0915 99 |
| `infrastructure/unit_of_work.py:884` | `projection` | C901 21, PLR0912 20, PLR0915 65 |
| `infrastructure/unit_of_work.py:1342` | `__init__` | PLR0913 11 |

## 5 · vendors (39 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:495` | `build_router` | C901 26, PLR0915 52 |
| `api/router.py:591` | `list_providers` | PLR0913 11 |
| `api/router.py:817` | `build_category_router` | C901 16 |
| `application/commands.py:120` | `finish` | PLR0913 7 |
| `application/ports.py:86` | `record_change` | PLR0913 7 |
| `application/ports.py:127` | `list` | PLR0913 11 |
| `application/service.py:324` | `create` | C901 19, PLR0913 11 |
| `application/service.py:812` | `archive_category_assignment` | PLR0913 6 |
| `application/service.py:834` | `restore_category_assignment` | PLR0913 6 |
| `application/service.py:855` | `_assignment_mutate` | C901 14, PLR0913 6 |
| `application/service.py:872` | `write` | C901 11 |
| `application/service.py:1229` | `_child_mutate` | C901 14, PLR0913 7 |
| `infrastructure/category_command_validation.py:176` | `category_transition` | C901 12, PLR0912 13 |
| `infrastructure/category_command_validation.py:264` | `validate` | C901 16, PLR0912 16 |
| `infrastructure/child_command_validation.py:98` | `validate` | C901 18, PLR0912 19, PLR0915 55 |
| `infrastructure/command_validation.py:75` | `_data` | C901 16, PLR0912 16, PLR0915 61 |
| `infrastructure/command_validation.py:265` | `_profile_event` | PLR0913 6 |
| `infrastructure/command_validation.py:301` | `_transition` | C901 13, PLR0912 14 |
| `infrastructure/command_validation.py:358` | `_creation_audits` | C901 11 |
| `infrastructure/schema_validation.py:16` | `validate_vendor_structure` | C901 15, PLR0912 14 |
| `infrastructure/schema_validation.py:346` | `validate_vendor_data` | C901 16, PLR0912 17 |
| `infrastructure/unit_of_work.py:162` | `list` | C901 18, PLR0913 11, PLR0912 17, PLR0915 63 |
| `infrastructure/unit_of_work.py:575` | `_matches` | PLR0913 7 |

## 5 · owner_management (24 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:284` | `build_router` | C901 29 |
| `api/router.py:365` | `list_concerns` | PLR0913 16 |
| `application/commands.py:101` | `finish` | PLR0913 7 |
| `application/service.py:40` | `create` | C901 11 |
| `application/service.py:253` | `transition` | C901 14, PLR0913 7 |
| `application/service.py:278` | `operation` | C901 11 |
| `application/service.py:443` | `conversation_choices` | PLR0913 6 |
| `application/service.py:520` | `list` | C901 23, PLR0912 13, PLR0915 62 |
| `application/service.py:683` | `_create_follow_up` | PLR0913 9 |
| `domain/models.py:118` | `__post_init__` | C901 14, PLR0912 13 |
| `infrastructure/command_validation.py:206` | `_transition` | C901 20, PLR0912 20 |
| `infrastructure/command_validation.py:344` | `_validate_view` | C901 12 |
| `infrastructure/command_validation.py:461` | `_follow_up` | PLR0913 7 |
| `infrastructure/schema_validation.py:32` | `validate_owner_concern_structure` | C901 12 |
| `infrastructure/schema_validation.py:141` | `_validate_data` | C901 28, PLR0912 27, PLR0915 52 |
| `infrastructure/schema_validation.py:345` | `_audit_history` | C901 18, PLR0912 17 |

## 5 · tasks (34 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:103` | `list_tasks` | PLR0913 8 |
| `api/router.py:146` | `follow_ups` | PLR0913 7 |
| `application/editing.py:27` | `normalize_changes` | C901 19, PLR0912 18 |
| `application/mutations.py:43` | `__post_init__` | C901 17, PLR0912 16 |
| `application/mutations.py:142` | `mutate` | C901 18 |
| `application/mutations.py:152` | `write` | C901 16, PLR0912 16 |
| `application/ports.py:65` | `cancel_task_if_open` | PLR0913 6 |
| `application/ports.py:128` | `record_change` | PLR0913 7 |
| `application/ports.py:157` | `page` | PLR0913 7 |
| `application/ports.py:171` | `reminder_queue` | PLR0913 7 |
| `application/service.py:56` | `__post_init__` | C901 11 |
| `application/service.py:215` | `page` | PLR0913 9 |
| `application/service.py:513` | `_due_filter` | C901 11 |
| `application/waiting.py:69` | `__post_init__` | C901 21, PLR0912 20 |
| `application/waiting_service.py:63` | `mutate` | C901 11 |
| `domain/attention.py:43` | `next_transition` | PLR0913 6 |
| `infrastructure/mutation_validation.py:77` | `_validate_operation` | C901 25, PLR0912 26, PLR0915 70 |
| `infrastructure/schema_validation.py:28` | `validate_task_structure` | C901 19, PLR0912 18 |
| `infrastructure/schema_validation.py:153` | `validate_creation_data` | C901 13 |
| `infrastructure/schema_validation.py:263` | `validate_task_data` | C901 32, PLR0912 31, PLR0915 72 |
| `infrastructure/schema_validation.py:494` | `_validate_receipt_references` | C901 13 |
| `infrastructure/transaction_operations.py:59` | `cancel_task_if_open` | PLR0913 6 |
| `infrastructure/unit_of_work.py:93` | `page` | PLR0913 7 |
| `infrastructure/unit_of_work.py:157` | `reminder_queue` | PLR0913 7 |
| `infrastructure/unit_of_work.py:538` | `record_change` | PLR0913 7 |

## 5 · communications (18 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:239` | `build_router` | C901 21 |
| `api/router.py:329` | `list_communications` | PLR0913 14 |
| `application/ports.py:94` | `list_views` | PLR0913 11 |
| `application/ports.py:108` | `record_change` | PLR0913 7 |
| `application/service.py:372` | `patch` | C901 13 |
| `application/service.py:384` | `operation` | C901 12 |
| `application/service.py:703` | `_unchanged` | C901 11 |
| `application/service.py:740` | `_complete` | PLR0913 10 |
| `application/service.py:776` | `list` | C901 12, PLR0913 11 |
| `infrastructure/schema_validation.py:65` | `validate_communication_structure` | C901 11 |
| `infrastructure/schema_validation.py:157` | `_validate_data` | C901 40, PLR0912 40, PLR0915 113 |
| `infrastructure/schema_validation.py:375` | `_validate_payload_result` | C901 13 |
| `infrastructure/unit_of_work.py:203` | `list_views` | C901 17, PLR0913 11, PLR0912 16 |

## 5 · operator (16 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:243` | `build_router` | PLR0913 8 |
| `api/router.py:318` | `register_recovery` | C901 11 |
| `application/cursors.py:71` | `decode_cursor` | C901 11 |
| `application/cursors.py:167` | `decode_attention_cursor` | C901 13 |
| `application/directory_service.py:208` | `_coverage_previews` | PLR0913 7 |
| `application/home_registry.py:199` | `validate_item` | C901 25, PLR0912 24 |
| `application/home_service.py:386` | `_collection` | PLR0913 6 |
| `application/home_service.py:505` | `_inventory_cursor` | PLR0913 6 |
| `application/overview_service.py:98` | `overview` | C901 11 |
| `application/service.py:43` | `__init__` | PLR0913 6 |
| `application/service.py:197` | `save_recovery` | PLR0913 9 |
| `application/service.py:660` | `record_operation` | PLR0913 10 |
| `infrastructure/coverage_attention_reader.py:278` | `_projection` | PLR0913 8 |
| `infrastructure/schema_validation.py:316` | `_validate_operations` | C901 12 |
| `infrastructure/schema_validation.py:613` | `_validate_history_transition` | C901 12 |

## 5 · ai_governance (37 warnings)

| File and line | Function | Measured values |
| --- | --- | --- |
| `api/router.py:158` | `build_router` | C901 34, PLR0915 72 |
| `api/router.py:433` | `drafts` | PLR0913 8 |
| `application/external_effects.py:70` | `__init__` | PLR0913 6 |
| `application/external_effects.py:128` | `_execute` | C901 15 |
| `application/ports.py:123` | `complete_approval` | PLR0913 6 |
| `application/ports.py:176` | `record_audit` | PLR0913 9 |
| `application/ports.py:207` | `page_draft_rows` | PLR0913 8 |
| `application/service.py:284` | `__init__` | PLR0913 8 |
| `application/service.py:306` | `run` | C901 13, PLR0913 8 |
| `application/service.py:607` | `_succeed` | PLR0913 10 |
| `application/service.py:849` | `_policy_error` | C901 11 |
| `application/service.py:966` | `__init__` | PLR0913 7 |
| `application/service.py:1039` | `_audit` | PLR0913 8 |
| `application/service.py:1105` | `update_settings` | C901 11 |
| `application/service.py:1623` | `_decide` | C901 12, PLR0913 6 |
| `application/service.py:1798` | `_record_audit` | PLR0913 9 |
| `infrastructure/external_validation.py:30` | `validate_external_operations` | C901 26, PLR0912 28, PLR0915 66 |
| `infrastructure/schema_validation.py:34` | `validate_ai_governance_schema` | PLR0913 6 |
| `infrastructure/schema_validation.py:76` | `validate_ai_governance_data` | PLR0913 6 |
| `infrastructure/schema_validation.py:262` | `_validate_retained_drafts` | C901 19, PLR0912 18, PLR0915 58 |
| `infrastructure/schema_validation.py:524` | `_validate_exact_schema` | C901 20, PLR0912 19 |
| `infrastructure/schema_validation.py:649` | `_validate_command_operations` | C901 18, PLR0912 17, PLR0915 54 |
| `infrastructure/schema_validation.py:941` | `_validate_run_audits` | C901 18, PLR0912 18 |
| `infrastructure/unit_of_work.py:481` | `record_audit` | PLR0913 9 |
| `infrastructure/unit_of_work.py:510` | `complete_approval` | PLR0913 6 |
| `infrastructure/unit_of_work.py:596` | `page_drafts` | PLR0913 8 |
