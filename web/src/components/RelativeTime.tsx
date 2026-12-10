import type { FormatContext } from "@/features/session/useFormat";
import { formatDateTime, formatDateTimeWithZone, formatRelative } from "@/lib/format";

/** "hace 3 días", con la fecha absoluta en el tooltip (title) y en dateTime. */
export function RelativeTime({ value, fmt }: { value: string; fmt: FormatContext }) {
  const absolute = fmt.showZone
    ? formatDateTimeWithZone(value, fmt.locale, fmt.timeZone)
    : formatDateTime(value, fmt.locale, fmt.timeZone);
  return (
    <time dateTime={value} title={absolute}>
      {formatRelative(value, fmt.locale)}
    </time>
  );
}
