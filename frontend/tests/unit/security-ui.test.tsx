import { describe, expect, it } from "vitest";

import { safeNext } from "@/app/(auth)/login/login-form";
import { passwordProblems } from "@/components/shared/password-input";

describe("safeNext (open-redirect protection)", () => {
  it.each([
    [null, "/app"],
    ["/app", "/app"],
    ["/app/assistant", "/app/assistant"],
    ["/app/assistant?c=123", "/app/assistant?c=123"],
    ["/app/security", "/app/security"],
    ["/app/securityx", "/app"],
    ["/app/tasks?status=open", "/app"],
    ["https://evil.example", "/app"],
    ["//evil.example/app/assistant", "/app"],
    ["/\\evil.example", "/app"],
    ["/login", "/app"],
    ["/app/assistant\\@evil", "/app"],
    ["/app/assistantx", "/app"],
    ["/appx", "/app"],
  ])("%s -> %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});

describe("passwordProblems mirrors the backend policy", () => {
  it("rejects short or low-variety passwords and email-name reuse", () => {
    expect(passwordProblems("short")).toContain("At least 6 characters");
    expect(passwordProblems("alllowercaseletters")).toContain("Three of: lowercase, uppercase, digits, symbols");
    expect(passwordProblems("Asha-Secure-2099", "asha@example.com")).toContain("Must not contain your email name");
    expect(passwordProblems("Correct-Horse-9-Battery", "asha@example.com")).toEqual([]);
  });
});
