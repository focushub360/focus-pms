import CommandCenter from "@/pages/CommandCenter";

export default function Dashboard() {
  // All authenticated users see the unified Command Center dashboard.
  // Backend automatically scopes data to executive/team view or the employee's own records.
  return <CommandCenter />;
}
