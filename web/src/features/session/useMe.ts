import { useQuery } from "@tanstack/react-query";

import type { Me } from "@/api/client";
import { meQuery } from "@/api/queries";

/** Sesión en pantallas con sesión (la ruta `app` ya la cargó en beforeLoad). */
export function useMe(): Me {
  const { data } = useQuery(meQuery);
  if (!data) throw new Error("useMe() fuera de una ruta con sesión");
  return data;
}
