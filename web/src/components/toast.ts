import { createContext, useContext } from "react";

export type ToastVariant = "success" | "danger";
export type ToastFn = (message: string, variant?: ToastVariant) => void;

export const ToastContext = createContext<ToastFn>(() => {});

/** `toast("Se actualizaron 4 elementos")`: aviso breve arriba (ver ToastProvider). */
export const useToast = () => useContext(ToastContext);
