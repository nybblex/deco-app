import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";

import { isApiError, UI_ERROR_CODES } from "@/api/client";
import { meKey } from "@/api/queries";

/**
 * QueryClient de la app. Si cualquier query o mutación responde `auth.not_authenticated`
 * (sesión vencida o revocada), se limpia la sesión y se llama a `onUnauthenticated` (el router
 * manda al login con vuelta a la ruta actual).
 */
export function createQueryClient(onUnauthenticated: () => void = () => {}) {
  const handle = (error: unknown) => {
    if (isApiError(error, UI_ERROR_CODES.notAuthenticated)) {
      client.setQueryData(meKey, null);
      onUnauthenticated();
    }
  };
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({ onError: handle }),
    mutationCache: new MutationCache({ onError: handle }),
    defaultOptions: {
      queries: {
        retry: (count, error) => !isApiError(error) && count < 2,
        refetchOnWindowFocus: false,
      },
    },
  });
  return client;
}
