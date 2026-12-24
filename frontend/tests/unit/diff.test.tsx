import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SideBySide } from "@/components/app/diff-view";
import { wordDiff } from "@/lib/diff";

describe("wordDiff", () => {
  it("finds the changed figure between versions", () => {
    const ops = wordDiff("net worth of Rs 15 crore at application", "net worth of Rs 20 crore at application");
    expect(ops).toEqual([
      { op: "equal", text: "net worth of Rs" },
      { op: "delete", text: "15" },
      { op: "insert", text: "20" },
      { op: "equal", text: "crore at application" },
    ]);
  });

  it("handles a clause that only exists in one version", () => {
    expect(wordDiff("", "new clause")).toEqual([{ op: "insert", text: "new clause" }]);
    expect(wordDiff("old clause", "")).toEqual([{ op: "delete", text: "old clause" }]);
  });
});

describe("SideBySide", () => {
  it("shows deletions on the previous side and additions on the updated side", () => {
    render(<SideBySide ops={wordDiff("within 7 days", "within 3 days")} />);
    const marks = document.querySelectorAll("mark");
    // Visible text plus screen-reader labels, so the change isn't conveyed by colour alone.
    expect(Array.from(marks).map((m) => m.textContent)).toEqual(["[removed: 7]", "[added: 3]"]);
    expect(marks[0].className).toContain("line-through");
  });

  it("explains a missing counterpart clause", () => {
    render(<SideBySide ops={[{ op: "insert", text: "New cybersecurity clause." }]} />);
    expect(screen.getByText("No corresponding clause in the previous text.")).toBeInTheDocument();
  });
});
