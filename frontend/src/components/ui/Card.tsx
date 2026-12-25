import type { HTMLAttributes, ReactNode } from "react";

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  interactive?: boolean;
  compact?: boolean;
}

export function Card({
  children,
  interactive = false,
  compact = false,
  className = "",
  ...rest
}: CardProps) {
  const classes = [
    "rm-card",
    interactive ? "rm-card-interactive" : "",
    compact ? "rm-card-compact" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={classes} {...rest}>
      {children}
    </div>
  );
}
