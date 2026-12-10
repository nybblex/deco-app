import { createContext, useContext, useSyncExternalStore } from "react";

import type { Upload, UploadStore } from "./uploads";

export const UploadsContext = createContext<UploadStore | null>(null);

export function useUploadStore(): UploadStore {
  const store = useContext(UploadsContext);
  if (!store) throw new Error("useUploadStore fuera de UploadsProvider");
  return store;
}

/** Subidas de un elemento o pack (o de un borrador sin guardar). */
export function useUploads(key: string): Upload[] {
  const store = useUploadStore();
  return useSyncExternalStore(store.subscribe, () => store.list(key));
}
