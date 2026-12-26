"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
export default function LogsRedirect() {
  const router = useRouter();
  useEffect(() => { router.replace("/settings"); }, [router]);
  return <div className="text-sm text-slate-500">Redirecting to Settings & Logs...</div>;
}
