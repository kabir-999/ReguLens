import {
  Activity,
  Bot,
  FileStack,
  FileText,
  GitCompareArrows,
  LayoutDashboard,
  ListChecks,
  Network,
  Server,
  Settings,
  Target,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; permission?: string; exact?: boolean };

export const NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Workspace",
    items: [
      { href: "/app", label: "Dashboard", icon: LayoutDashboard, exact: true },
      { href: "/app/explorer", label: "Regulatory Explorer", icon: FileStack, permission: "documents.read" },
      { href: "/app/assistant", label: "Assistant", icon: Bot, permission: "assistant.use" },
      { href: "/app/changes", label: "Change Intelligence", icon: GitCompareArrows, permission: "changes.read" },
      { href: "/app/graph", label: "Knowledge Graph", icon: Network, permission: "graph.read" },
    ],
  },
  {
    section: "Compliance",
    items: [
      { href: "/app/impact", label: "Impact Assessment", icon: Target, permission: "impact.read" },
      { href: "/app/tasks", label: "Action Centre", icon: ListChecks, permission: "tasks.read" },
      { href: "/app/reports", label: "Reports", icon: FileText, permission: "reports.read" },
    ],
  },
  {
    section: "Administration",
    items: [
      { href: "/app/ingestion", label: "Ingestion", icon: Activity, permission: "ingestion.view" },
      { href: "/app/admin", label: "System", icon: Server, permission: "admin.system" },
      { href: "/app/settings", label: "Settings", icon: Settings },
    ],
  },
];
