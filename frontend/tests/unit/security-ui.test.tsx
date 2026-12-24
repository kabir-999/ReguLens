import { describe, expect, it } from "vitest";

import { safeNext } from "@/app/(auth)/login/login-form";
import { passwordProblems } from "@/components/shared/password-input";
import { isApproverOnly, TRANSITIONS } from "@/lib/tasks";

describe("safeNext (open-redirect protection)", () => {
  it.each([
    [null, "/app"],
    ["/app/tasks?status=open", "/app/tasks?status=open"],
    ["https://evil.example", "/app"],
    ["//evil.example/app", "/app"],
    ["/\\evil.example", "/app"],
    ["/login", "/app"],
    ["/app\\@evil", "/app"],
  ])("%s -> %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});

describe("passwordProblems mirrors the backend policy", () => {
  it("rejects short or low-variety passwords and email-name reuse", () => {
    expect(passwordProblems("short")).toContain("At least 12 characters");
    expect(passwordProblems("alllowercaseletters")).toContain("Three of: lowercase, uppercase, digits, symbols");
    expect(passwordProblems("Asha-Secure-2099", "asha@example.com")).toContain("Must not contain your email name");
    expect(passwordProblems("Correct-Horse-9-Battery", "asha@example.com")).toEqual([]);
  });
});

describe("task workflow", () => {
  it("only approvers can complete, reject or reopen", () => {
    expect(isApproverOnly("awaiting_approval", "completed")).toBe(true);
    expect(isApproverOnly("awaiting_approval", "rejected")).toBe(true);
    expect(isApproverOnly("completed", "open")).toBe(true);
    expect(isApproverOnly("in_progress", "awaiting_approval")).toBe(false);
  });
  it("never allows skipping approval", () => {
    for (const from of ["open", "in_progress", "under_review"] as const) {
      expect(TRANSITIONS[from]).not.toContain("completed");
    }
  });
});
