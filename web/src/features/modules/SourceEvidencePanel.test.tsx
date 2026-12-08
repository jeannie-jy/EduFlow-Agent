import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ProjectDetailResponse } from "@/services/projects";
import { SourceEvidencePanel } from "./SourceEvidencePanel";

function project(graph: Record<string, unknown>, scope = "open") {
  return {
    id: "project-1", title: "test", status: "done", audience: "undergraduate_cs",
    difficulty: "intermediate", teaching_plan: null, quality_report: null,
    module_outputs: null, selected_modules: null, frame_count: 0,
    created_at: "2026-09-30T00:00:00Z", updated_at: "2026-09-30T00:00:00Z",
    knowledge_graph: graph,
    dsl: { constraints: { knowledge_scope: scope } },
  } satisfies ProjectDetailResponse;
}

describe("SourceEvidencePanel", () => {
  it("keeps citation rejection distinct from missing retrieved evidence", () => {
    const value: ProjectDetailResponse = project({ sources: [] }, "selected_materials");
    value.knowledge_graph = null;
    value.dsl = { constraints: { knowledge_scope: "selected_materials" }, citation_audit: {
      status: "unverified", issue_codes: ["frame_0:sentence_0:wrong_page", "frame_1:missing_sentence_support"],
    }, citation_generation_audit: { status: "failed", batches: [{ reason_code: "stale_sentence_selector_request" }] } };
    render(<SourceEvidencePanel project={value} />);
    expect(screen.getByText(/生成内容尚未通过引用核验/)).toBeInTheDocument();
    expect(screen.getByText(/第1帧：声称的页码/)).toBeInTheDocument();
    expect(screen.getByText(/第2帧：部分句子缺少独立/)).toBeInTheDocument();
    expect(screen.getByText(/引用选择已过期或来源版本已变化/)).toBeInTheDocument();
    expect(screen.queryByText(/指定资料没有可核验的检索证据/)).not.toBeInTheDocument();
  });

  it("renders safe guidance instead of arbitrary diagnostic exception text", () => {
    const value: ProjectDetailResponse = project({ sources: [] });
    value.dsl = { citation_audit: { status: "unverified", issue_codes: ["provider_secret=PRIVATE_VALUE", null] },
      citation_generation_audit: { status: "failed", batches: [{ reason_code: "PRIVATE_VALUE" }] } };
    const { container } = render(<SourceEvidencePanel project={value} />);
    expect(container).not.toHaveTextContent("PRIVATE_VALUE");
    expect(screen.getByText(/生成或引用选择未完成/)).toBeInTheDocument();
  });
  it("shows saved web excerpts, retrieval time, and unresolved source conflicts", () => {
    const value: ProjectDetailResponse = project({ sources: [], evidence_progress: {
      web: [{ status: "disabled", reason: "web_provider_not_configured" }],
    } });
    value.dsl = { teaching_evidence_pack: { conflicting_component_ids: ["g1.c1"],
      missing_component_ids: ["g1.c1"], facts: [{ fact_id: "fact1", statement: "队列机制待确认", evidence_refs: [{
        title: "课程原文", locator: "section:1;char:0-80", quote: "first-in first-out queue",
        source_url: "https://example.edu/bfs", web_snapshot: { fetched_at: "2026-10-27T00:00:00Z" },
      }] }] } };
    render(<SourceEvidencePanel project={value} />);
    expect(screen.getByText(/来源存在冲突/)).toBeInTheDocument();
    expect(screen.getByText(/联网补证服务尚未启用/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("教学来源"));
    fireEvent.click(screen.getByText("队列机制待确认"));
    expect(screen.getByRole("link", { name: "网页原文" })).toHaveAttribute("href", "https://example.edu/bfs");
    expect(screen.getByText(/引用按已保存正文快照核验/)).toBeInTheDocument();
  });
  it("shows separate cross-page excerpts and missing goals without claiming semantic certification", () => {
    const value: ProjectDetailResponse = project({ sources: [] }, "selected_materials");
    value.dsl = { constraints: { knowledge_scope: "selected_materials" },
      teaching_evidence_pack: { facts: [{ fact_id: "f1", statement: "非负权前提下进行松弛", premises: ["非负权"],
        evidence_refs: [{ title: "lecture.pdf", locator: "page:2", quote: "nonnegative weights" },
          { title: "lecture.pdf", locator: "page:3", quote: "relax the distance" }] }], missing_goal_ids: ["g2"] },
      citation_audit: { status: "incomplete" } };
    render(<SourceEvidencePanel project={value} />);
    expect(screen.getByText(/事实含义仍需教师核对/)).toBeInTheDocument();
    expect(screen.getByText(/缺证教学目标：g2/)).toBeInTheDocument();
    expect(screen.getByText("nonnegative weights")).toBeInTheDocument();
    expect(screen.getByText("relax the distance")).toBeInTheDocument();
  });
  it("shows material title, section locator and version without losing separate pages", () => {
    render(<SourceEvidencePanel project={project({ sources: [
      { source_id: "teacher-1", chunk_id: "page-2", title: "lecture.pdf",
        section: "搜索", locator: "page:2;char:0-80", version: "v1" },
      { source_id: "teacher-1", chunk_id: "page-9", title: "lecture.pdf",
        section: "搜索", locator: "page:9;char:0-50", version: "v1" },
    ] })} />);
    expect(screen.getAllByText(/lecture\.pdf/)).toHaveLength(2);
    expect(screen.getByText(/page:2/)).toBeInTheDocument();
    expect(screen.getByText(/page:9/)).toBeInTheDocument();
  });

  it("marks open model knowledge as uncited and strict missing evidence as insufficient", () => {
    const { rerender } = render(<SourceEvidencePanel project={project({ sources: [] })} />);
    expect(screen.getByText(/无检索来源/)).toBeInTheDocument();
    rerender(<SourceEvidencePanel project={project({ sources: [] }, "selected_materials")} />);
    expect(screen.getByText(/没有可核验的检索证据/)).toBeInTheDocument();
  });
});
