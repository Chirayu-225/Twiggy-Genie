"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { tokenStore } from "@/lib/api";

export default function Home() {
  const router = useRouter();
  useEffect(() => {
    router.replace(tokenStore.get() ? "/chat" : "/login");
  }, [router]);
  return <p className="p-6 text-stone-700">Opening Twiggy Genie…</p>;
}
