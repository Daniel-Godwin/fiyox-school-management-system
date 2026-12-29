"use client";

import { useEffect, useState } from "react";
import { me, type User } from "@/lib/api";
import DaySummary from "@/components/DaySummary";
import { PageHeader } from "@/components/ui";
import NavIcon from "@/components/NavIcons";

export default function DailyPage() {
  const [user, setUser] = useState<User | null>(null);
  useEffect(() => { me().then(setUser).catch(() => {}); }, []);
  return (
    <div className="max-w-4xl">
      <PageHeader icon={<NavIcon name="daily" className="h-5 w-5" />} title="Daily summary"
        subtitle="What came in, what went out and what was changed, one day at a time." />
      <DaySummary canSwitchEmail={user?.role === "proprietor"} />
    </div>
  );
}
