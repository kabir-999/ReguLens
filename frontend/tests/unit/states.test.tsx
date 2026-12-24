import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ConfidenceMeter, StatusBadge } from "@/components/shared/badges";
import { ErrorState } from "@/components/shared/states";
import { ApiError } from "@/lib/api";

describe("ErrorState", () => {
  it("shows a permission message for 403 without leaking details", () => {
    render(<ErrorState error={new ApiError(403, "internal detail")} />);
    expect(screen.getByText("You don't have access to this")).toBeInTheDocument();
    expect(screen.queryByText("internal detail")).toBeNull();
  });
  it("treats 404 as not found (cross-tenant resources are indistinguishable)", () => {
    render(<ErrorState error={new ApiError(404, "Document not found")} />);
    expect(screen.getByText("Not found")).toBeInTheDocument();
  });
});

describe("badges", () => {
  it("humanizes statuses and labels confidence with text, not just colour", () => {
    render(<><StatusBadge status="awaiting_approval" /><ConfidenceMeter value={0.86} /></>);
    expect(screen.getByText("Awaiting approval")).toBeInTheDocument();
    expect(screen.getByText("86%")).toBeInTheDocument();
  });
});
