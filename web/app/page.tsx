"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useAuth } from "@/lib/auth";

// The home page only decides where to send you.
export default function Home() {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading) router.replace(user ? "/chat" : "/login");
  }, [loading, user, router]);

  return (
    <main className="center">
      <p className="muted">Loading...</p>
    </main>
  );
}
