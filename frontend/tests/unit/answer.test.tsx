import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AnswerView, CitedText, citedDocuments, guardSummary } from "@/components/app/answer";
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

afterEach(cleanup);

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

describe("AnswerView", () => {
  it("shows the answer and lists sources by document name and page; clicking opens it", () => {
    const onOpen = vi.fn();
    render(<AnswerView a={answer} onOpen={onOpen} />);
    expect(screen.getByText(/The minimum net worth is Rs 15 crore/)).toBeInTheDocument();
    const src = screen.getByRole("button", { name: /Guidelines on Payment Aggregators \(Test Fixture\).*RBI · p\. 1/ });
    fireEvent.click(src);
    expect(onOpen).toHaveBeenCalledWith(source);
    fireEvent.click(screen.getByRole("button", { name: "Source S1" }));
    expect(onOpen).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/minimum net worth of Rs 15 crore”/)).toBeNull(); // no quoted passages inline
  });

  it("keeps verification details out of the way until asked for", () => {
    render(<AnswerView a={answer} />);
    expect(screen.getByText("Partly verified")).toBeInTheDocument();
    expect(screen.queryByText("The source does not state transition timelines.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "How this was checked" }));
    expect(screen.getByText("The source does not state transition timelines.")).toBeInTheDocument();
    expect(screen.getByText(/“Rs 99 crore” does not appear in the cited sources/)).toBeInTheDocument();
    expect(screen.getByText(/Interpretation \(AI-generated\)/)).toBeInTheDocument();
    expect(screen.getByText(/not legal or compliance advice/)).toBeInTheDocument();
  });

  it("says plainly when the documents do not cover the question", () => {
    render(<AnswerView a={{ ...answer, mode: "insufficient", claims: [], answer: "The indexed sources do not cover this." }} />);
    expect(screen.getByText("Not covered by the indexed documents")).toBeInTheDocument();
    expect(screen.queryByText("Verified against sources")).toBeNull();
  });
});

describe("citedDocuments", () => {
  it("merges passages from one document and skips uncited ones", () => {
    const docs = citedDocuments([source, { ...source, source_id: "S2", chunk_id: "c2", page_start: 3 }, { ...source, source_id: "S3", document_id: "d2", cited: false }]);
    expect(docs).toHaveLength(1);
    expect(docs[0].ids).toEqual(["S1", "S2"]);
    expect(docs[0].pages).toEqual([1, 3]);
  });
});

describe("guardrails in answers", () => {
  it("shows a refusal card, not sources, when a question was blocked", () => {
    const blocked: AssistantAnswer = {
      ...answer, mode: "blocked", answer: "This question looks like an attempt to override instructions.", sources: [], claims: [],
      guardrails: [{ stage: "input", rule: "prompt_injection", action: "blocked", detail: "Question was not sent to the model" }],
    };
    render(<AnswerView a={blocked} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Stopped by guardrails · Prompt injection");
    expect(screen.queryByText("Sources")).toBeNull();
  });

  it("summarises redactions and quarantined passages", () => {
    expect(guardSummary([
      { stage: "input", rule: "pii_redaction", action: "redacted", detail: "PAN, PHONE" },
      { stage: "context", rule: "indirect_injection", action: "quarantined", detail: "S3" },
      { stage: "context", rule: "indirect_injection", action: "quarantined", detail: "S4" },
    ])).toEqual([
      "Removed from your question before it reached the model: PAN, PHONE",
      "2 retrieved passages withheld for containing embedded instructions",
    ]);
    render(<AnswerView a={{ ...answer, guardrails: [{ stage: "input", rule: "pii_redaction", action: "redacted", detail: "PAN" }] }} />);
    expect(screen.getByText("Guardrails applied")).toBeInTheDocument();
  });
});
