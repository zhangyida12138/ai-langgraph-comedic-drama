/**
 * 正例参考：玻璃卡片
 *
 * 为什么这样写：
 * 1. 只用 --glass-1 一层玻璃，不加边框强调、不加 glow；
 * 2. 标题/正文/次要信息用三档文字色，形成层级而不靠字号乱跳；
 * 3. 交互态只改边框色（见 .glass--interactive），不做位移+缩放叠加；
 * 4. 状态徽标用语义色 + 低饱和底，不填满整行。
 *
 * 复制到 packages/ui 或 apps/web 时：把 className 换成你们的设计系统类名，
 * 但色值/圆角/动效必须来自 tokens.css。
 */

import type { CSSProperties, ReactNode } from "react";

type Tone = "neutral" | "success" | "warning" | "danger";

export type GlassCardProps = {
  title: string;
  meta?: string;
  tone?: Tone;
  status?: string;
  children?: ReactNode;
  footer?: ReactNode;
  interactive?: boolean;
};

const TONE_STYLE: Record<Tone, CSSProperties> = {
  neutral: { color: "var(--fg-muted)", background: "var(--accent-soft)" },
  success: { color: "var(--success)", background: "rgba(111, 191, 155, 0.12)" },
  warning: { color: "var(--warning)", background: "rgba(217, 178, 106, 0.12)" },
  danger: { color: "var(--danger)", background: "rgba(224, 118, 110, 0.12)" },
};

export function GlassCard({
  title,
  meta,
  tone = "neutral",
  status,
  children,
  footer,
  interactive = false,
}: GlassCardProps) {
  return (
    <section className={interactive ? "glass glass--interactive" : "glass"} style={CARD}>
      <header style={HEADER}>
        <div style={{ minWidth: 0 }}>
          <h3 style={TITLE}>{title}</h3>
          {meta !== undefined && <p style={META}>{meta}</p>}
        </div>

        {status !== undefined && (
          <span style={{ ...BADGE, ...TONE_STYLE[tone] }}>{status}</span>
        )}
      </header>

      {children !== undefined && <div style={BODY}>{children}</div>}

      {footer !== undefined && <footer style={FOOTER}>{footer}</footer>}
    </section>
  );
}

/* --- 样式在这里内联只是为了让示例自包含；真实项目请搬到 .css 文件 --- */

const CARD: CSSProperties = {
  padding: "var(--space-5)",
  borderRadius: "var(--radius-md)",
};

const HEADER: CSSProperties = {
  display: "flex",
  alignItems: "flex-start",
  justifyContent: "space-between",
  gap: "var(--space-3)",
};

const TITLE: CSSProperties = {
  margin: 0,
  fontSize: "var(--text-md)",
  fontWeight: "var(--weight-medium)",
  lineHeight: "var(--leading-tight)",
  color: "var(--fg-strong)",
  letterSpacing: "0.01em",
};

const META: CSSProperties = {
  margin: "var(--space-1) 0 0",
  fontSize: "var(--text-xs)",
  lineHeight: "var(--leading-normal)",
  color: "var(--fg-muted)",
};

const BADGE: CSSProperties = {
  flexShrink: 0,
  padding: "2px var(--space-2)",
  borderRadius: "var(--radius-pill)",
  fontSize: "var(--text-xs)",
  lineHeight: "18px",
  fontWeight: "var(--weight-medium)",
  whiteSpace: "nowrap",
};

const BODY: CSSProperties = {
  marginTop: "var(--space-4)",
  fontSize: "var(--text-base)",
  lineHeight: "var(--leading-normal)",
  color: "var(--fg-default)",
};

const FOOTER: CSSProperties = {
  marginTop: "var(--space-4)",
  paddingTop: "var(--space-3)",
  borderTop: "1px solid var(--hairline)",
  display: "flex",
  alignItems: "center",
  gap: "var(--space-3)",
  fontSize: "var(--text-xs)",
  color: "var(--fg-muted)",
};
