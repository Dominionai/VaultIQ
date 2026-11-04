"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { useAuth, useRequireUser } from "@/lib/auth";

const LINKS = [
  { href: "/chat", label: "Chat" },
  { href: "/documents", label: "Documents" },
];

/** Page frame for signed-in pages. Renders nothing until the user is known. */
export default function AppShell({ children }: { children: (userRole: string) => ReactNode }) {
  const { user, loading } = useRequireUser();
  const { signOut } = useAuth();
  const pathname = usePathname();

  if (loading || !user) {
    return (
      <main className="center">
        <p className="muted">Loading...</p>
      </main>
    );
  }

  return (
    <div className="shell">
      <header className="topbar">
        <Link href="/chat" className="brand">
          VaultIQ
        </Link>

        <nav aria-label="Main">
          {LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              aria-current={pathname.startsWith(link.href) ? "page" : undefined}
            >
              {link.label}
            </Link>
          ))}
        </nav>

        <span className="who hide-small">
          {user.email} · {user.role}
        </span>

        <button type="button" className="secondary" onClick={() => void signOut()}>
          Sign out
        </button>
      </header>

      <main className="page">{children(user.role)}</main>
    </div>
  );
}
