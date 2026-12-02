import { useState } from "react";
import { record, scalar } from "@epm/contracts/workflows";
import { useDefaultTimeZone } from "../shared/form-time-zone";
import { TimeZoneSelect, ZonedDateTimeInput } from "../shared/zoned-date-time";

const SOURCE_KINDS = [
  { value: "email_message", label: "Email message", channel: "email" },
  { value: "sms_message", label: "SMS message", channel: "sms" },
  { value: "chat_message", label: "Chat message", channel: "chat" },
  { value: "operator_note", label: "Operator note", channel: "internal" },
  { value: "voice_transcript", label: "Voice transcript", channel: "voice" },
] as const;

const CHANNELS = [
  { value: "email", label: "Email" },
  { value: "sms", label: "SMS" },
  { value: "chat", label: "Chat" },
  { value: "internal", label: "Internal" },
  { value: "voice", label: "Voice" },
] as const;

const PARTICIPANT_ROLES = [
  { value: "sender", label: "Sender" },
  { value: "recipient", label: "Recipient" },
  { value: "cc", label: "CC" },
  { value: "participant", label: "Participant" },
  { value: "other", label: "Other" },
] as const;

export function IntakeSourceFields({
  formKey,
  values,
  disabled,
  onChange,
}: {
  formKey: string;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const defaultZone = useDefaultTimeZone();
  const [zone, setZone] = useState(defaultZone);
  const participants = Array.isArray(values.participants) ? values.participants.map(record) : [];
  const hasAdvanced = Boolean(
    scalar(values.provider) ||
    scalar(values.externalSourceId) ||
    scalar(values.conversationRef) ||
    (scalar(values.originSystem) && scalar(values.originSystem) !== "local_operator"),
  );
  const isCorrect = formKey === "intake.source.correct";
  const isSupersede = formKey === "intake.source.supersede";

  return (
    <div className="tidy-form-sections">
      {(isCorrect || isSupersede) && (
        <section className="tidy-form-section" aria-label="Change reason">
          <h3>{isCorrect ? "Reason for correction" : "Reason for replacement"}</h3>
          <div className="workflow-field">
            <label>
              {isCorrect ? "Correction reason (required)" : "Reason (required)"}
              <textarea
                rows={2}
                required
                maxLength={1000}
                disabled={disabled}
                placeholder={
                  isCorrect
                    ? "Explain what is being corrected"
                    : "Explain why this source is replacing the earlier record"
                }
                value={scalar(isCorrect ? values.correctionReason : values.reason)}
                onChange={(event) =>
                  onChange({
                    ...values,
                    [isCorrect ? "correctionReason" : "reason"]: event.target.value,
                  })
                }
              />
            </label>
          </div>
        </section>
      )}

      <section className="tidy-form-section" aria-label="Source message">
        <h3>Source message</h3>
        <div className="tidy-form-grid">
          <label>
            Source type (required)
            <select
              disabled={disabled}
              value={scalar(values.sourceKind, "operator_note")}
              onChange={(event) => {
                const nextKind = event.target.value;
                const matched = SOURCE_KINDS.find((item) => item.value === nextKind);
                onChange({
                  ...values,
                  sourceKind: nextKind,
                  ...(matched ? { channel: matched.channel } : {}),
                });
              }}
            >
              {SOURCE_KINDS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Channel (required)
            <select
              disabled={disabled}
              value={scalar(values.channel, "internal")}
              onChange={(event) => onChange({ ...values, channel: event.target.value })}
            >
              {CHANNELS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="workflow-field">
          <label>
            Subject (optional)
            <input
              type="text"
              maxLength={500}
              disabled={disabled}
              placeholder="Subject line or short title"
              value={scalar(values.subject)}
              onChange={(event) =>
                onChange({ ...values, subject: event.target.value || undefined })
              }
            />
          </label>
        </div>
        <div className="workflow-field">
          <label>
            Message / content (required)
            <textarea
              rows={5}
              required
              disabled={disabled}
              placeholder="Paste or enter the original email, SMS, transcript, or note"
              value={scalar(values.body)}
              onChange={(event) => onChange({ ...values, body: event.target.value })}
            />
          </label>
        </div>
        <div className="workflow-field">
          <ZonedDateTimeInput
            label="Occurred at"
            required
            value={scalar(values.occurredAtUtc)}
            timeZone={zone}
            disabled={disabled}
            onChange={(next) => onChange({ ...values, occurredAtUtc: next })}
          />
          <details className="task-exact-time-details">
            <summary>Time zone ({zone})</summary>
            <TimeZoneSelect label="Time zone" value={zone} disabled={disabled} onChange={setZone} />
          </details>
        </div>
      </section>

      <section className="tidy-form-section" aria-label="Participants">
        <div className="comm-participant-header">
          <h3>Participants (optional)</h3>
          <button
            type="button"
            disabled={disabled || participants.length >= 50}
            onClick={() =>
              onChange({
                ...values,
                participants: [...participants, { role: "sender", display: "", address: "" }],
              })
            }
          >
            + Add participant
          </button>
        </div>
        {participants.length === 0 ? (
          <p className="field-hint">
            Record who sent or received this message (name, role, and email or phone).
          </p>
        ) : (
          <div className="comm-participants-list">
            {participants.map((participant, index) => (
              <div className="comm-participant-row" key={index}>
                <div className="comm-participant-header">
                  <strong>Participant {index + 1}</strong>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() =>
                      onChange({
                        ...values,
                        participants: participants.filter((_, pos) => pos !== index),
                      })
                    }
                  >
                    Remove
                  </button>
                </div>
                <div className="comm-participant-fields">
                  <label>
                    Role
                    <select
                      disabled={disabled}
                      value={scalar(participant.role, "sender")}
                      onChange={(event) =>
                        onChange({
                          ...values,
                          participants: participants.map((item, pos) =>
                            pos === index ? { ...item, role: event.target.value } : item,
                          ),
                        })
                      }
                    >
                      {PARTICIPANT_ROLES.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Name (optional)
                    <input
                      type="text"
                      maxLength={500}
                      disabled={disabled}
                      placeholder="e.g., Alex Rivera"
                      value={scalar(participant.display)}
                      onChange={(event) =>
                        onChange({
                          ...values,
                          participants: participants.map((item, pos) =>
                            pos === index
                              ? { ...item, display: event.target.value || undefined }
                              : item,
                          ),
                        })
                      }
                    />
                  </label>
                  <label>
                    Email or phone (optional)
                    <input
                      type="text"
                      maxLength={500}
                      disabled={disabled}
                      placeholder="e.g., alex@example.com"
                      value={scalar(participant.address)}
                      onChange={(event) =>
                        onChange({
                          ...values,
                          participants: participants.map((item, pos) =>
                            pos === index
                              ? { ...item, address: event.target.value || undefined }
                              : item,
                          ),
                        })
                      }
                    />
                  </label>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="tidy-form-section" aria-label="Origin details">
        <details open={hasAdvanced}>
          <summary>Advanced origin details (optional)</summary>
          <div className="comm-followup-fields">
            <div className="tidy-form-grid">
              <label>
                Origin system (required)
                <input
                  type="text"
                  required
                  maxLength={500}
                  disabled={disabled}
                  value={scalar(values.originSystem, "local_operator")}
                  onChange={(event) => onChange({ ...values, originSystem: event.target.value })}
                />
              </label>
              <label>
                Provider (optional)
                <input
                  type="text"
                  maxLength={500}
                  disabled={disabled}
                  placeholder="e.g., Gmail, Twilio, WhatsApp"
                  value={scalar(values.provider)}
                  onChange={(event) =>
                    onChange({ ...values, provider: event.target.value || undefined })
                  }
                />
              </label>
            </div>
            <div className="tidy-form-grid">
              <label>
                External source ID (optional)
                <input
                  type="text"
                  maxLength={500}
                  disabled={disabled}
                  placeholder="Message-ID or external reference"
                  value={scalar(values.externalSourceId)}
                  onChange={(event) =>
                    onChange({ ...values, externalSourceId: event.target.value || undefined })
                  }
                />
              </label>
              <label>
                Conversation reference (optional)
                <input
                  type="text"
                  maxLength={500}
                  disabled={disabled}
                  placeholder="Thread ID or ticket reference"
                  value={scalar(values.conversationRef)}
                  onChange={(event) =>
                    onChange({ ...values, conversationRef: event.target.value || undefined })
                  }
                />
              </label>
            </div>
          </div>
        </details>
      </section>
    </div>
  );
}
