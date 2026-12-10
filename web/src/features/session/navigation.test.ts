import type { Me } from "@/api/client";
import { tenantPath } from "@/features/tenants/sections";

import { appPath, destinationAfterLogin, safeRedirect } from "./navigation";

const me = (slugs: string[]): Me => ({
  user: { id: "u", email: "a@x.test", name: "A", locale: "es", platform_role: null },
  tenants: slugs.map((slug) => ({ id: slug, slug, name: slug, access: "owner" })),
});

describe("navegación", () => {
  it("safeRedirect solo acepta rutas internas", () => {
    expect(safeRedirect("/alfa/catalog")).toBe("/alfa/catalog");
    expect(safeRedirect("/console/alfa")).toBe("/alfa");
    for (const bad of ["https://evil.test", "//evil.test", "alfa", "/\\evil", "/login?x=1", undefined, 3]) {
      expect(safeRedirect(bad)).toBeUndefined();
    }
  });

  it("appPath saca la base", () => {
    expect(appPath("/console/alfa", "?x=1")).toBe("/alfa?x=1");
    expect(appPath("/console")).toBe("/");
    expect(appPath("/alfa")).toBe("/alfa");
  });

  it("después del login: redirect > tenant con acceso > inicio", () => {
    expect(destinationAfterLogin(me(["alfa", "beta"]), { redirect: "/beta", tenant: "alfa" })).toBe("/beta");
    expect(destinationAfterLogin(me(["alfa", "beta"]), { tenant: "Beta" })).toBe("/beta");
    expect(destinationAfterLogin(me(["alfa"]), { tenant: "gamma" })).toBe("/");
    expect(destinationAfterLogin(me(["alfa"]), {})).toBe("/");
  });

  it("cambiar de negocio conserva la sección si existe", () => {
    expect(tenantPath("beta", "catalog")).toBe("/beta/catalog");
    expect(tenantPath("beta", "inventada")).toBe("/beta");
    expect(tenantPath("beta")).toBe("/beta");
  });
});
