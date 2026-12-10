import { readFileSync } from "node:fs";
import { join } from "node:path";

import { COUNTRY_CODES } from "./countries";
import { formatCurrency, formatLocale } from "./format";
import { assignableRoles, canHandleInvitation, invitableRoles } from "./permissions";
import { slugError, suggestSlug } from "./slug";

describe("formato por región del negocio", () => {
  it("locale = idioma del usuario + país del negocio", () => {
    expect(formatLocale("es", "SV")).toBe("es-SV");
    expect(formatLocale("en", "sv")).toBe("en-SV");
    expect(formatLocale("es", null)).toBe("es");
  });

  it("es-SV y USD: $1,234.50 (y en-SV igual)", () => {
    expect(formatCurrency(1234.5, "USD", formatLocale("es", "SV"))).toBe("$1,234.50");
    expect(formatCurrency(1234.5, "USD", formatLocale("en", "SV"))).toBe("$1,234.50");
  });
});

describe("permisos (espejo del backend)", () => {
  it("roles invitables", () => {
    expect(invitableRoles("owner")).toEqual(["owner", "manager", "seller", "logistics"]);
    expect(invitableRoles("superadmin")).toEqual(["owner", "manager", "seller", "logistics"]);
    expect(invitableRoles("manager")).toEqual(["manager", "seller", "logistics"]);
    expect(invitableRoles("seller")).toEqual([]);
    expect(invitableRoles("logistics")).toEqual([]);
  });

  it("roles asignables y reenviar/revocar", () => {
    expect(assignableRoles("manager", { role: "seller", status: "active" })).toEqual(["seller", "logistics"]);
    expect(assignableRoles("manager", { role: "owner", status: "active" })).toEqual([]);
    expect(assignableRoles("owner", { role: "broker", status: "active" })).toEqual([]);
    expect(assignableRoles("owner", { role: "seller", status: "invited" })).toEqual([]);
    expect(canHandleInvitation("manager", "owner")).toBe(false);
    expect(canHandleInvitation("broker", "owner")).toBe(true);
  });
});

describe("slug", () => {
  it("sugerido desde el nombre y validado como en el backend", () => {
    expect(suggestSlug("Decoraciones Peña & Hijos")).toBe("decoraciones-pena-hijos");
    expect(slugError("deco")).toBeNull();
    expect(slugError("admin")).toBe("slug.reserved");
    expect(slugError("ab")).toBe("slug.invalid");
    expect(slugError("-abc")).toBe("slug.invalid");
  });
});

it("los países son los mismos que en el backend", () => {
  const py = readFileSync(join(process.cwd(), "..", "backend", "app", "core", "countries.py"), "utf8");
  const block = py.slice(py.indexOf("COUNTRY_CODES ="));
  const codes = [...block.matchAll(/"([A-Z]{2})"/g)].map((m) => m[1]);
  expect([...COUNTRY_CODES].sort()).toEqual(codes.sort());
});
