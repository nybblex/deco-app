/**
 * Datos del e2e, nuevos en cada corrida (sufijo único):
 * - un superadmin creado con la CLI (`python -m app.cli create-platform-user`, como en un droplet);
 * - dos negocios creados con la CLI (`create-tenant`);
 * - el owner del primero acepta su invitación por la API (queda con un solo negocio).
 * Se guardan en e2e/.state.json para los tests.
 */
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const STATE_FILE = fileURLToPath(new URL("./.state.json", import.meta.url));
const COMPOSE_FILE = fileURLToPath(new URL("../../compose.dev.yml", import.meta.url));
const API = `http://localhost:${process.env.DECO_API_PORT ?? "8000"}`;
const PASSWORD = "e2e-clave-segura-123";

function cli(args: string[], input?: string): string {
  return execFileSync(
    "docker",
    [
      "compose",
      "-f",
      COMPOSE_FILE,
      "run",
      "--rm",
      "--no-deps",
      "-T",
      "api",
      "python",
      "-m",
      "app.cli",
      ...args,
    ],
    { input, encoding: "utf8", stdio: ["pipe", "pipe", "pipe"] },
  );
}

const inviteToken = (out: string) => {
  const m = out.match(/\/console\/invite\/([A-Za-z0-9_-]+)/);
  if (!m?.[1]) throw new Error(`create-tenant no imprimió el link:\n${out}`);
  return m[1];
};

async function accept(token: string) {
  const r = await fetch(`${API}/api/auth/invitations/${token}/accept`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: PASSWORD }),
  });
  if (!r.ok) throw new Error(`aceptar la invitación: ${r.status} ${await r.text()}`);
}

function createTenant(slug: string, name: string, ownerEmail: string, ownerName: string): string {
  return inviteToken(
    cli([
      "create-tenant",
      "--slug",
      slug,
      "--name",
      name,
      "--owner-email",
      ownerEmail,
      "--owner-name",
      ownerName,
    ]),
  );
}

export default async function globalSetup() {
  const run = Date.now().toString(36);
  const superadmin = { email: `e2e-super-${run}@deco.test`, name: `Super ${run}` };
  const admin = { email: `e2e-admin-${run}@deco.test`, name: `Admin ${run}` };
  const owner = { email: `e2e-owner-${run}@deco.test`, name: `Owner ${run}` };
  // delta: negocio aparte con su owner, para suspender/reactivar sin tocar los demás.
  const deltaOwner = { email: `e2e-owner-d-${run}@deco.test`, name: `Owner D ${run}` };
  const tenants = [
    { slug: `e2e-alfa-${run}`, name: `Alfa ${run}` },
    { slug: `e2e-beta-${run}`, name: `Beta ${run}` },
    { slug: `e2e-gamma-${run}`, name: `Gamma ${run}` },
  ];
  const delta = { slug: `e2e-delta-${run}`, name: `Delta ${run}` };

  for (const [who, role] of [
    [superadmin, "superadmin"],
    [admin, "admin"],
  ] as const) {
    cli(
      ["create-platform-user", "--email", who.email, "--name", who.name, "--role", role],
      `${PASSWORD}\n${PASSWORD}\n`,
    );
  }
  await accept(createTenant(tenants[0]!.slug, tenants[0]!.name, owner.email, owner.name));
  createTenant(tenants[1]!.slug, tenants[1]!.name, `e2e-owner-b-${run}@deco.test`, "Owner B");
  createTenant(tenants[2]!.slug, tenants[2]!.name, `e2e-owner-g-${run}@deco.test`, "Owner G");
  await accept(createTenant(delta.slug, delta.name, deltaOwner.email, deltaOwner.name));

  writeFileSync(
    STATE_FILE,
    JSON.stringify(
      { run, password: PASSWORD, superadmin, admin, owner, deltaOwner, tenants, delta },
      null,
      2,
    ),
  );
}
