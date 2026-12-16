"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const links = [
  { href: "/upload", label: "Inspect" },
  { href: "/analyses", label: "History" },
  { href: "/settings", label: "Settings" },
  { href: "/docs", label: "Docs" },
];

export function Nav(): ReactNode {
  const pathname = usePathname();
  return (
    <nav aria-label="Primary" className="flex flex-wrap items-center gap-1">
      {links.map((link) => {
        const active =
          pathname === link.href ||
          (link.href !== "/" && pathname.startsWith(link.href)) ||
          (link.href === "/analyses" && pathname.startsWith("/analyses"));
        return (
          <Link
            key={link.href}
            href={link.href}
            aria-current={active ? "page" : undefined}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
              active ? "bg-ink-900 text-paper-50" : "text-ink-600 hover:bg-paper-200/70 hover:text-ink-900"
            }`}
          >
            {link.label}
          </Link>
        );
      })}
    </nav>
  );
}
