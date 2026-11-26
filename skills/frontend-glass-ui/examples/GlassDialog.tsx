/**
 * 正例参考：玻璃模态 / 浮层
 *
 * 为什么这样写：
 * 1. 用原生 <dialog> + showModal()：焦点陷阱、Esc 关闭、top layer 全部由浏览器提供，
 *    不需要手写 focus trap，也不会被祖先元素的 backdrop-filter 干扰；
 * 2. ::backdrop 只做"压暗"，真正的玻璃感给 dialog 本身（--glass-2）；
 * 3. 只有一层玻璃：遮罩不模糊，否则 blur 嵌套，滚动时 GPU 成本翻倍；
 * 4. 进出场只用 opacity + 6px 位移，120–180ms，不做缩放；
 * 5. 尊重 prefers-reduced-motion / prefers-reduced-transparency。
 */

import { useEffect, useRef } from "react";
import type { CSSProperties, ReactNode } from "react";

export type GlassDialogProps = {
  open: boolean;
  title: string;
  description?: string;
  onClose: () => void;
  children?: ReactNode;
  actions?: ReactNode;
};

export function GlassDialog({
  open,
  title,
  description,
  onClose,
  children,
  actions,
}: GlassDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (node === null) {
      return;
    }
    if (open && !node.open) {
      node.showModal();
    } else if (!open && node.open) {
      node.close();
    }
  }, [open]);

  return (
    <dialog
      ref={ref}
      className="glass glass--overlay"
      style={DIALOG}
      onCancel={(event) => {
        // Esc：交给外部状态机统一处理，避免 DOM 与 React state 不一致
        event.preventDefault();
        onClose();
      }}
      onClose={onClose}
    >
      <h2 style={TITLE}>{title}</h2>
      {description !== undefined && <p style={DESC}>{description}</p>}

      {children !== undefined && <div style={BODY}>{children}</div>}

      {actions !== undefined && <div style={ACTIONS}>{actions}</div>}
    </dialog>
  );
}

const DIALOG: CSSProperties = {
  width: "min(560px, calc(100vw - var(--space-6)))",
  padding: "var(--space-5)",
  border: "1px solid var(--glass-2-border)",
  borderRadius: "var(--radius-lg)",
  color: "var(--fg-default)",
  // ::backdrop 无法用内联样式，请把下面三行写进 CSS（keyframes 不要内联）：
  // @keyframes glass-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
  // .glass--overlay::backdrop { background: rgba(6, 8, 11, 0.56); }
  // .glass--overlay[open] { animation: glass-in var(--dur-base) var(--ease-out); }
};

const TITLE: CSSProperties = {
  margin: 0,
  fontSize: "var(--text-lg)",
  fontWeight: "var(--weight-medium)",
  lineHeight: "var(--leading-tight)",
  letterSpacing: "0.01em",
  color: "var(--fg-strong)",
};

const DESC: CSSProperties = {
  margin: "var(--space-2) 0 0",
  fontSize: "var(--text-sm)",
  lineHeight: "var(--leading-normal)",
  color: "var(--fg-muted)",
};

const BODY: CSSProperties = {
  marginTop: "var(--space-4)",
  fontSize: "var(--text-base)",
  lineHeight: "var(--leading-normal)",
};

const ACTIONS: CSSProperties = {
  marginTop: "var(--space-5)",
  display: "flex",
  justifyContent: "flex-end",
  gap: "var(--space-3)",
};
