import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { formatDate, formatUsd } from "../shared/presentation";
import { label } from "./fields";
import { readResult } from "./reads";

export function DepositReceiptNsfAction({
  accountId,
  receiptId,
  revision,
  defaultDate,
}: {
  accountId: string;
  receiptId: string;
  revision: number;
  defaultDate: string;
}) {
  const { scope } = useWorkspace();
  const [returnedOn, setReturnedOn] = useState(defaultDate);
  const [reason, setReason] = useState("Returned / NSF by bank");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  if (!scope.canWrite) return null;

  const submit = async () => {
    setBusy(true);
    setError(undefined);
    try {
      readResult(
        await api.POST("/api/security-deposits/{account_id}/receipts/{receipt_id}/return-nsf", {
          params: { path: { account_id: accountId, receipt_id: receiptId } },
          body: {
            returnedOn,
            reason: reason.trim(),
            confirmed,
            expectedRevision: revision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      );
      await scope.client.invalidateQueries();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record NSF return.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <details>
      <summary>Record returned / NSF payment</summary>
      <div className="tidy-form-grid">
        <label>
          Bank return date
          <input
            type="date"
            value={returnedOn}
            disabled={busy}
            onChange={(event) => setReturnedOn(event.target.value)}
          />
        </label>
        <label>
          Return reason
          <input
            type="text"
            value={reason}
            disabled={busy}
            onChange={(event) => setReason(event.target.value)}
          />
        </label>
        <label>
          <input
            type="checkbox"
            checked={confirmed}
            disabled={busy}
            onChange={(event) => setConfirmed(event.target.checked)}
          />
          I confirm this deposit payment was returned / NSF by the bank
        </label>
        {error && <p role="alert">{error}</p>}
        <button
          type="button"
          disabled={busy || !confirmed || !returnedOn || !reason.trim()}
          onClick={() => void submit()}
        >
          {busy ? "Recording…" : "Confirm returned / NSF"}
        </button>
      </div>
    </details>
  );
}

type DeliveryMethod = "mail" | "certified_mail" | "email" | "hand_delivered" | "portal" | "other";
type DisputeStatus = "none" | "open" | "resolved";

export function SettlementNoticeAndDisputePanel({
  accountId,
  settlement,
}: {
  accountId: string;
  settlement: Record<string, unknown>;
}) {
  const { scope } = useWorkspace();
  const settlementId = scalar(settlement.id);
  const status = scalar(settlement.status);
  const [forwardingAddress, setForwardingAddress] = useState(
    scalar(settlement.forwardingAddress, ""),
  );
  const [noticeSentOn, setNoticeSentOn] = useState(scalar(settlement.noticeSentOn, ""));
  const [noticeDeliveryMethod, setNoticeDeliveryMethod] = useState<DeliveryMethod | "">(
    (scalar(settlement.noticeDeliveryMethod, "") as DeliveryMethod | "") || "",
  );
  const [noticeReference, setNoticeReference] = useState(scalar(settlement.noticeReference, ""));
  const [noticeBusy, setNoticeBusy] = useState(false);
  const [noticeError, setNoticeError] = useState<string>();

  const currentDispute = (scalar(settlement.disputeStatus, "none") as DisputeStatus) || "none";
  const [disputeStatus, setDisputeStatus] = useState<DisputeStatus>(currentDispute);
  const [disputeRecordedOn, setDisputeRecordedOn] = useState(
    scalar(settlement.disputeRecordedOn, ""),
  );
  const [disputeNotes, setDisputeNotes] = useState(scalar(settlement.disputeNotes, ""));
  const [disputeResolvedOn, setDisputeResolvedOn] = useState(
    scalar(settlement.disputeResolvedOn, ""),
  );
  const [disputeBusy, setDisputeBusy] = useState(false);
  const [disputeError, setDisputeError] = useState<string>();

  if (status !== "approved" && status !== "completed") return null;

  const saveNotice = async () => {
    setNoticeBusy(true);
    setNoticeError(undefined);
    try {
      const account = readResult(
        await api.GET("/api/security-deposits/{account_id}", {
          params: { path: { account_id: accountId } },
        }),
      );
      readResult(
        await api.POST("/api/security-deposit-settlements/{settlement_id}/notice", {
          params: { path: { settlement_id: settlementId } },
          body: {
            forwardingAddress: forwardingAddress.trim() || null,
            noticeSentOn: noticeSentOn || null,
            noticeDeliveryMethod: noticeDeliveryMethod || null,
            noticeReference: noticeReference.trim() || null,
            expectedRevision: account.depositAccountRevision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      );
      await scope.client.invalidateQueries();
    } catch (err) {
      setNoticeError(err instanceof Error ? err.message : "Could not save notice details.");
    } finally {
      setNoticeBusy(false);
    }
  };

  const saveDispute = async () => {
    setDisputeBusy(true);
    setDisputeError(undefined);
    try {
      const account = readResult(
        await api.GET("/api/security-deposits/{account_id}", {
          params: { path: { account_id: accountId } },
        }),
      );
      readResult(
        await api.POST("/api/security-deposit-settlements/{settlement_id}/dispute", {
          params: { path: { settlement_id: settlementId } },
          body: {
            disputeStatus,
            disputeRecordedOn: disputeRecordedOn || null,
            disputeNotes: disputeNotes.trim() || null,
            disputeResolvedOn: disputeResolvedOn || null,
            expectedRevision: account.depositAccountRevision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      );
      await scope.client.invalidateQueries();
    } catch (err) {
      setDisputeError(err instanceof Error ? err.message : "Could not save dispute status.");
    } finally {
      setDisputeBusy(false);
    }
  };

  return (
    <section className="record-detail-panel" aria-label="Notice delivery and dispute tracking">
      <h3>Notice delivery &amp; dispute tracking</h3>
      {currentDispute === "open" && (
        <p>
          <span className="record-pill">Dispute open</span>{" "}
          {settlement.disputeRecordedOn
            ? `Recorded ${formatDate(scalar(settlement.disputeRecordedOn))}`
            : ""}
          {settlement.disputeNotes ? ` · ${scalar(settlement.disputeNotes)}` : ""}
        </p>
      )}
      {currentDispute === "resolved" && (
        <p>
          <span className="record-pill">Dispute resolved</span>{" "}
          {settlement.disputeResolvedOn
            ? `Resolved ${formatDate(scalar(settlement.disputeResolvedOn))}`
            : ""}
        </p>
      )}
      {!!settlement.noticeSentOn && (
        <p>
          Notice sent {formatDate(scalar(settlement.noticeSentOn))}
          {settlement.noticeDeliveryMethod
            ? ` via ${label(scalar(settlement.noticeDeliveryMethod).replaceAll("_", " "))}`
            : ""}
          {settlement.noticeReference ? ` (${scalar(settlement.noticeReference)})` : ""}
        </p>
      )}
      {!!settlement.forwardingAddress && (
        <p>Forwarding address: {scalar(settlement.forwardingAddress)}</p>
      )}
      {scope.canWrite && (
        <>
          <details>
            <summary>Record statement notice &amp; forwarding address</summary>
            <div className="tidy-form-grid">
              <label>
                Tenant forwarding address
                <input
                  type="text"
                  value={forwardingAddress}
                  disabled={noticeBusy}
                  onChange={(event) => setForwardingAddress(event.target.value)}
                />
              </label>
              <label>
                Notice sent date
                <input
                  type="date"
                  value={noticeSentOn}
                  disabled={noticeBusy}
                  onChange={(event) => setNoticeSentOn(event.target.value)}
                />
              </label>
              <label>
                Delivery method
                <select
                  value={noticeDeliveryMethod}
                  disabled={noticeBusy}
                  onChange={(event) =>
                    setNoticeDeliveryMethod(event.target.value as DeliveryMethod | "")
                  }
                >
                  <option value="">Not specified</option>
                  <option value="mail">Mail</option>
                  <option value="certified_mail">Certified mail</option>
                  <option value="email">Email</option>
                  <option value="hand_delivered">Hand delivered</option>
                  <option value="portal">Portal</option>
                  <option value="other">Other</option>
                </select>
              </label>
              <label>
                Tracking or delivery reference
                <input
                  type="text"
                  value={noticeReference}
                  disabled={noticeBusy}
                  onChange={(event) => setNoticeReference(event.target.value)}
                />
              </label>
              {noticeError && <p role="alert">{noticeError}</p>}
              <button type="button" disabled={noticeBusy} onClick={() => void saveNotice()}>
                {noticeBusy ? "Saving…" : "Save notice details"}
              </button>
            </div>
          </details>
          <details>
            <summary>Track or resolve tenant dispute</summary>
            <div className="tidy-form-grid">
              <label>
                Dispute status
                <select
                  value={disputeStatus}
                  disabled={disputeBusy}
                  onChange={(event) => setDisputeStatus(event.target.value as DisputeStatus)}
                >
                  <option value="none">No dispute</option>
                  <option value="open">Open dispute</option>
                  <option value="resolved">Resolved</option>
                </select>
              </label>
              {disputeStatus !== "none" && (
                <>
                  <label>
                    Dispute recorded date
                    <input
                      type="date"
                      value={disputeRecordedOn}
                      disabled={disputeBusy}
                      onChange={(event) => setDisputeRecordedOn(event.target.value)}
                    />
                  </label>
                  <label>
                    Dispute notes
                    <textarea
                      value={disputeNotes}
                      disabled={disputeBusy}
                      onChange={(event) => setDisputeNotes(event.target.value)}
                    />
                  </label>
                </>
              )}
              {disputeStatus === "resolved" && (
                <label>
                  Resolved date
                  <input
                    type="date"
                    value={disputeResolvedOn}
                    disabled={disputeBusy}
                    onChange={(event) => setDisputeResolvedOn(event.target.value)}
                  />
                </label>
              )}
              {disputeError && <p role="alert">{disputeError}</p>}
              <button type="button" disabled={disputeBusy} onClick={() => void saveDispute()}>
                {disputeBusy ? "Saving…" : "Save dispute status"}
              </button>
            </div>
          </details>
        </>
      )}
    </section>
  );
}

type RefundDeliveryStatus = "issued" | "cleared" | "returned_unclaimed" | "escheated";

export function RefundDeliveryStatusControl({
  accountId,
  refund,
}: {
  accountId: string;
  refund: Record<string, unknown>;
}) {
  const { scope } = useWorkspace();
  const refundId = scalar(refund.id);
  const current = (scalar(refund.deliveryStatus, "issued") as RefundDeliveryStatus) || "issued";
  const [deliveryStatus, setDeliveryStatus] = useState<RefundDeliveryStatus>(current);
  const [updatedOn, setUpdatedOn] = useState(scalar(refund.deliveryStatusUpdatedOn, ""));
  const [notes, setNotes] = useState(scalar(refund.deliveryStatusNotes, ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const save = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const account = readResult(
        await api.GET("/api/security-deposits/{account_id}", {
          params: { path: { account_id: accountId } },
        }),
      );
      readResult(
        await api.POST("/api/security-deposits/{account_id}/refunds/{refund_id}/delivery-status", {
          params: { path: { account_id: accountId, refund_id: refundId } },
          body: {
            deliveryStatus,
            updatedOn: updatedOn || null,
            notes: notes.trim() || null,
            expectedRevision: account.depositAccountRevision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      );
      await scope.client.invalidateQueries();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update refund delivery status.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <p>
        Delivery status: <span className="record-pill">{label(current.replaceAll("_", " "))}</span>
        {refund.deliveryStatusUpdatedOn
          ? ` · ${formatDate(scalar(refund.deliveryStatusUpdatedOn))}`
          : ""}
        {refund.deliveryStatusNotes ? ` · ${scalar(refund.deliveryStatusNotes)}` : ""}
      </p>
      {scope.canWrite && (
        <details>
          <summary>Update refund delivery status</summary>
          <div className="tidy-form-grid">
            <label>
              Status
              <select
                value={deliveryStatus}
                disabled={busy}
                onChange={(event) => setDeliveryStatus(event.target.value as RefundDeliveryStatus)}
              >
                <option value="issued">Issued</option>
                <option value="cleared">Cleared</option>
                <option value="returned_unclaimed">Returned / unclaimed</option>
                <option value="escheated">Escheated</option>
              </select>
            </label>
            <label>
              Status date
              <input
                type="date"
                value={updatedOn}
                disabled={busy}
                onChange={(event) => setUpdatedOn(event.target.value)}
              />
            </label>
            <label>
              Notes
              <input
                type="text"
                value={notes}
                disabled={busy}
                onChange={(event) => setNotes(event.target.value)}
              />
            </label>
            {error && <p role="alert">{error}</p>}
            <button type="button" disabled={busy} onClick={() => void save()}>
              {busy ? "Saving…" : "Save delivery status"}
            </button>
          </div>
        </details>
      )}
    </div>
  );
}

export function RenewalDepositCarryOver({
  fromLeaseId,
  toLeaseId,
  availableAmount,
  fromRevision,
  defaultDate,
}: {
  fromLeaseId: string;
  toLeaseId: string;
  availableAmount: string;
  fromRevision: number;
  defaultDate: string;
}) {
  const { scope } = useWorkspace();
  const [amount, setAmount] = useState(availableAmount);
  const [transferredOn, setTransferredOn] = useState(defaultDate);
  const [notes, setNotes] = useState("Carried over from predecessor lease");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [done, setDone] = useState(false);

  const successor = useQuery({
    queryKey: scope.key("carryover-destination", toLeaseId),
    enabled: scope.canWrite,
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/leases/{lease_id}/security-deposit", {
        params: { path: { lease_id: toLeaseId } },
        signal,
      });
      return result.response.status === 404 ? null : readResult(result);
    },
  });
  const request = useRef<{ fingerprint: string; key: string }>(undefined);

  if (!scope.canWrite || availableAmount === "0.00") return null;

  const submit = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const expectedRevision = successor.data?.depositAccountRevision ?? 0;
      const fingerprint = JSON.stringify([
        fromRevision,
        expectedRevision,
        amount,
        transferredOn,
        notes,
      ]);
      if (request.current?.fingerprint !== fingerprint)
        request.current = { fingerprint, key: crypto.randomUUID() };
      readResult(
        await api.POST("/api/leases/{lease_id}/security-deposit/carry-over", {
          params: { path: { lease_id: toLeaseId } },
          body: {
            fromLeaseId,
            amount,
            transferredOn,
            notes: notes.trim() || null,
            confirmed,
            expectedRevision,
            fromExpectedRevision: fromRevision,
            idempotencyKey: request.current.key,
          },
        }),
      );
      setDone(true);
      await scope.client.invalidateQueries();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not carry over prior deposit.");
    } finally {
      setBusy(false);
    }
  };

  if (done) return <p role="status">Carried over {formatUsd(amount)} to this renewal lease.</p>;

  return (
    <details>
      <summary>Carry over prior deposit ({formatUsd(availableAmount)} held)</summary>
      <div className="tidy-form-grid">
        <label>
          Amount to carry over
          <input
            type="text"
            value={amount}
            disabled={busy}
            onChange={(event) => setAmount(event.target.value)}
          />
        </label>
        <label>
          Transfer date
          <input
            type="date"
            value={transferredOn}
            disabled={busy}
            onChange={(event) => setTransferredOn(event.target.value)}
          />
        </label>
        <label>
          Notes
          <input
            type="text"
            value={notes}
            disabled={busy}
            onChange={(event) => setNotes(event.target.value)}
          />
        </label>
        <label>
          <input
            type="checkbox"
            checked={confirmed}
            disabled={busy}
            onChange={(event) => setConfirmed(event.target.checked)}
          />
          I confirm carrying over this held security deposit to the renewal lease
        </label>
        {error && <p role="alert">{error}</p>}
        {successor.isError && (
          <button type="button" onClick={() => void successor.refetch()}>
            Retry renewal deposit check
          </button>
        )}
        <button
          type="button"
          disabled={busy || !successor.isSuccess || !confirmed || !amount.trim() || !transferredOn}
          onClick={() => void submit()}
        >
          {busy ? "Carrying over…" : "Confirm deposit carryover"}
        </button>
      </div>
    </details>
  );
}

export function DepositCarryovers({
  accountId,
  revision,
}: {
  accountId: string;
  revision: number;
}) {
  const { scope } = useWorkspace();
  const transfers = useQuery({
    queryKey: scope.key("deposit-transfers", accountId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposits/{account_id}/transfers", {
          signal,
          params: { path: { account_id: accountId } },
        }),
      ),
  });
  const [selected, setSelected] = useState<string>();
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string>();
  const [problem, setProblem] = useState<string>();
  const request = useRef<{ fingerprint: string; key: string }>(undefined);
  const target = transfers.data?.find((transfer) => transfer.id === selected);
  const fromId = target?.fromAccountId ?? "";
  const predecessor = useQuery({
    queryKey: scope.key("deposit-transfer-predecessor", fromId),
    enabled: Boolean(fromId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposits/{account_id}", {
          signal,
          params: { path: { account_id: fromId } },
        }),
      ),
  });

  async function save() {
    if (!target || !predecessor.data || !confirmed || !reason.trim()) return;
    const fromExpectedRevision = predecessor.data.depositAccountRevision;
    const fingerprint = JSON.stringify([target.id, revision, fromExpectedRevision, reason]);
    if (request.current?.fingerprint !== fingerprint)
      request.current = { fingerprint, key: crypto.randomUUID() };
    setBusy(true);
    setProblem(undefined);
    try {
      readResult(
        await api.POST("/api/security-deposits/{account_id}/transfers/{transfer_id}/void", {
          params: { path: { account_id: accountId, transfer_id: target.id } },
          body: {
            expectedRevision: revision,
            fromExpectedRevision,
            idempotencyKey: request.current.key,
            reason,
            confirmed,
          },
        }),
      );
      setSelected(undefined);
      setStatus("Deposit carryover voided.");
      await scope.client.invalidateQueries();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Could not void deposit carryover.");
    } finally {
      setBusy(false);
    }
  }

  if (transfers.isError)
    return (
      <button type="button" onClick={() => void transfers.refetch()}>
        Retry deposit carryovers
      </button>
    );
  if (!transfers.data?.length) return null;

  return (
    <section className="record-detail-panel" aria-label="Deposit carryovers">
      <h3>Deposit carryovers</h3>
      {status && <p role="status">{status}</p>}
      <ul>
        {transfers.data.map((transfer) => {
          const incoming = transfer.toAccountId === accountId;
          return (
            <li key={transfer.id} id={`deposit-transfer-${transfer.id}`}>
              <strong>{formatUsd(transfer.amount)}</strong>{" "}
              {incoming ? "from prior lease" : "to renewal lease"} ·{" "}
              {formatDate(transfer.transferredOn)}
              {" · "}
              <Link
                to={`/money?record=deposit&id=${incoming ? transfer.fromAccountId : transfer.toAccountId}`}
              >
                {incoming ? "View prior deposit" : "View renewal deposit"}
              </Link>
              {transfer.voidedAt ? (
                <p>Voided · {transfer.voidReason}</p>
              ) : (
                incoming &&
                scope.canWrite &&
                selected !== transfer.id && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      setSelected(transfer.id);
                      setConfirmed(false);
                      setReason("");
                      setProblem(undefined);
                      setStatus(undefined);
                    }}
                  >
                    Void carryover
                  </button>
                )
              )}
            </li>
          );
        })}
      </ul>
      {target && !target.voidedAt && (
        <form
          className="tidy-form-grid"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <h4>Void {formatUsd(target.amount)} deposit carryover</h4>
          <p>This restores the amount to the prior deposit account.</p>
          <label>
            Reason
            <input
              required
              maxLength={1000}
              value={reason}
              disabled={busy}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              disabled={busy}
              onChange={(event) => setConfirmed(event.target.checked)}
            />{" "}
            I confirm this carryover should be voided
          </label>
          {problem && <p role="alert">{problem}</p>}
          {predecessor.isError && (
            <button type="button" onClick={() => void predecessor.refetch()}>
              Retry prior deposit check
            </button>
          )}
          <div>
            <button
              type="submit"
              disabled={busy || !predecessor.isSuccess || !confirmed || !reason.trim()}
            >
              Void deposit carryover
            </button>
            <button type="button" disabled={busy} onClick={() => setSelected(undefined)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
