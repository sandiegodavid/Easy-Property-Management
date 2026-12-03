import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record } from "@epm/contracts/workflows";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatHomeTime } from "../shared/home-time";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { formatDate } from "../shared/presentation";
import { CommandLinks, workflowUrl } from "./command";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { OfficialIdList } from "../shared/official-identification";
import { MapsAddressLink } from "../shared/maps-address-link";

type Schemas = components["schemas"];
type Person = Schemas["app__modules__parties__api__router__PartyResponse"];
type Contact = Schemas["app__modules__parties__api__router__ContactResponse"];

function contactName(contact: Contact) {
  return contact.methodKind === "mailing_address"
    ? "Mailing address"
    : contact.methodKind === "email"
      ? "Email"
      : "Phone";
}

export function ContactValue({
  contact,
  linkContact = false,
}: {
  contact: Contact;
  linkContact?: boolean;
}) {
  let value = contact.displayValue;
  let href: string | undefined;
  if (linkContact && contact.methodKind === "phone") {
    value = value.replace(/\s*(?:x|ext\.?|extension|#)\s*[0-9]{1,6}\s*$/i, "");
    const number = value.replace(/[^+0-9]/g, "");
    href = `tel:${number}${contact.extension ? `;ext=${contact.extension}` : ""}`;
  } else if (linkContact && contact.methodKind === "email") {
    href = `mailto:${encodeURIComponent(value).replace("%40", "@")}`;
  }
  const display = contact.extension ? `${value} ext. ${contact.extension}` : value;
  return (
    <div className="person-contact-value">
      <div className="person-contact-label">
        <strong>{contactName(contact)}</strong>
        {contact.label && <span>{contact.label}</span>}
        {contact.status === "active" && contact.isPrimary && (
          <span className="person-contact-primary">Primary</span>
        )}
      </div>
      <p>
        {linkContact && contact.methodKind === "mailing_address" ? (
          <MapsAddressLink address={display} />
        ) : href ? (
          <a href={href}>{display}</a>
        ) : (
          display
        )}
      </p>
      {contact.archivedAt && <small>Archived {formatHomeTime(contact.archivedAt)}</small>}
    </div>
  );
}

function ContactRow({
  contact,
  partyId,
  partyRevision,
  archivedParty,
  linkContact = false,
}: {
  contact: Contact;
  partyId: string;
  partyRevision: number;
  archivedParty: boolean;
  linkContact?: boolean;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const makePrimary = useMutation({
    mutationFn: async () =>
      readResult(
        await api.PATCH("/api/parties/{party_id}/contact-methods/{method_id}", {
          params: { path: { party_id: partyId, method_id: contact.id } },
          body: {
            methodKind: contact.methodKind,
            value: contact.displayValue,
            extension: contact.extension ?? null,
            label: contact.label ?? null,
            isPrimary: true,
            expectedRevision: partyRevision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: scope.key("identity-record", partyId) });
      await queryClient.invalidateQueries({ queryKey: scope.key("owner-identity", partyId) });
      await queryClient.invalidateQueries({ queryKey: scope.key("tenant-record", partyId) });
    },
  });
  return (
    <li className="person-contact-row">
      <ContactValue contact={contact} linkContact={linkContact} />
      {!archivedParty && (
        <div className="person-contact-actions">
          <CommandLinks
            target={partyId}
            child={contact.id}
            asButtons
            collapsible={false}
            keys={
              contact.status === "active"
                ? ["party.contact.update", "party.contact.archive"]
                : ["party.contact.restore"]
            }
            title={`Actions for ${contact.label || contactName(contact)}`}
            labels={{
              "party.contact.update": "Edit",
              "party.contact.archive": "Remove",
              "party.contact.restore": "Restore",
            }}
          />
          {scope.canWrite && contact.status === "active" && !contact.isPrimary && (
            <button
              type="button"
              disabled={makePrimary.isPending}
              onClick={() => makePrimary.mutate()}
            >
              {makePrimary.isPending ? "Updating…" : "Make primary"}
            </button>
          )}
          {makePrimary.error && <p role="alert">{makePrimary.error.message}</p>}
        </div>
      )}
    </li>
  );
}

export function ContactList({
  party,
  allowAdd = false,
  allowEditName = false,
  linkContacts = false,
}: {
  party: Person;
  allowAdd?: boolean;
  allowEditName?: boolean;
  linkContacts?: boolean;
}) {
  const active = party.contactMethods?.filter((contact) => contact.status === "active") ?? [];
  const archived = party.contactMethods?.filter((contact) => contact.status === "archived") ?? [];
  return (
    <section className="person-detail-panel" aria-label="Contact details">
      <header className="person-detail-section-heading">
        <h3>Contact details</h3>
        {(allowAdd || allowEditName) && !party.archivedAt && (
          <CommandLinks
            target={party.id}
            keys={[
              ...(allowAdd ? ["party.contact.add"] : []),
              ...(allowEditName ? ["party.patch"] : []),
            ]}
            labels={{
              "party.contact.add": "Add contact details",
              "party.patch": "Edit name and identity",
            }}
            title="Contact record actions"
            asButtons
            collapsible={false}
          />
        )}
      </header>
      {active.length ? (
        <ul className="person-contact-list">
          {active.map((contact) => (
            <ContactRow
              key={contact.id}
              contact={contact}
              partyId={party.id}
              partyRevision={party.revision}
              archivedParty={!!party.archivedAt}
              linkContact={linkContacts}
            />
          ))}
        </ul>
      ) : (
        <p className="person-detail-empty">No active contact details recorded.</p>
      )}
      {archived.length > 0 && (
        <details className="person-archived-contacts">
          <summary>Archived contacts ({archived.length})</summary>
          <ul className="person-contact-list">
            {archived.map((contact) => (
              <ContactRow
                key={contact.id}
                contact={contact}
                partyId={party.id}
                partyRevision={party.revision}
                archivedParty={!!party.archivedAt}
              />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function IdentityDetail({
  party,
  tenant,
  tenantLoading,
  tenantError,
}: {
  party: Person;
  tenant: Schemas["TenantResponse"] | null | undefined;
  tenantLoading: boolean;
  tenantError?: string;
}) {
  const { scope } = useWorkspace();
  const location = useLocation();
  const tenantPage = location.pathname === "/tenants";
  const isTenant = Boolean(tenant || party.activeRoles?.includes("tenant"));
  const tenantLeases = useQuery({
    queryKey: scope.key("tenant-leases", party.id),
    enabled: isTenant,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/directory", {
          signal,
          params: { query: { tenantPartyId: party.id, limit: 25 } },
        }),
      ),
  });
  const leases = tenantLeases.data?.items ?? [];
  const state = record(location.state);
  const fallbackBack = tenantPage
    ? "/tenants"
    : party.activeRoles?.includes("tenant")
      ? "/tenants"
      : party.activeRoles?.includes("client_owner")
        ? "/owners"
        : party.activeRoles?.includes("provider")
          ? "/providers"
          : "/tenants";
  const back =
    typeof state.returnTo === "string" &&
    state.returnTo.startsWith("/") &&
    !state.returnTo.startsWith("//")
      ? state.returnTo
      : fallbackBack;
  const roles = { client_owner: "Owner", tenant: "Tenant", provider: "Provider" };
  const partyType = party.partyKind === "individual" ? "Person" : "Organization";
  const archived = tenantPage && tenant ? tenant.profile.archivedAt : party.archivedAt;
  const badgeClass = tenantPage ? "record-pill" : undefined;
  const preferred = party.contactMethods?.find(
    (contact) => contact.id === tenant?.profile.preferredContactMethodId,
  );
  return (
    <section className="person-detail" aria-label="Person or organization details">
      <ParentBackLink to={back} />
      <header className="person-detail-heading">
        <div className={tenantPage ? "record-title-line" : undefined}>
          {!tenantPage && <p className="person-detail-kind">{partyType}</p>}
          <h2>{party.displayName}</h2>
          <div className={tenantPage ? "record-badges" : "person-detail-badges"}>
            {tenantPage && <span className="record-pill">{partyType}</span>}
            {(!tenantPage || tenant) && (
              <span className={badgeClass}>{archived ? "Archived" : "Active"}</span>
            )}
            {party.activeRoles
              ?.filter((role) => !tenantPage || role !== "tenant")
              .map((role) => (
                <span className={badgeClass} key={role}>
                  {roles[role]}
                </span>
              ))}
          </div>
        </div>
        <div className="lease-detail-actions">
          <CommandLinks
            target={party.id}
            keys={[
              ...(party.archivedAt ? ["party.restore"] : ["party.patch"]),
              ...(tenant ? [tenant.profile.archivedAt ? "tenant.restore" : "tenant.archive"] : []),
            ]}
            labels={{
              "party.patch": "Edit name and identity",
              "party.contact.add": "Add contact details",
              "party.restore": "Restore person or organization",
              "tenant.archive": "Archive tenant",
              "tenant.restore": "Restore tenant",
            }}
            title="Contact record actions"
            asButtons
            collapsible={false}
          />
          {isTenant && !archived && scope.canWrite && (
            <>
              <Link
                className="button-link"
                to={`/conversations?workflow=communication.create&entityType=party&entityId=${party.id}&participantId=${party.id}`}
              >
                Record conversation
              </Link>
              <Link
                className="button-link"
                to={`/tasks?workflow=task.create&relatedEntityType=party&relatedEntityId=${party.id}`}
              >
                Add task
              </Link>
            </>
          )}
        </div>
      </header>
      <ContactList party={party} allowAdd linkContacts={tenantPage} />
      {isTenant && (
        <section className="person-detail-panel" aria-label="Properties and leases">
          <header className="person-detail-section-heading">
            <h3>Properties &amp; leases</h3>
            {!archived && scope.canWrite && (
              <Link className="button-link" to="/leasing?workflow=lease.create">
                Start lease draft
              </Link>
            )}
          </header>
          {tenantLeases.isPending ? (
            <p role="status">Loading properties and leases…</p>
          ) : tenantLeases.error ? (
            <p role="alert">Could not load properties and leases: {tenantLeases.error.message}</p>
          ) : leases.length === 0 ? (
            <p className="person-detail-intro">No leases recorded for this tenant.</p>
          ) : (
            <ul className="tenant-property-list">
              {leases.map((lease) => (
                <li key={lease.id} className="tenant-property-card">
                  <div className="tenant-property-card-header">
                    <div className="tenant-property-card-title">
                      {lease.propertyId && lease.propertyName ? (
                        <Link to={`/properties/${lease.propertyId}/overview`}>
                          {lease.propertyName}
                        </Link>
                      ) : (
                        <strong>{lease.propertyName ?? "Property"}</strong>
                      )}
                      {lease.rentalName && (
                        <span className="tenant-property-card-unit">{lease.rentalName}</span>
                      )}
                    </div>
                    <div className="property-lease-badges">
                      <span className="record-pill">{leaseStatusLabel(lease.status)}</span>
                      <span className="record-pill">
                        {lease.leaseKind === "commercial" ? "Commercial" : "Residential"}
                      </span>
                    </div>
                  </div>
                  <div className="tenant-property-card-footer">
                    <p>
                      Contract: {formatDate(lease.contractStartsOn)} through{" "}
                      {lease.contractEndsOn
                        ? formatDate(leaseLastCoveredOn(lease.contractEndsOn)!)
                        : "ongoing"}
                    </p>
                    <Link to={`/leases/${lease.id}`}>View lease</Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {tenantLeases.data?.nextCursor && (
            <p>
              <Link to={`/leasing?tenantPartyId=${party.id}`}>
                View all {tenantLeases.data.matchingTotal} leases
              </Link>
            </p>
          )}
        </section>
      )}
      {tenantLoading && <p role="status">Loading tenant preferences…</p>}
      {tenantError && <p role="alert">{tenantError}</p>}
      {tenant && (
        <section className="person-detail-panel" aria-label="Official identification">
          <header className="person-detail-section-heading">
            <h3>Official identification</h3>
            {!tenant.profile.archivedAt && (
              <CommandLinks
                target={party.id}
                keys={["tenant.profile.patch"]}
                labels={{
                  "tenant.profile.patch": tenant.profile.officialIds.length
                    ? "Edit official IDs"
                    : "Add official ID",
                }}
                title={tenant.profile.officialIds.length ? "Edit official IDs" : "Add official ID"}
                asButtons
                collapsible={false}
              />
            )}
          </header>
          {tenant.profile.officialIds.length ? (
            <OfficialIdList items={tenant.profile.officialIds} />
          ) : (
            <p>
              No official ID recorded. You can save this profile, but cannot record a signed lease
              yet.
            </p>
          )}
        </section>
      )}
      {tenant && (
        <section className="person-detail-panel" aria-label="Tenant preferences">
          <header className="person-detail-section-heading">
            <h3>Tenant preferences</h3>
            {!tenant.profile.archivedAt && (
              <CommandLinks
                target={party.id}
                keys={["tenant.profile.patch"]}
                labels={{ "tenant.profile.patch": "Edit tenant preferences" }}
                title="Edit tenant preferences"
                asButtons
                collapsible={false}
              />
            )}
          </header>
          <dl className="person-detail-facts">
            <div>
              <dt>Preferred contact</dt>
              <dd>
                {preferred
                  ? `${contactName(preferred)} · ${preferred.displayValue}`
                  : "Not selected"}
              </dd>
            </div>
            <div>
              <dt>Contact permission</dt>
              <dd>{tenant.profile.doNotContact ? "Do not contact" : "Contact allowed"}</dd>
            </div>
            {!tenantPage && (
              <div>
                <dt>Tenant role</dt>
                <dd>{tenant.profile.archivedAt ? "Archived" : "Active"}</dd>
              </div>
            )}
          </dl>
          {tenant.profile.notes && <p className="person-detail-notes">{tenant.profile.notes}</p>}
        </section>
      )}
      {!party.archivedAt && !tenantPage && (
        <>
          {scope.canWrite &&
            (!party.activeRoles?.includes("tenant") ||
              !party.activeRoles?.includes("provider") ||
              !party.activeRoles?.includes("client_owner")) && (
              <section className="person-detail-panel" aria-label="Add roles">
                <h3>Add roles</h3>
                {(!party.activeRoles?.includes("tenant") ||
                  !party.activeRoles?.includes("provider")) && (
                  <div className="person-role-actions">
                    {!party.activeRoles?.includes("tenant") && (
                      <Link className="button-link" to={workflowUrl("tenant.designate", party.id)}>
                        Add tenant role
                      </Link>
                    )}
                    {!party.activeRoles?.includes("provider") && (
                      <Link
                        className="button-link"
                        to={workflowUrl("provider.designate", party.id)}
                      >
                        Add provider role
                      </Link>
                    )}
                  </div>
                )}
                {!party.activeRoles?.includes("client_owner") && (
                  <p className="field-hint">
                    To add as a property owner, assign an ownership share from{" "}
                    <Link to="/properties">Properties</Link>.
                  </p>
                )}
              </section>
            )}
          <section className="person-detail-more">
            <CommandLinks
              target={party.id}
              keys={["party.archive"]}
              title="More actions"
              labels={{
                "party.archive": "Archive person or organization",
              }}
            />
          </section>
        </>
      )}
    </section>
  );
}
