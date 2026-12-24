import type { TaskStatus } from "@/types";

/** Mirrors backend TRANSITIONS / APPROVER_ONLY (the backend remains the authority). */
export const TRANSITIONS: Record<TaskStatus, TaskStatus[]> = {
  open: ["in_progress", "under_review", "rejected"],
  in_progress: ["under_review", "awaiting_approval", "open"],
  under_review: ["in_progress", "awaiting_approval", "open"],
  awaiting_approval: ["completed", "rejected", "in_progress"],
  completed: ["open"],
  rejected: ["open"],
};
const APPROVER_ONLY = new Set(["awaiting_approval>completed", "awaiting_approval>rejected", "open>rejected", "awaiting_approval>in_progress", "completed>open", "rejected>open"]);
export const isApproverOnly = (from: TaskStatus, to: TaskStatus) => APPROVER_ONLY.has(`${from}>${to}`);

export const TRANSITION_LABEL: Record<string, string> = {
  "open>in_progress": "Start work",
  "open>under_review": "Send for review",
  "open>rejected": "Reject",
  "in_progress>under_review": "Send for review",
  "in_progress>awaiting_approval": "Request approval",
  "in_progress>open": "Move back to open",
  "under_review>in_progress": "Back to in progress",
  "under_review>awaiting_approval": "Request approval",
  "under_review>open": "Move back to open",
  "awaiting_approval>completed": "Approve & complete",
  "awaiting_approval>rejected": "Reject",
  "awaiting_approval>in_progress": "Return for changes",
  "completed>open": "Reopen",
  "rejected>open": "Reopen",
};

export const STATUS_ORDER: TaskStatus[] = ["open", "in_progress", "under_review", "awaiting_approval", "completed", "rejected"];
