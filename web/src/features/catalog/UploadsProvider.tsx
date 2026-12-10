import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { catalogKeys, completeImageUpload, deleteImage, invalidateCatalog, requestImageUpload } from "./api";
import { UploadStore, xhrPut, type UploadDeps } from "./uploads";
import { UploadsContext } from "./uploadsContext";

/** Store de subidas del catálogo (uno por console: las subidas siguen al cambiar de pantalla). */
export function UploadsProvider({ children, deps }: { children: ReactNode; deps?: Partial<UploadDeps> }) {
  const qc = useQueryClient();
  const [store] = useState(
    () =>
      new UploadStore({
        request: (o, body) => requestImageUpload(o.slug, o.kind, o.id, body),
        put: xhrPut,
        complete: (o, imageId) => completeImageUpload(o.slug, o.kind, o.id, imageId),
        discard: (o, imageId) => deleteImage(o.slug, o.kind, o.id, imageId),
        onDone: (o) => {
          void qc.invalidateQueries({ queryKey: catalogKeys.images(o.slug, o.kind, o.id) });
          void invalidateCatalog(qc, o.slug, [o.kind]);
        },
        preview: (file) =>
          typeof URL.createObjectURL === "function" ? URL.createObjectURL(file) : undefined,
        revoke: (url) => URL.revokeObjectURL?.(url),
        ...deps,
      }),
  );
  return <UploadsContext.Provider value={store}>{children}</UploadsContext.Provider>;
}
