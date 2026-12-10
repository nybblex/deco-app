import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "@/app/App";
import es from "@/locales/es.json";

/** Renderiza la app entera (router + query) en `path` (sin /console). */
export function renderApp(path: string) {
  const history = createMemoryHistory({ initialEntries: [`/console${path}`] });
  const user = userEvent.setup();
  const utils = render(<App history={history} />);
  /** Ruta actual de la app (sin /console), con la query. */
  const location = () => {
    const { pathname, search } = history.location;
    return `${pathname.replace(/^\/console/, "") || "/"}${search}`;
  };
  return { ...utils, history, user, location };
}

/** Texto en español del catálogo (así los tests no repiten los textos). */
export function tr(key: keyof typeof es, params: Record<string, string> = {}) {
  return Object.entries(params).reduce((s, [k, v]) => s.replaceAll(`{{${k}}}`, v), es[key]);
}

export { screen };
