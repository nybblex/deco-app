import { Outlet } from "@tanstack/react-router";

import { UploadsProvider } from "./UploadsProvider";

/** Layout de /catalog: el store de subidas vive acá (las fotos siguen subiendo al cambiar de pantalla). */
export function CatalogLayout() {
  return (
    <UploadsProvider>
      <Outlet />
    </UploadsProvider>
  );
}
