"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { goToLogin } from "@/lib/api";

const LINKS = [
  { href: "/chat", label: "Chat" },
  { href: "/orders", label: "Orders" },
  { href: "/profile", label: "Profile" },
];

export function AppHeader({ children }: { children?: React.ReactNode }) {
  const pathname = usePathname();
  return (
    <header className="flex items-center gap-2 border-b border-stone-200 bg-white px-3 py-2">
      {children}
      {/* Hidden on very narrow phones, so the links fit on one line. */}
      <Link href="/chat" className="hidden whitespace-nowrap text-base font-bold text-orange-800 min-[420px]:block sm:text-lg">
        Twiggy Genie
      </Link>
      <span className="flex-1" />
      <nav aria-label="Main" className="flex items-center gap-0.5 whitespace-nowrap text-sm sm:gap-1">
        {LINKS.map((link) => (
          <Link
            key={link.href}
            href={link.href}
            aria-current={pathname === link.href ? "page" : undefined}
            className={`rounded px-1.5 py-1 hover:bg-stone-100 sm:px-2 ${pathname === link.href ? "font-semibold text-orange-800" : "text-stone-700"}`}
          >
            {link.label}
          </Link>
        ))}
        <button type="button" onClick={goToLogin} className="rounded px-1.5 py-1 text-stone-700 hover:bg-stone-100 sm:px-2">
          Log out
        </button>
      </nav>
    </header>
  );
}
