import { ImageIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * Foto cuadrada de tamaño fijo (sin saltos de layout), con carga diferida. Sin foto: un
 * placeholder con los colores del theme.
 */
export function Thumb({
  url,
  alt,
  className,
  iconClassName,
}: {
  url?: string | null;
  alt: string;
  className?: string;
  iconClassName?: string;
}) {
  return (
    <div className={cn("relative aspect-square overflow-hidden bg-muted", className)}>
      {url ? (
        <img
          src={url}
          alt={alt}
          loading="lazy"
          decoding="async"
          width={320}
          height={320}
          className="absolute inset-0 size-full object-cover"
        />
      ) : (
        <div
          aria-hidden
          className="absolute inset-0 flex items-center justify-center bg-linear-to-br from-muted to-accent"
        >
          <ImageIcon className={cn("size-8 text-muted-foreground opacity-60", iconClassName)} />
        </div>
      )}
    </div>
  );
}
