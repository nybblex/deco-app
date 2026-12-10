/** Mismo mínimo que el backend (PASSWORD_MIN_LENGTH). */
export const MIN_PASSWORD = 12;

/** Error de validación de contraseña nueva + confirmación (clave i18n), o null. */
export function newPasswordError(password: string, confirm: string): string | null {
  if (password.length < MIN_PASSWORD) return "password.too_short";
  if (password !== confirm) return "password.mismatch";
  return null;
}
