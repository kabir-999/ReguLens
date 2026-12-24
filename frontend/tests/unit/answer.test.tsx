import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AnswerCard, CitedText, SourceCard } from "@/components/app/answer";
import type { AssistantAnswer, Citation } from "@/types";

const source: Citation = {
  source_id: "S1", chunk_id: "c1", document_id: "d1", version_id: "v1", version_number: 2,
  title: "Guidelines on Payment Aggregators (Test Fixture)", document_number: "RBI/2099-00/101", authority: "RBI",
  document_type: "circular", publication_date: "2099-03-17", effective_date: null, clause_ref: "2.1", section_ref: "2",
  heading: "Net worth", page_start: 1, page_end: 1, excerpt: "A payment aggregator shall have a minimum net worth of Rs 15 crore.",
  source_url: "https://example.com/doc.pdf", injection_flag: false, scores: {}, via: "hybrid", cited: true,
};

const answer: AssistantAnswer = {
  answer: "The minimum net worth is Rs 15 crore [S1]. Something else [S9].",
  claims: [
    { statement: "Net worth must be Rs 15 crore.", type: "explicit", citations: ["S1"], quote: "minimum net worth of Rs 15 crore", quote_match: 1, status: "verified", flags: [] },
    { statement: "This likely applies to new applicants.", type: "interpretation", citations: ["S1"], quote: "", quote_match: 0, status: "supported", flags: [] },
  ],
  uncertainties: ["The source does not state transition timelines."],
  needs_human_verification: [],
  insufficient_evidence: false,
  verification: { status: "partially_verified", explicit_claims: 1, verified_explicit_claims: 1, issues: [], unsupported_figures: ["Rs 99 crore"] },
  sources: [source],
  mode: "generative",
  retrieval: {},
  warnings: [],
  disclaimer: "ReguLens provides AI-assisted regulatory research for decision support. It is not legal or compliance advice.",
};

describe("CitedText", () => {
  it("turns [S#] markers into citation buttons and flags unknown sources", () => {
    const onCite = vi.fn();
    render(<p><CitedText text={answer.answer} sources={[source]} onCite={onCite} /></p>);
    fireEvent.click(screen.getByRole("button", { name: "Source S1" }));
    expect(onCite).toHaveBeenCalledWith("S1");
    expect(screen.getByRole("button", { name: "Unknown source S9" })).toBeInTheDocument();
  });

  it("renders model output as text, never as HTML", () => {
    const { container } = render(<p><CitedText text={'<img src=x onerror="alert(1)"> [S1]'} sources={[source]} /></p>);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x");
  });
});

describe("AnswerCard", () => {
  it("separates quotations from AI interpretations and shows uncertainty", () => {
    render(<AnswerCard a={answer} />);
    expect(screen.getByText("Stated in source")).toBeInTheDocument();
    expect(screen.getByText("Interpretation (AI-generated)")).toBeInTheDocument();
    expect(screen.getByText(/“minimum net worth of Rs 15 crore”/)).toBeInTheDocument();
    expect(screen.getByText("Some claims could not be verified")).toBeInTheDocument();
    expect(screen.getByText("The source does not state transition timelines.")).toBeInTheDocument();
    expect(screen.getByText(/“Rs 99 crore” does not appear in the cited sources/)).toBeInTheDocument();
    expect(screen.getByText(/not legal or compliance advice/)).toBeInTheDocument();
  });

  it("labels insufficient evidence instead of presenting an answer as verified", () => {
    render(<AnswerCard a={{ ...answer, mode: "insufficient", claims: [], answer: "The indexed sources do not cover this.", verification: { ...answer.verification, status: "no_claims", explicit_claims: 0, verified_explicit_claims: 0, unsupported_figures: [] } }} />);
    expect(screen.getByText("Insufficient evidence")).toBeInTheDocument();
    expect(screen.queryByText(/verified against sources/)).toBeNull();
  });
});

describe("SourceCard", () => {
  it("links to the cited passage and the official source with safe rel attributes", () => {
    render(<SourceCard s={source} />);
    expect(screen.getByRole("link", { name: /Download PDF/ })).toHaveAttribute("href", "/api/documents/d1/versions/v1/download");
    const official = screen.getByRole("link", { name: /Official source/ });
    expect(official).toHaveAttribute("target", "_blank");
    expect(official.getAttribute("rel")).toContain("noopener");
    expect(screen.getByText(/Clause 2.1/)).toBeInTheDocument();
  });
});
