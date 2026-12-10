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

export default async function globalSetup() {
  const run = Date.now().toString(36);
  const superadmin = { email: `e2e-super-${run}@deco.test`, name: `Super ${run}` };
  const owner = { email: `e2e-owner-${run}@deco.test`, name: `Owner ${run}` };
  const tenants = [
    { slug: `e2e-alfa-${run}`, name: `Alfa ${run}` },
    { slug: `e2e-beta-${run}`, name: `Beta ${run}` },
  ];

  cli(
    ["create-platform-user", "--email", superadmin.email, "--name", superadmin.name, "--role", "superadmin"],
    `${PASSWORD}\n${PASSWORD}\n`,
  );
  const tokenA = inviteToken(
    cli([
      "create-tenant",
      "--slug",
      tenants[0]!.slug,
      "--name",
      tenants[0]!.name,
      "--owner-email",
      owner.email,
      "--owner-name",
      owner.name,
    ]),
  );
  cli([
    "create-tenant",
    "--slug",
    tenants[1]!.slug,
    "--name",
    tenants[1]!.name,
    "--owner-email",
    `e2e-owner-b-${run}@deco.test`,
    "--owner-name",
    "Owner B",
  ]);

  const r = await fetch(`${API}/api/auth/invitations/${tokenA}/accept`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: PASSWORD }),
  });
  if (!r.ok) throw new Error(`aceptar la invitación del owner: ${r.status} ${await r.text()}`);

  writeFileSync(STATE_FILE, JSON.stringify({ password: PASSWORD, superadmin, owner, tenants }, null, 2));
}
