import { useId } from "react";
import { cn } from "@/lib/utils";

type SpotidexMarkProps = {
  className?: string;
  shape?: "squircle" | "circle";
};

export function SpotidexMark({
  className,
  shape = "squircle",
}: SpotidexMarkProps) {
  const id = useId();
  const lightGradId = `${id}-lg-light`;
  const darkGradId = `${id}-lg-dark`;
  const sheenGradId = `${id}-lg-sheen`;

  const outerRadius = shape === "circle" ? 32 : 18;
  const innerRadius = shape === "circle" ? 31 : 17;

  return (
    <svg
      viewBox="0 0 64 64"
      fill="none"
      aria-hidden="true"
      className={cn("size-8 shrink-0", className)}
    >
      <defs>
        <linearGradient
          id={lightGradId}
          x1="12"
          y1="4"
          x2="52"
          y2="62"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor="#1ea050" />
          <stop offset="100%" stopColor="#0f6d34" />
        </linearGradient>
        <linearGradient
          id={darkGradId}
          x1="12"
          y1="4"
          x2="52"
          y2="62"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor="#1b4d2e" />
          <stop offset="100%" stopColor="#0c2616" />
        </linearGradient>
        <linearGradient
          id={sheenGradId}
          x1="32"
          y1="0"
          x2="32"
          y2="34"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor="#ffffff" stopOpacity="0.42" />
          <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
        </linearGradient>
      </defs>

      <rect
        width="64"
        height="64"
        rx={outerRadius}
        fill={`url(#${lightGradId})`}
        className="dark:hidden"
      />
      <rect
        width="64"
        height="64"
        rx={outerRadius}
        fill={`url(#${darkGradId})`}
        className="hidden dark:block"
      />

      {/* Liquid Glass specular lens highlight */}
      <rect
        x="1"
        y="1"
        width="62"
        height="62"
        rx={innerRadius}
        fill={`url(#${sheenGradId})`}
        stroke="#ffffff"
        strokeOpacity="0.34"
        strokeWidth="1.5"
      />

      <path
        d="M18 22.5C26.5 19.2 37.5 19.2 46 22.5"
        stroke="currentColor"
        strokeWidth="4.2"
        strokeLinecap="round"
        className="text-white dark:text-[#e9faef]"
      />
      <path
        d="M22.5 31C28.8 28.8 35.2 28.8 41.5 31"
        stroke="currentColor"
        strokeWidth="4.2"
        strokeLinecap="round"
        className="text-white/88 dark:text-[#e9faef]/85"
      />
      <path
        d="M32 34.5V47.5M32 47.5L25.5 41M32 47.5L38.5 41"
        stroke="currentColor"
        strokeWidth="4.2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="text-[#9ef8be] dark:text-[#22e568]"
      />
    </svg>
  );
}
