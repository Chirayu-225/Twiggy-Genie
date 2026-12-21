"use client";

import { Suspense } from "react";
import { ChatScreen } from "@/components/ChatScreen";

export default function ChatPage() {
  return (
    <Suspense fallback={<p className="p-6">Loading…</p>}>
      <ChatScreen />
    </Suspense>
  );
}
