import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { RouterProvider, type RouterHistory } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { meQuery } from "@/api/queries";
import { ToastProvider } from "@/components/Toaster";
import { setLocale } from "@/i18n";
import { appPath } from "@/features/session/navigation";

import { createQueryClient } from "./query-client";
import { createAppRouter, type AppRouter } from "./router";

/** Con sesión, la UI va en el idioma del usuario (`/me`); sin sesión queda el del navegador. */
function LocaleSync() {
  const { data: me } = useQuery(meQuery);
  useEffect(() => {
    if (me) setLocale(me.user.locale);
  }, [me]);
  return null;
}

function createApp(history?: RouterHistory) {
  const ref: { router?: AppRouter } = {};
  const queryClient = createQueryClient(() => {
    // Sesión vencida en cualquier pantalla → login, con vuelta a la ruta actual.
    const router = ref.router;
    if (!router) return;
    const { pathname, searchStr } = router.state.location;
    const current = appPath(pathname, searchStr);
    if (current.startsWith("/login")) return;
    void router.navigate({ to: "/login", search: { redirect: current } });
  });
  const router = createAppRouter(queryClient, history);
  ref.router = router;
  return { queryClient, router };
}

export function App({ history }: { history?: RouterHistory }) {
  const [{ queryClient, router }] = useState(() => createApp(history));
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <LocaleSync />
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>
  );
}
