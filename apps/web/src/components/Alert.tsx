import type { ReactNode } from "react";

export type AlertVariant = "error" | "success" | "info";

export function Alert({ variant, children }: { variant: AlertVariant; children: ReactNode }) {
  return (
    <div
      className={`alert alert--${variant}`}
      role={variant === "error" ? "alert" : "status"}
      aria-live={variant === "error" ? "assertive" : "polite"}
    >
      {children}
    </div>
  );
}
