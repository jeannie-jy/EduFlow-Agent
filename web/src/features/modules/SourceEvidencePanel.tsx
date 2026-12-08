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
  web_snapshot?: { fetched_at?: string };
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
  const diagnostics = project?.dsl?.module_diagnostics as { frames?: ProjectDetailResponse["dsl"] } | undefined;
  const evidence = project?.module_outputs?.frames ? project.dsl : diagnostics?.frames ?? project?.dsl;
  const constraints = evidence?.constraints;
  const selectedOnly = constraints && typeof constraints === "object"
    && (constraints as Record<string, unknown>).knowledge_scope === "selected_materials";
  const pack = (evidence?.teaching_evidence_pack ?? project?.knowledge_graph?.teaching_evidence_pack) as {
    facts?: { fact_id: string; statement: string; premises?: string[];
      evidence_refs?: { title?: string; locator: string; quote: string; source_url?: string; web_snapshot?: { fetched_at?: string } }[] }[];
    missing_goal_ids?: string[];
    missing_component_ids?: string[];
    conflicting_component_ids?: string[];
    goals?: { goal_id: string; description: string; components?: { component_id: string; description: string }[] }[];
  } | undefined;
  const audit = evidence?.citation_audit as { status?: string; missing_goal_ids?: string[]; issue_codes?: unknown } | undefined;
  const generationAudit = evidence?.citation_generation_audit as {
    status?: string; batches?: { reason_code?: string }[];
  } | undefined;
  const citationRejected = audit?.status === "unverified";
  const generationFailed = generationAudit?.status === "failed";
  const citationMessages: Record<string, string> = {
    wrong_page: "声称的页码与实际来源定位不一致，请核对页码；解析片段编号不能当作页码。",
    unlocatable_chunk: "引用缺少有效的页码、幻灯片或文本片段定位，请重新索引资料。",
    unsupported_quote: "摘录无法在对应来源中逐字定位，请核对原文或重新生成。",
    unsupported_number: "旁白中的数值没有被对应摘录支持，请补充该部分证据。",
    missing_sentence_support: "部分句子缺少独立的引用证据，请重新生成或补充资料。",
    missing_or_unknown_chunk: "句子没有引用当前检索目录中的有效片段，请重新生成。",
  };
  const diagnosticMessages = (Array.isArray(audit?.issue_codes) ? audit.issue_codes : [])
    .filter((code): code is string => typeof code === "string")
    .slice(0, 20).map((code) => {
      const frame = /^frame_(\d+):/.exec(code);
      const reason = code.split(":").at(-1) ?? "";
      return `${frame ? `第${Number(frame[1]) + 1}帧：` : ""}${citationMessages[reason]
        ?? "句子、适用前提或视觉内容尚未通过引用核验，请核对完整表述及对应摘录。"}`;
    });
  if (generationFailed) {
    const stale = Array.isArray(generationAudit?.batches)
      && generationAudit.batches.some((batch) => batch?.reason_code === "stale_sentence_selector_request");
    diagnosticMessages.push(stale ? "引用选择已过期或来源版本已变化，请重新生成。"
      : "生成或引用选择未完成，请重试；现有内容尚未获得引用核验通过。");
  }
  const missingGoals = audit?.missing_goal_ids ?? pack?.missing_goal_ids ?? [];
  const missingDescriptions = missingGoals.map((id) => pack?.goals?.find((goal) => goal.goal_id === id)?.description ?? id);
  const missingComponents = (pack?.missing_component_ids ?? []).map((id) =>
    pack?.goals?.flatMap((goal) => goal.components ?? []).find((component) => component.component_id === id)?.description ?? id);
  const progress = project?.knowledge_graph?.evidence_progress as {
    web?: { status?: string; reason?: string; error_type?: string }[];
  } | undefined;
  const webNotices: Record<string, string> = {
    project_web_search_forbidden: "本项目未允许联网，保留缺失证据。",
    web_provider_not_configured: "联网补证服务尚未启用，保留缺失证据。",
    privacy_query_unavailable: "无法安全提炼公开搜索词，未发送私有内容，保留缺失证据。",
    no_new_public_urls: "未找到新的可读取公开来源，保留缺失证据。",
  };
  const frames = evidence?.frames;
  const constructedExample = Array.isArray(frames) && frames.some((frame) =>
    frame && typeof frame === "object" && frame.example_provenance?.provenance_type === "simulated_example");
  if (sources.length === 0 && !project?.knowledge_graph && !pack && !citationRejected && !generationFailed) return null;

  return (
    <section aria-label="教学来源" className="border-b border-[var(--border)] bg-[var(--card)] px-4 py-3 text-xs">
      <details className="group/sources">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded font-semibold focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--interactive)] [&::-webkit-details-marker]:hidden">
          <h3>教学来源</h3>
          <span className="text-[var(--interactive)]">
            <span className="group-open/sources:hidden">展开 ↓</span>
            <span className="hidden group-open/sources:inline">收起 ↑</span>
          </span>
        </summary>
      {(citationRejected || generationFailed) && (
        <div className="mt-2 space-y-1">
          <p role="status">生成内容尚未通过引用核验，已阻止作为完整交付或导出。</p>
          {diagnosticMessages.length > 0 && (
            <details>
              <summary className="cursor-pointer">查看核验诊断</summary>
              <ul className="mt-1 list-disc space-y-1 pl-4">
                {[...new Set(diagnosticMessages)].map((message) => <li key={message}>{message}</li>)}
              </ul>
            </details>
          )}
        </div>
      )}
      {pack && (
        <div className="mt-2 space-y-2">
          <p className="text-[var(--muted-foreground)]">已检查片段定位与摘录，事实含义仍需教师核对。</p>
          {missingGoals.length > 0 && <p role="status">缺证教学目标：{missingDescriptions.join("、")}，请补充资料或缩小目标后重试。</p>}
          {missingComponents.length > 0 && <p>缺失要点或前提：{missingComponents.join("、")}</p>}
          {(pack.conflicting_component_ids?.length ?? 0) > 0 && <p role="status">来源存在冲突，相关要点待确认，未作为完整交付。</p>}
          {(progress?.web ?? []).map((event, index) => (
            <p key={index} role="status">{webNotices[event.reason ?? ""] ?? (
              event.status === "unavailable" ? "联网补证失败，未将故障解释为资料不存在。" :
              event.status === "budget_exceeded" ? "联网额度已达上限，已停止补证。" :
              event.status === "ok" ? "已获取公开正文；来源和事实仍需核对。" : "未取得可用的公开正文，保留缺失证据。")}</p>
          ))}
          {constructedExample && <p>推演中的数组或图为教学构造例子，计算状态由程序产生，非课件原始例子。</p>}
          {audit?.status === "stale_after_frame_edit" && <p role="status">编辑后的事实证据已过期，请重新核验后导出视频。</p>}
          {(Array.isArray(pack.facts) ? pack.facts : []).slice(0, 24).map((fact) => (
            <details key={fact.fact_id} className="rounded border border-[var(--border)] p-2">
              <summary className="cursor-pointer">{fact.statement}</summary>
              {fact.premises?.length ? <p className="mt-1">适用前提：{fact.premises.join("；")}</p> : null}
              {(fact.evidence_refs ?? []).map((ref, index) => (
                <blockquote key={`${ref.locator}-${index}`} className="mt-2 border-l-2 pl-2">
                  <p>{ref.title} · {ref.locator}</p>
                  {ref.source_url?.startsWith("https://") && <a href={ref.source_url} target="_blank" rel="noopener noreferrer" className="underline">网页原文</a>}
                  {ref.web_snapshot?.fetched_at && <p>获取时间：{ref.web_snapshot.fetched_at} · 引用按已保存正文快照核验</p>}
                  <p className="whitespace-pre-wrap text-[var(--muted-foreground)]">{ref.quote}</p>
                </blockquote>
              ))}
            </details>
          ))}
        </div>
      )}
      {sources.length === 0 ? (
        <p className="mt-1 text-[var(--muted-foreground)]">
          {citationRejected || generationFailed ? "引用未核验的内容暂不可使用，请查看核验诊断后补充证据或重新生成。" : pack ? "没有取得可核验的正文证据，本次教学任务尚未完成。" : selectedOnly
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
                {source.scope === "web" && <span> · 公开网络来源 · 获取时间 {source.web_snapshot?.fetched_at ?? "未知"}</span>}
              </li>
            );
          })}
        </ul>
      )}
      </details>
    </section>
  );
}
