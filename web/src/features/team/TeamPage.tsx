import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { MailPlus, RotateCw, Trash2, UserPlus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { Member, PendingInvitation } from "@/api/client";
import { membersQuery, resendInvitation, revokeInvitation, tenantQuery, updateMember } from "@/api/queries";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorMessage } from "@/components/ErrorMessage";
import { OneTimeLinkDialog, type OneTimeLink } from "@/components/OneTimeLinkDialog";
import { Pagination } from "@/components/Pagination";
import { EmptyState, ListSkeleton, QueryError } from "@/components/QueryState";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { useTenantFormat } from "@/features/session/useFormat";
import { formatDateTime } from "@/lib/format";
import { assignableRoles, canHandleInvitation, canManage, invitableRoles } from "@/lib/permissions";

import { InviteDialog } from "./InviteDialog";

const PAGE = 50;

/** /console/{slug}/team (MANAGE): miembros e invitaciones pendientes. */
export function TeamPage() {
  const { t } = useTranslation();
  const { slug } = useParams({ from: "/app/$slug/team" });
  const tenant = useQuery(tenantQuery(slug));
  const [offset, setOffset] = useState(0);
  const members = useQuery({
    ...membersQuery(slug, { limit: PAGE, offset }),
    enabled: canManage(tenant.data?.role),
  });
  const fmt = useTenantFormat(tenant.data);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [link, setLink] = useState<OneTimeLink | null>(null);
  const role = tenant.data?.role;

  if (!tenant.data) return null;
  if (!canManage(role)) return <NoAccess />;
  const roles = invitableRoles(role);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-semibold">{t("team.title")}</h1>
        <Button onClick={() => setInviteOpen(true)}>
          <UserPlus aria-hidden />
          {t("team.invite")}
        </Button>
      </div>

      {members.isPending ? (
        <ListSkeleton />
      ) : members.isError ? (
        <QueryError error={members.error} onRetry={() => void members.refetch()} />
      ) : (
        <>
          <section aria-labelledby="members-title" className="flex flex-col gap-2">
            <h2 id="members-title" className="text-xl font-semibold">
              {t("team.members")}
            </h2>
            {members.data.items.length === 0 ? (
              <EmptyState>{t("team.no_members")}</EmptyState>
            ) : (
              <ul className="flex flex-col gap-2">
                {members.data.items.map((m) => (
                  <MemberRow key={m.membership_id} slug={slug} member={m} actorRole={role} />
                ))}
              </ul>
            )}
            <Pagination total={members.data.total} limit={PAGE} offset={offset} onOffset={setOffset} />
          </section>

          <section aria-labelledby="invitations-title" className="flex flex-col gap-2">
            <h2 id="invitations-title" className="text-xl font-semibold">
              {t("team.invitations")}
            </h2>
            {members.data.invitations.length === 0 ? (
              <EmptyState>{t("team.no_invitations")}</EmptyState>
            ) : (
              <ul className="flex flex-col gap-2">
                {members.data.invitations.map((inv) => (
                  <InvitationRow
                    key={inv.id}
                    slug={slug}
                    invitation={inv}
                    actorRole={role}
                    expires={formatDateTime(inv.expires_at, fmt.locale, fmt.timeZone)}
                    onLink={setLink}
                  />
                ))}
              </ul>
            )}
          </section>
        </>
      )}

      <InviteDialog
        key={roles.join()}
        slug={slug}
        roles={roles}
        open={inviteOpen}
        onOpenChange={setInviteOpen}
        onCreated={setLink}
      />
      <OneTimeLinkDialog
        value={link}
        onClose={() => setLink(null)}
        formatExpiry={(iso) => formatDateTime(iso, fmt.locale, fmt.timeZone)}
      />
    </div>
  );
}

function NoAccess() {
  const { t } = useTranslation();
  return (
    <Card className="mx-auto max-w-3xl">
      <CardHeader>
        <CardTitle>{t("errors.no_access_title")}</CardTitle>
      </CardHeader>
      <CardContent className="text-muted-foreground">{t("errors.no_access")}</CardContent>
    </Card>
  );
}

function statusBadge(status: string, t: (k: string) => string) {
  const variant = status === "active" ? "success" : status === "disabled" ? "danger" : "neutral";
  return <Badge variant={variant}>{t(`status.${status}`)}</Badge>;
}

function MemberRow({ slug, member, actorRole }: { slug: string; member: Member; actorRole?: string }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const roles = assignableRoles(actorRole, member);
  const mutation = useMutation({
    mutationFn: (body: { role?: string; status?: string }) => updateMember(slug, member.membership_id, body),
    onSuccess: async () => {
      setConfirm(false);
      await queryClient.invalidateQueries({ queryKey: ["tenant", slug, "members"] });
    },
  });
  const disable = member.status === "active";

  return (
    <li className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-3 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate font-medium">{member.name}</span>
          {statusBadge(member.status, t)}
        </div>
        <div className="truncate text-sm text-muted-foreground">{member.email}</div>
      </div>
      {member.role === "broker" ? (
        <div className="flex flex-col items-start gap-1 sm:items-end">
          <Badge variant="accent">{t("roles.broker")}</Badge>
          <span className="text-xs text-muted-foreground">{t("team.broker_managed")}</span>
        </div>
      ) : roles.length ? (
        <div className="flex items-center gap-2">
          <Select
            aria-label={t("team.role_of", { name: member.name })}
            value={member.role}
            disabled={mutation.isPending}
            onChange={(e) => mutation.mutate({ role: e.target.value })}
            className="w-40"
          >
            {roles.map((r) => (
              <option key={r} value={r}>
                {t(`roles.${r}`)}
              </option>
            ))}
          </Select>
          <Button variant="outline" size="sm" onClick={() => setConfirm(true)}>
            {disable ? t("team.disable") : t("team.enable")}
          </Button>
        </div>
      ) : (
        <span className="text-sm">{t(`roles.${member.role}`)}</span>
      )}
      {mutation.isError && !confirm ? (
        <div className="sm:basis-full">
          <ErrorMessage error={mutation.error} />
        </div>
      ) : null}
      <ConfirmDialog
        open={confirm}
        onOpenChange={(v) => {
          setConfirm(v);
          if (!v) mutation.reset();
        }}
        title={
          disable
            ? t("team.disable_title", { name: member.name })
            : t("team.enable_title", { name: member.name })
        }
        description={disable ? t("team.disable_description") : t("team.enable_description")}
        confirmLabel={disable ? t("team.disable") : t("team.enable")}
        danger={disable}
        pending={mutation.isPending}
        error={mutation.error}
        onConfirm={() => mutation.mutate({ status: disable ? "disabled" : "active" })}
      />
    </li>
  );
}

function InvitationRow({
  slug,
  invitation,
  actorRole,
  expires,
  onLink,
}: {
  slug: string;
  invitation: PendingInvitation;
  actorRole?: string;
  expires: string;
  onLink: (link: OneTimeLink) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const allowed = canHandleInvitation(actorRole, invitation.role);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["tenant", slug, "members"] });
  const resend = useMutation({
    mutationFn: () => resendInvitation(slug, invitation.id),
    onSuccess: async (data) => {
      await refresh();
      onLink({
        kind: "invitation",
        link: data.link,
        expiresAt: data.invitation.expires_at,
        recipient: data.invitation.email,
      });
    },
  });
  const revoke = useMutation({
    mutationFn: () => revokeInvitation(slug, invitation.id),
    onSuccess: async () => {
      setConfirm(false);
      await refresh();
    },
  });

  return (
    <li className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-3 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <MailPlus className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          <span className="truncate font-medium">{invitation.email}</span>
          <Badge>{t(`roles.${invitation.role}`)}</Badge>
        </div>
        <div className="text-sm text-muted-foreground">{t("team.expires", { date: expires })}</div>
      </div>
      {allowed ? (
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => resend.mutate()} disabled={resend.isPending}>
            <RotateCw aria-hidden />
            {t("team.resend")}
          </Button>
          <Button variant="outline" size="sm" onClick={() => setConfirm(true)}>
            <Trash2 aria-hidden />
            {t("team.revoke")}
          </Button>
        </div>
      ) : null}
      {resend.isError ? (
        <div className="sm:basis-full">
          <ErrorMessage error={resend.error} />
        </div>
      ) : null}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={t("team.revoke_title", { email: invitation.email })}
        description={t("team.revoke_description")}
        confirmLabel={t("team.revoke")}
        danger
        pending={revoke.isPending}
        error={revoke.error}
        onConfirm={() => revoke.mutate()}
      />
    </li>
  );
}
