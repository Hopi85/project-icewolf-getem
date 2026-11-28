import { TvIcon } from "lucide-react";
import { useState } from "react";
import { useInView, useThumb } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Props = { src?: string | null; page?: string | null; className?: string };

/** Picture of a show, episode or download: direct image, otherwise the page's preview image. */
export function Thumb({ src, page, className }: Props) {
  const [ref, visible] = useInView<HTMLDivElement>();
  const thumb = useThumb(src ? null : page, visible);
  const [broken, setBroken] = useState(false);
  const image = src || thumb.data;
  const settled = !src && (!page || thumb.isSuccess || thumb.isError);
  return (
    <div ref={ref} className={cn("relative overflow-hidden bg-s1", className)}>
      {image && !broken ? (
        <img
          src={image}
          alt=""
          loading="lazy"
          decoding="async"
          onError={() => setBroken(true)}
          className="size-full object-cover"
        />
      ) : (
        (broken || settled) && (
          <TvIcon className="absolute inset-0 m-auto size-6 text-faint" strokeWidth={1.8} aria-hidden />
        )
      )}
    </div>
  );
}
