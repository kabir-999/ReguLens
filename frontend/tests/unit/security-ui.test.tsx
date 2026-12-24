import { describe, expect, it } from "vitest";

import { safeNext } from "@/app/(auth)/login/login-form";
import { passwordProblems } from "@/components/shared/password-input";

describe("safeNext (open-redirect protection)", () => {
  it.each([
    [null, "/app/assistant"],
    ["/app/assistant?c=123", "/app/assistant?c=123"],
    ["/app/tasks?status=open", "/app/assistant"],
    ["https://evil.example", "/app/assistant"],
    ["//evil.example/app/assistant", "/app/assistant"],
    ["/\\evil.example", "/app/assistant"],
    ["/login", "/app/assistant"],
    ["/app/assistant\\@evil", "/app/assistant"],
    ["/app/assistantx", "/app/assistant"],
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
