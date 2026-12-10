/** Mismas validaciones que el backend (service.validate_email / validate_name). */
export const isEmail = (value: string) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value.trim());
export const isNonEmpty = (value: string) => value.trim().length > 0;
