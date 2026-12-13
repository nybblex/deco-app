import { readFileSync } from "node:fs";

import { STATE_FILE } from "./global-setup";

interface Person {
  email: string;
  name: string;
}

export interface E2EState {
  run: string;
  password: string;
  superadmin: Person;
  admin: Person;
  owner: Person;
  seller: Person;
  logistics: Person;
  deltaOwner: Person;
  tenants: { slug: string; name: string }[];
  delta: { slug: string; name: string };
}

export const state = (): E2EState => JSON.parse(readFileSync(STATE_FILE, "utf8")) as E2EState;

const catalog = (locale: "es" | "en"): Record<string, string> =>
  JSON.parse(readFileSync(new URL(`../src/locales/${locale}.json`, import.meta.url), "utf8")) as Record<
    string,
    string
  >;

/** Textos de los catálogos de la console (los tests no repiten los textos). */
export const es = catalog("es");
export const en = catalog("en");
