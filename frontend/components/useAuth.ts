"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { tokenStore } from "@/lib/api";

/** Sends the user to /login when no token is stored. API calls also redirect on a 401. */
export function useRequireLogin(): void {
  const router = useRouter();
  useEffect(() => {
    if (!tokenStore.get()) router.replace("/login");
  }, [router]);
}
