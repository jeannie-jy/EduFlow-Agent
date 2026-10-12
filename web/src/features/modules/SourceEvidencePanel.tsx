import type { ProjectDetailResponse } from "@/services/projects";

type EvidenceSource = {
  source_id: string;
  title: string;
  scope?: string;
  version?: string;
  section?: string;
  locator?: string;
  source_url?: string;
  chunk_id?: string;
};

function sourcesFromProject(project: ProjectDetailResponse | null): EvidenceSource[] {
  const raw = project?.knowledge_graph?.sources;
  if (!Array.isArray(raw)) return [];
  return raw.filter((item): item is EvidenceSource => (
    item !== null && typeof item === "object"
    && typeof item.source_id === "string"
    && typeof item.title === "string"
  )).slice(0, 20);
}

export function SourceEvidencePanel({ project }: { project: ProjectDetailResponse | null }) {
  const sources = sourcesFromProject(project);
  const constraints = project?.dsl?.constraints;
  const selectedOnly = constraints && typeof constraints === "object"
    && (constraints as Record<string, unknown>).knowledge_scope === "selected_materials";
  const pack = project?.dsl?.teaching_evidence_pack as {
    facts?: { fact_id: string; statement: string; premises?: string[];
      evidence_refs?: { title?: string; locator: string; quote: string }[] }[];
    missing_goal_ids?: string[];
    goals?: { goal_id: string; description: string }[];
  } | undefined;
  const audit = project?.dsl?.citation_audit as { status?: string; missing_goal_ids?: string[] } | undefined;
  const missingGoals = audit?.missing_goal_ids ?? pack?.missing_goal_ids ?? [];
  const missingDescriptions = missingGoals.map((id) => pack?.goals?.find((goal) => goal.goal_id === id)?.description ?? id);
  const frames = project?.dsl?.frames;
  const constructedExample = Array.isArray(frames) && frames.some((frame) =>
    frame && typeof frame === "object" && frame.example_provenance?.provenance_type === "simulated_example");
  if (sources.length === 0 && !project?.knowledge_graph && !pack) return null;

  return (
    <section aria-label="教学来源" className="border-b border-[var(--border)] bg-[var(--card)] px-4 py-3 text-xs">
      <h3 className="font-semibold">教学来源</h3>
      {pack && (
        <div className="mt-2 space-y-2">
          <p className="text-[var(--muted-foreground)]">已检查片段定位与摘录，事实含义仍需教师核对。</p>
          {missingGoals.length > 0 && <p role="status">缺证教学目标：{missingDescriptions.join("、")}，请补充资料或缩小目标后重试。</p>}
          {constructedExample && <p>推演中的数组或图为教学构造例子，计算状态由程序产生，非课件原始例子。</p>}
          {audit?.status === "stale_after_frame_edit" && <p role="status">编辑后的事实证据已过期，请重新核验后导出视频。</p>}
          {(Array.isArray(pack.facts) ? pack.facts : []).slice(0, 24).map((fact) => (
            <details key={fact.fact_id} className="rounded border border-[var(--border)] p-2">
              <summary className="cursor-pointer">{fact.statement}</summary>
              {fact.premises?.length ? <p className="mt-1">适用前提：{fact.premises.join("；")}</p> : null}
              {(fact.evidence_refs ?? []).map((ref, index) => (
                <blockquote key={`${ref.locator}-${index}`} className="mt-2 border-l-2 pl-2">
                  <p>{ref.title} · {ref.locator}</p>
                  <p className="whitespace-pre-wrap text-[var(--muted-foreground)]">{ref.quote}</p>
                </blockquote>
              ))}
            </details>
          ))}
        </div>
      )}
      {sources.length === 0 ? (
        <p className="mt-1 text-[var(--muted-foreground)]">
          {selectedOnly
            ? "指定资料没有可核验的检索证据，请补充或重新索引资料。"
            : "无检索来源；基础讲解来自模型知识，需人工核对。"}
        </p>
      ) : (
        <ul className="mt-2 space-y-1">
          {sources.map((source, index) => {
            const location = [source.section, source.locator].filter(Boolean).join(" · ");
            const safeUrl = source.source_url?.startsWith("https://") ? source.source_url : null;
            return (
              <li key={`${source.chunk_id || source.source_id}-${source.locator || index}`}>
                <span className="font-medium">{source.title}</span>
                {location && <span> · {location}</span>}
                {source.version && <span> · 版本 {source.version}</span>}
                {safeUrl && <a className="ml-1 underline" href={safeUrl} target="_blank" rel="noopener noreferrer">原文</a>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
