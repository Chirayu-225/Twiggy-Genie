import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-md p-8">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <Link href="/chat" className="mt-4 inline-block text-orange-800 underline">
        Go to the chat
      </Link>
    </main>
  );
}
