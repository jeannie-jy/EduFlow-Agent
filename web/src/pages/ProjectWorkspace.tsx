/**
 * 统一项目工作区 — 三步流程（select → plan → results）。
 *
 * GET /app/project/:id
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useSearchParams, useNavigate, Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { toUserFacingError } from "@/lib/user-facing-error";
import {
  ArrowLeft,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Sparkles,
  RefreshCw,
  Upload,
  Loader2,
  Trash2,
} from "lucide-react";
import {
  getProject,
  createProject,
  deleteProject,
  startGeneration,
  cancelGeneration,
  forgetProjectStream,
  streamFromUrl,
  approvePlan,
  rejectPlan,
  resumeProjectStream,
  discoverProjectStream,
  listModules,
  type ProjectDetailResponse,
  type SSEProgressEvent,
  type SSEOptions,
  type SSEWaitingApprovalEvent,
  type SSEModuleStartEvent,
  type SSEModuleDoneEvent,
  type SSEModuleErrorEvent,
  type ModuleInfo,
  NetworkError,
  ApiError,
  listMaterials,
  uploadMaterial,
  parseMaterial,
  getMaterialParseStatus,
  deleteMaterial,
  listTeacherLibrary,
  enableTeacherLibrary,
  queueMaterialIndex,
  queueMaterialEmbedding,
  retryMaterialIndex,
  getMaterialIndexStatus,
  listProjectLibraryMaterials,
  attachLibraryMaterial,
  detachLibraryMaterial,
  type MaterialItem,
} from "@/services";
import { recordModelProcessingConsent } from "@/services/account";
import { ModuleSelector } from "@/features/modules/ModuleSelector";
import { ModuleProgress, type ModuleProgressItem } from "@/features/modules/ModuleProgress";
import { ModuleResultsPanel } from "@/features/modules/ModuleResultsPanel";
import { StepIndicator, type StepId } from "@/components/workbench/StepIndicator";

// ============================================================================
// 步骤类型（替代 Tab）
// ============================================================================

type SSEPhase = "idle" | "connecting" | "planning" | "waiting_approval" | "generating" | "validating" | "reviewing" | "done" | "error";

const MATERIAL_PARSE_POLL_INTERVAL_MS = 1000;
const MATERIAL_INDEX_MAX_POLLS = 660;

function materialJobError(code: string | null | undefined): string {
  const labels: Record<string, string> = {
    material_dependency_missing: "解析组件缺失，请检查服务部署",
    material_ocr_no_text: "OCR 未识别到文字，请检查扫描件清晰度",
    material_no_extractable_text: "资料中没有可提取文字",
    material_corrupt_or_oversized: "文件损坏或内容不受支持",
    material_result_too_large: "解析结果超过支持上限",
    material_index_too_large: "资料内容超过索引上限",
    material_parse_timeout: "解析超时，可稍后重试",
    material_embedding_consent_required: "语义索引需要单独授权",
    material_embedding_content_changed: "课件内容已变化，请重新确认语义索引授权",
    material_embedding_chunk_limit: "课件片段数超过本次授权上限，未调用 Embedding",
    material_embedding_failed_requires_confirmation: "语义索引失败；可能已有部分费用，请检查模型连接后重新授权，不会自动付费重试",
  };
  return code ? labels[code] ?? code : "课件解析失败";
}

function materialStatusLabel(status: MaterialItem["status"]): string {
  if (status === "uploaded") return "待解析";
  if (status === "parse_queued") return "解析中";
  if (status === "parsed") return "已解析";
  return "解析失败";
}

function formatMaterialSize(sizeBytes: number): string {
  if (sizeBytes < 1024) return `${sizeBytes} B`;
  if (sizeBytes < 1024 * 1024) return `${(sizeBytes / 1024).toFixed(1)} KB`;
  return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function ProjectWorkspace() {
  const { projectId } = useParams<{ projectId: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const isNew = projectId === "_new";
  const realIdRef = useRef<string | null>(null);

  const [project, setProject] = useState<ProjectDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [currentStep, setCurrentStep] = useState<StepId>("select");
  const [completedSteps, setCompletedSteps] = useState<StepId[]>([]);
  const [title, setTitle] = useState("");
  const [topic, setTopic] = useState("");

  // 加载 / 刷新项目
  const refreshProject = useCallback(async () => {
    if (!projectId || isNew) return;
    try {
      const data = await getProject(projectId);
      setProject(data);
    } catch { /* ignore */ }
  }, [projectId, isNew]);

  useEffect(() => {
    if (isNew) {
      setLoading(false);
      const t = searchParams.get("template") ?? "";
      if (t) setTopic(`讲解 ${t}，包括核心概念、工作原理和典型示例。`);
      return;
    }
    if (!projectId) return;
    setLoading(true);
    refreshProject().finally(() => setLoading(false));
  }, [projectId, isNew, refreshProject, searchParams]);

  // 确定初始步骤
  useEffect(() => {
    if (isNew) return;
    if (!project?.status) return;
    // The persisted project status is the source of truth for workflow
    // navigation. A completed project may legitimately have no successful
    // module outputs (for example, every selected module failed, or an older
    // project only persisted its teaching plan). In that case the results
    // panel must explain the empty state instead of silently sending the user
    // back to step one while the header still says “已完成”.
    if (project.status === "done" || project.status === "partial" || project.status === "review_pending" ||
        (project.status === "failed" && Object.keys(project.dsl?.module_errors ?? {}).length > 0)) {
      setCurrentStep("results");
      setCompletedSteps(["select", "plan"]);
    } else {
      setCurrentStep("select");
      setCompletedSteps([]);
    }
  }, [project?.status, isNew]);

  // Step 3 时替换 URL（新建模式）
  useEffect(() => {
    if (currentStep === "results" && realIdRef.current && isNew) {
      navigate(`/app/project/${realIdRef.current}`, { replace: true });
    }
  }, [currentStep, isNew, navigate]);

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="w-full max-w-2xl space-y-4">
          <Skeleton className="h-8 w-1/3" />
          <Skeleton className="h-6 w-full" />
          <Skeleton className="h-64 w-full rounded-xl" />
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-full flex-col">
      {/* 顶部栏 */}
      <header className="flex shrink-0 items-center justify-between gap-3 border-b px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-3">
          <Link to="/app" className="text-muted-foreground hover:text-foreground shrink-0">
            <ArrowLeft size={17} />
          </Link>
          <h1 className="text-sm font-semibold truncate">
            {project?.title ?? "项目"}
          </h1>
          {project?.status && (
            <Badge variant="outline" className="shrink-0 text-[10px]">
              {project.status === "done" ? "已完成" :
               project.status === "partial" ? "部分完成" :
               project.status === "review_pending" ? "成果待核对" :
               project.status === "failed" ? "生成失败" :
               project.status === "draft" ? "草稿" :
               project.status === "planning" ? "规划中" :
               project.status === "generating" ? "生成中" :
               project.status === "reviewing" ? "校验中" : project.status}
            </Badge>
          )}
        </div>

        {/* 右侧快捷操作 */}
        <div className="flex items-center gap-1.5 shrink-0" />
      </header>

      {/* 步骤指示器 */}
      <StepIndicator current={currentStep} completed={completedSteps} />

      {/* 内容区 */}
      <div className="flex-1">
        {projectId && currentStep === "results" && (
          <ModuleResultsPanel
            project={project}
            onRefreshProject={refreshProject}
            onNavigateTab={(step) => setCurrentStep(step as StepId)}
          />
        )}
        {projectId && currentStep !== "results" && (
          <PlanTabContent
            projectId={projectId}
            project={project}
            currentStep={currentStep}
            onStepChange={(step: StepId) => {
              setCurrentStep(step);
              if (step === "plan") setCompletedSteps((p) => [...new Set<StepId>([...p, "select"])]);
              if (step === "results") setCompletedSteps((p) => [...new Set<StepId>([...p, "select", "plan"])]);
            }}
            onDone={() => {
              void refreshProject().then(() => {
                setCurrentStep("results");
                setCompletedSteps(["select", "plan"]);
              });
            }}
            isNew={isNew}
            title={title}
            topic={topic}
            setTitle={setTitle}
            setTopic={setTopic}
            onCreated={(realId) => { realIdRef.current = realId; }}
            refreshProject={refreshProject}
          />
        )}
      </div>
    </div>
  );
}

// ============================================================================
// Tab: 计划（原 PlanConfirm）— 三步流程中的 select + plan 步骤
// ============================================================================

function PlanTabContent({ projectId, project, currentStep, onStepChange, onDone, isNew, title, topic, setTitle, setTopic, onCreated, refreshProject }: {
  projectId: string;
  project: ProjectDetailResponse | null;
  currentStep: StepId;
  onStepChange: (step: StepId) => void;
  onDone: () => void;
  isNew: boolean;
  title: string;
  topic: string;
  setTitle: (v: string) => void;
  setTopic: (v: string) => void;
  onCreated?: (realId: string | null) => void;
  refreshProject?: () => Promise<void>;
}) {
  const realIdRef = useRef<string | null>(null);
  const [phase, setPhase] = useState<SSEPhase>("idle");
  const [progress, setProgress] = useState(0);
  const [message, setMessage] = useState("");
  const approvalIdentityRef = useRef<{ approval_id: string; plan_digest: string } | undefined>(undefined);
  const [teachingPlan, setTeachingPlan] = useState<Record<string, unknown> | null>(null);
  const [qualityReport, setQualityReport] = useState<Record<string, unknown> | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [allowMaterialModelProcessing, setAllowMaterialModelProcessing] = useState(false);
  const [materials, setMaterials] = useState<MaterialItem[]>([]);
  const [showExistingMaterials, setShowExistingMaterials] = useState(false);
  const [uploadedMaterialIds, setUploadedMaterialIds] = useState<string[]>([]);
  const [parseTasks, setParseTasks] = useState<Record<string, { status: string; error?: string; disconnected?: boolean }>>({});
  const [selectedMaterialIds, setSelectedMaterialIds] = useState<string[]>([]);
  const [selectedLibraryIds, setSelectedLibraryIds] = useState<string[]>([]);
  const [linkedLibraryIds, setLinkedLibraryIds] = useState<string[]>([]);
  const [libraryIndexStatus, setLibraryIndexStatus] = useState<Record<string, string>>({});
  const [libraryIndexErrors, setLibraryIndexErrors] = useState<Record<string, string | null>>({});
  const [libraryRebuildStatus, setLibraryRebuildStatus] = useState<Record<string, { status: string; error: string | null }>>({});
  const [indexingMaterialId, setIndexingMaterialId] = useState<string | null>(null);
  const [materialsOnly, setMaterialsOnly] = useState(false);
  const [allowWebSearch, setAllowWebSearch] = useState(isNew);
  const [materialError, setMaterialError] = useState<string | null>(null);
  const [uploadingMaterial, setUploadingMaterial] = useState(false);
  const [removingMaterialId, setRemovingMaterialId] = useState<string | null>(null);
  const materialInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const startedRef = useRef(false);
  const generationAttemptRef = useRef(0);
  const resumeAttemptedRef = useRef(false);
  const timeoutRef = useRef<ReturnType<typeof setTimeout>>();
  const [cancelling, setCancelling] = useState(false);

  // 模块选择状态（Phase A）
  const [availableModules, setAvailableModules] = useState<ModuleInfo[]>([]);
  const [selectedModules, setSelectedModules] = useState<string[]>([
    "mindmap", "cards", "quiz", "comparison", "misconception", "pathway", "sandbox",
    "interactive_demo", "video",
  ]);
  const [moduleStatuses, setModuleStatuses] = useState<Map<string, ModuleProgressItem>>(new Map());

  // 加载可用模块列表（idle 阶段）
  useEffect(() => {
    if (!projectId) return;
    listModules(projectId)
      .then((res) => setAvailableModules(res.modules))
      .catch(() => {
        // 回退：硬编码模块列表（保证至少基本模块可用）
        setAvailableModules([
          { module_id: "mindmap", display_name: "思维导图", description: "知识概念导图", icon: "mindmap", category: "visual", priority: 1, estimated_seconds: 15 },
          { module_id: "cards", display_name: "知识卡片", description: "概念知识卡片", icon: "cards", category: "visual", priority: 2, estimated_seconds: 20 },
          { module_id: "interactive_demo", display_name: "交互推演", description: "知识互动体验", icon: "play", category: "interactive", priority: 3, estimated_seconds: 40 },
          { module_id: "quiz", display_name: "小练习", description: "自动生成练习题", icon: "quiz", category: "interactive", priority: 4, estimated_seconds: 25 },
          { module_id: "comparison", display_name: "对比分析", description: "按当前主题生成多维度对比", icon: "comparison", category: "visual", priority: 5, estimated_seconds: 30 },
          { module_id: "video", display_name: "教学视频", description: "生成教学视频", icon: "video", category: "export", priority: 6, estimated_seconds: 120 },
          { module_id: "misconception", display_name: "常见误区", description: "识别并澄清常见误解", icon: "misconception", category: "visual", priority: 7, estimated_seconds: 30 },
          { module_id: "pathway", display_name: "学习路径", description: "生成循序渐进的学习路径", icon: "pathway", category: "visual", priority: 8, estimated_seconds: 30 },
          { module_id: "sandbox", display_name: "代码沙箱", description: "提供可运行的代码实验", icon: "sandbox", category: "interactive", priority: 9, estimated_seconds: 45 },
        ]);
      });
  }, [projectId]);

  useEffect(() => {
    let cancelled = false;
    listTeacherLibrary().then((res) => {
      if (cancelled) return;
      const known = new Set(res.items.map((item) => item.id));
      setMaterials((current) => current.map((item) => (
        known.has(item.id) ? { ...item, is_library: true } : item
      )));
      setLibraryIndexStatus(Object.fromEntries(
        res.items.map((item) => [
          item.id,
          item.index_status === "published" ? "published" : item.job_status || item.index_status,
        ]),
      ));
      setLibraryIndexErrors(Object.fromEntries(res.items.map((item) => [
        item.id, item.job_status === "failed" ? item.index_error : null,
      ])));
      setLibraryRebuildStatus(Object.fromEntries(res.items.map((item) => [
        item.id, { status: item.rebuild_status || "not_started", error: item.rebuild_error || null },
      ])));
    }).catch(() => { /* A missing session must not block ordinary uploads. */ });
    return () => { cancelled = true; };
  }, [projectId]);

  useEffect(() => {
    if (isNew || !projectId) return;
    let cancelled = false;
    listProjectLibraryMaterials(projectId).then((res) => {
      if (cancelled) return;
      const ids = res.items.map((item) => item.material_id);
      setSelectedLibraryIds(ids);
      setLinkedLibraryIds(ids);
    }).catch(() => { /* The project may not have linked materials yet. */ });
    return () => { cancelled = true; };
  }, [isNew, projectId]);

  useEffect(() => {
    setShowExistingMaterials(false);
    setUploadedMaterialIds([]);
    setSelectedMaterialIds([]);
    setSelectedLibraryIds([]);
    setLinkedLibraryIds([]);
  }, [projectId]);

  // 账户历史用于显式复用；不自动显示为每个推演的课件。
  useEffect(() => {
    let cancelled = false;
    listMaterials()
      .then((res) => {
        if (!cancelled) setMaterials(res.items);
      })
      .catch(() => {
        // 课件是可选能力，列表加载失败不应阻塞普通主题生成。
      });
    return () => { cancelled = true; };
  }, [projectId]);

  // 历史项目重新打开时恢复之前选入的材料 ID。
  useEffect(() => {
    if (isNew || !project?.dsl) return;
    const constraints = project.dsl.constraints;
    if (!constraints || typeof constraints !== "object") return;
    const ids = (constraints as { material_ids?: unknown }).material_ids;
    if (Array.isArray(ids)) {
      setSelectedMaterialIds(ids.filter((id): id is string => typeof id === "string"));
    }
    setMaterialsOnly((constraints as { knowledge_scope?: unknown }).knowledge_scope === "selected_materials");
    setAllowWebSearch((constraints as { allow_web_search?: unknown }).allow_web_search === true);
  }, [isNew, project?.dsl]);

  const handleIndexLibraryMaterial = useCallback(async (id: string, retry = false, embed = false) => {
    if (embed && !window.confirm("启用语义索引会将本课件的文本发送给你在模型接入中启用的 text-embedding-v4，可能产生费用。本次最多处理 128 个片段；失败后不会自动付费重试。是否授权？")) return;
    setMaterialError(null);
    setIndexingMaterialId(id);
    try {
      if (!retry) await enableTeacherLibrary(id);
      setMaterials((current) => current.map((item) => (
        item.id === id ? { ...item, is_library: true } : item
      )));
      const queued = embed ? await queueMaterialEmbedding(id) : retry ? await retryMaterialIndex(id) : await queueMaterialIndex(id);
      setLibraryIndexErrors((current) => ({ ...current, [id]: null }));
      setLibraryIndexStatus((current) => ({ ...current, [id]: queued.status }));
      if (queued.status === "completed") {
        setLibraryIndexStatus((current) => ({ ...current, [id]: "published" }));
        return;
      }
      for (let attempt = 0; attempt < MATERIAL_INDEX_MAX_POLLS; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, MATERIAL_PARSE_POLL_INTERVAL_MS));
        const status = await getMaterialIndexStatus(id);
        setLibraryIndexStatus((current) => ({
          ...current, [id]: status.status === "completed" ? "published" : status.status,
        }));
        if (status.status === "completed") return;
        if (status.status === "failed") {
          setLibraryIndexErrors((current) => ({ ...current, [id]: status.error_class }));
          throw new Error(materialJobError(status.error_class));
        }
      }
      setMaterialError("资料索引仍在后台运行，请稍后刷新查看状态");
    } catch (err) {
      setMaterialError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "资料索引失败");
    } finally {
      setIndexingMaterialId(null);
    }
  }, []);

  const updateMaterialStatus = useCallback((id: string, status: MaterialItem["status"]) => {
    setMaterials((current) => current.map((material) => (
      material.id === id ? { ...material, status } : material
    )));
  }, []);

  const pendingParseKey = materials.filter((item) => item.status === "parse_queued").map((item) => item.id).sort().join(",");
  useEffect(() => {
    if (!pendingParseKey) return;
    let cancelled = false;
    let polling = false;
    const poll = async () => {
      if (polling) return;
      polling = true;
      await Promise.all(pendingParseKey.split(",").map(async (id) => {
        try {
          const task = await getMaterialParseStatus(id);
          if (cancelled) return;
          setParseTasks((current) => ({ ...current, [id]: {
            status: task.status,
            error: task.status === "failed" || task.status === "cancelled" ? materialJobError(task.error_code) : undefined,
          } }));
          if (task.status === "completed") {
            updateMaterialStatus(id, "parsed");
            setLibraryRebuildStatus((current) => ({ ...current, [id]: { status: "completed", error: null } }));
          }
          else if (task.status === "failed" || task.status === "cancelled") updateMaterialStatus(id, "parse_failed");
          else if (task.status === "not_started") updateMaterialStatus(id, "uploaded");
        } catch {
          if (!cancelled) setParseTasks((current) => ({ ...current, [id]: {
            ...current[id], status: current[id]?.status ?? "queued", disconnected: true,
          } }));
        }
      }));
      polling = false;
    };
    const timer = setInterval(() => void poll(), MATERIAL_PARSE_POLL_INTERVAL_MS);
    return () => { cancelled = true; clearInterval(timer); };
  }, [pendingParseKey, updateMaterialStatus]);

  const currentMaterialIds = new Set([...uploadedMaterialIds, ...selectedMaterialIds, ...selectedLibraryIds, ...linkedLibraryIds]);
  const visibleMaterials = materials.filter((item) => showExistingMaterials || currentMaterialIds.has(item.id));
  const existingMaterialCount = materials.filter((item) => !currentMaterialIds.has(item.id)).length;

  const handleParseMaterial = useCallback(async (id: string) => {
    setMaterialError(null);
    updateMaterialStatus(id, "parse_queued");
    setParseTasks((current) => ({ ...current, [id]: { status: "queued" } }));
    try {
      const parse = await parseMaterial(id);
      if (parse.status === "done" || parse.status === "completed") {
        updateMaterialStatus(id, "parsed");
        setLibraryRebuildStatus((current) => ({ ...current, [id]: { status: "completed", error: null } }));
        return true;
      }
      if (!parse.job_id) throw new Error("课件解析任务未创建");
      updateMaterialStatus(id, "parse_queued");
      setParseTasks((current) => ({ ...current, [id]: { status: parse.status } }));
      return true;
    } catch (err) {
      updateMaterialStatus(id, "parse_failed");
      setParseTasks((current) => ({ ...current, [id]: { status: "failed", error: err instanceof Error ? err.message : "课件解析失败" } }));
      setLibraryRebuildStatus((current) => ({ ...current, [id]: { status: "failed", error: err instanceof Error ? err.message : null } }));
      setMaterialError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "课件解析失败");
      return false;
    }
  }, [updateMaterialStatus]);

  const handleMaterialUpload = useCallback(async (file: File) => {
    setMaterialError(null);
    setUploadingMaterial(true);
    try {
      const uploaded = await uploadMaterial(file);
      const material: MaterialItem = { ...uploaded, status: "uploaded" };
      setUploadedMaterialIds((current) => [...current, material.id]);
      setMaterials((current) => [material, ...current.filter((item) => item.id !== material.id)]);
      void handleParseMaterial(material.id).then((parsed) => {
        if (parsed) setSelectedMaterialIds((current) => current.includes(material.id) ? current : [...current, material.id]);
      });
    } catch (err) {
      setMaterialError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "课件上传失败");
    } finally {
      setUploadingMaterial(false);
    }
  }, [handleParseMaterial]);

  const handleRemoveMaterial = useCallback(async (id: string) => {
    setMaterialError(null);
    setRemovingMaterialId(id);
    try {
      await deleteMaterial(id);
      setMaterials((current) => current.filter((material) => material.id !== id));
      setSelectedMaterialIds((current) => current.filter((materialId) => materialId !== id));
      setSelectedLibraryIds((current) => current.filter((materialId) => materialId !== id));
      setLinkedLibraryIds((current) => current.filter((materialId) => materialId !== id));
      setLibraryIndexStatus((current) => {
        const next = { ...current };
        delete next[id];
        return next;
      });
    } catch (err) {
      setMaterialError(err instanceof ApiError ? err.message : err instanceof Error ? err.message : "课件删除失败");
    } finally {
      setRemovingMaterialId(null);
    }
  }, []);

  // 连接超时检测：LLM 调用可能较慢，60 秒内无进展 → 报错
  const resetTimeout = useCallback(() => {
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    timeoutRef.current = setTimeout(() => {
      setPhase((prev) => {
        if (prev === "connecting" || prev === "planning" || prev === "generating") {
          setErrorMsg("连接超时，请确认后端服务已启动（http://localhost:8000）");
          return "error";
        }
        return prev;
      });
    }, 60000);
  }, []);

  useEffect(() => {
    return () => { if (timeoutRef.current) clearTimeout(timeoutRef.current); };
  }, []);

  const discardCreatedProject = useCallback(async (id: string) => {
    forgetProjectStream(id);
    try {
      await cancelGeneration(id);
    } catch {
      // Deleting the transient project below is authoritative and also
      // cascades its durable streams. Keep going if cancellation raced it.
    }
    await deleteProject(id);
    if (realIdRef.current === id) realIdRef.current = null;
    onCreated?.(null);
  }, [onCreated]);

  useEffect(() => {
    if (isNew || resumeAttemptedRef.current || !project?.status) return;
    if (!new Set(["planning", "generating", "reviewing"]).has(project.status)) return;
    resumeAttemptedRef.current = true;
    startedRef.current = true;
    setPhase("connecting");
    setMessage("正在恢复生成进度…");
    approvalIdentityRef.current = project.plan_approval;
    setTeachingPlan((project.teaching_plan as Record<string, unknown> | null) ?? null);
    onStepChange("plan");

    const streamOptions: SSEOptions = {
      onProgress: (event: SSEProgressEvent) => {
        setProgress(event.pct);
        setMessage(event.message || "正在恢复生成进度…");
        if (event.teaching_plan) setTeachingPlan(event.teaching_plan as Record<string, unknown>);
        if (event.phase === "planning") setPhase("planning");
        else if (event.phase === "validating" || event.phase === "quality") setPhase("validating");
        else setPhase("generating");
      },
      onWaitingApproval: (event: SSEWaitingApprovalEvent) => {
        approvalIdentityRef.current = event.approval_id && event.plan_digest
          ? { approval_id: event.approval_id, plan_digest: event.plan_digest } : undefined;
        setPhase("waiting_approval");
        setProgress(event.pct);
        setMessage(event.message);
        if (event.teaching_plan) setTeachingPlan(event.teaching_plan as Record<string, unknown>);
      },
      onModuleStart: (event: SSEModuleStartEvent) => {
        setPhase("reviewing");
        setProgress(event.pct);
        setMessage(event.message);
        setModuleStatuses((current) => new Map(current).set(event.module_id, {
          module_id: event.module_id,
          display_name: event.display_name,
          status: "running",
        }));
      },
      onModuleDone: (event: SSEModuleDoneEvent) => {
        setProgress(event.pct);
        setModuleStatuses((current) => new Map(current).set(event.module_id, {
          module_id: event.module_id,
          display_name: event.display_name,
          status: "done",
        }));
      },
      onModuleError: (event: SSEModuleErrorEvent) => {
        setProgress(event.pct);
        setModuleStatuses((current) => new Map(current).set(event.module_id, {
          module_id: event.module_id,
          display_name: event.display_name ?? event.module_id,
          status: "error",
          error: event.error,
        }));
      },
      onDone: async (event) => {
        setPhase("done");
        setProgress(100);
        setMessage("生成完成");
        if (event.quality_report) setQualityReport(event.quality_report as Record<string, unknown>);
        if (refreshProject) await refreshProject();
        onStepChange("results");
        onDone();
      },
      onError: (event) => {
        setPhase("error");
        setErrorMsg(event.message || "恢复生成流失败，请重试");
      },
    };

    let cancelled = false;
    let connection = resumeProjectStream(projectId, streamOptions);

    if (!connection) {
      if (project.status === "planning" && project.teaching_plan) {
        startedRef.current = false;
        setPhase("waiting_approval");
        setMessage("教学计划已生成，等待确认");
      } else {
        void discoverProjectStream(projectId, streamOptions)
          .then((discovered) => {
            if (cancelled) {
              discovered?.close();
              return;
            }
            connection = discovered;
            if (discovered) return;
            startedRef.current = false;
            setPhase("error");
            setErrorMsg("未找到可恢复的生成会话，请重新开始生成");
          })
          .catch(() => {
            if (cancelled) return;
            startedRef.current = false;
            setPhase("error");
            setErrorMsg("查询可恢复生成会话失败，请稍后重试");
          });
      }
    }
    return () => {
      cancelled = true;
      connection?.close();
    };
  }, [isNew, project?.status, project?.teaching_plan, projectId, onDone, onStepChange, refreshProject]);

  const handleStart = useCallback(async (selected: string[]) => {
    if (startedRef.current) return;
    const attempt = ++generationAttemptRef.current;
    if (materialsOnly && (
      !allowMaterialModelProcessing || selectedLibraryIds.length === 0
      || selectedLibraryIds.some((id) => libraryIndexStatus[id] !== "published")
    )) {
      setErrorMsg("仅依据指定资料需要授权模型处理，并至少选入一份已索引的资料");
      return;
    }
    if (allowMaterialModelProcessing && !materialsOnly) {
      const pendingMaterial = selectedMaterialIds.some((id) => (
        materials.find((material) => material.id === id)?.status !== "parsed"
      ));
      if (pendingMaterial) {
        setErrorMsg("请等待选中的课件解析完成后再生成");
        return;
      }
    }
    startedRef.current = true;
    setSelectedModules(selected);
    setPhase("connecting");
    setErrorMsg(null);
    resetTimeout();

    let effectiveProjectId = projectId;
    const effectiveMaterialIds = materialsOnly ? [] : selectedMaterialIds;

    if (isNew) {
      try {
        const finalTitle = title.trim() || topic.trim().slice(0, 30) || "未命名推演";
        const res = await createProject({
          title: finalTitle,
          input_content: topic.trim(),
          audience: "undergraduate_cs",
          difficulty: "intermediate",
          constraints: {
            allow_material_model_processing: allowMaterialModelProcessing,
            material_ids: effectiveMaterialIds,
            knowledge_scope: materialsOnly ? "selected_materials" : "open",
            allow_web_search: !materialsOnly && allowWebSearch,
          },
        });
        effectiveProjectId = res.id;
        realIdRef.current = res.id;
        onCreated?.(res.id);
        if (attempt !== generationAttemptRef.current) {
          try {
            await discardCreatedProject(res.id);
          } catch (err) {
            setPhase("error");
            setErrorMsg(err instanceof Error ? err.message : "取消后清理临时推演失败");
          }
          return;
        }
      } catch (err) {
        if (attempt !== generationAttemptRef.current) return;
        setPhase("idle");
        startedRef.current = false;
        setErrorMsg(err instanceof NetworkError ? "无法连接到服务器" : err instanceof ApiError ? err.message : "创建失败，请重试");
        return;
      }
    }

    onStepChange("plan");

    try {
      if (allowMaterialModelProcessing) {
        try {
          await recordModelProcessingConsent();
        } catch (err) {
          // Anonymous local-development mode predates the account consent
          // endpoint; production auth-required deployments still fail closed.
          if (!(err instanceof ApiError && err.status === 401)) throw err;
        }
      }
      if (effectiveProjectId) {
        for (const id of linkedLibraryIds.filter((item) => !selectedLibraryIds.includes(item))) {
          await detachLibraryMaterial(id, effectiveProjectId);
        }
        for (const id of selectedLibraryIds.filter((item) => !linkedLibraryIds.includes(item))) {
          await attachLibraryMaterial(id, effectiveProjectId);
        }
        setLinkedLibraryIds([...selectedLibraryIds]);
      }
      const generation = await startGeneration(
        effectiveProjectId,
        "modules",
        selected,
        {
          allow_material_model_processing: allowMaterialModelProcessing,
          material_ids: effectiveMaterialIds,
          knowledge_scope: materialsOnly ? "selected_materials" : "open",
          allow_web_search: !materialsOnly && allowWebSearch,
        },
      );
      if (attempt !== generationAttemptRef.current) {
        if (isNew && effectiveProjectId) {
          try {
            await discardCreatedProject(effectiveProjectId);
          } catch (err) {
            setPhase("error");
            setErrorMsg(err instanceof Error ? err.message : "取消后清理临时推演失败");
          }
        }
        return;
      }
      abortRef.current?.abort();
      abortRef.current = new AbortController();

      streamFromUrl(generation.stream_url, {
        signal: abortRef.current.signal,
        onProgress: (event: SSEProgressEvent) => {
          if (timeoutRef.current) clearTimeout(timeoutRef.current);
          setProgress(event.pct);
          setMessage(event.message);
          if (event.phase === "planning") {
            setPhase("planning");
            if (event.teaching_plan) setTeachingPlan(event.teaching_plan as Record<string, unknown>);
          } else if (event.phase === "generating" || event.phase === "knowledge" || event.phase === "coder") {
            setPhase("generating");
          } else if (event.phase === "validating" || event.phase === "quality") {
            setPhase("validating");
          }
        },
        onWaitingApproval: (event: SSEWaitingApprovalEvent) => {
        approvalIdentityRef.current = event.approval_id && event.plan_digest
          ? { approval_id: event.approval_id, plan_digest: event.plan_digest } : undefined;
          if (timeoutRef.current) clearTimeout(timeoutRef.current);
          setPhase("waiting_approval");
          setProgress(event.pct);
          setMessage(event.message);
          if (event.teaching_plan) setTeachingPlan(event.teaching_plan as Record<string, unknown>);
        },
        onDone: async (event) => {
          setPhase("done");
          setProgress(100);
          setMessage("生成完成");
          if (event.quality_report) setQualityReport(event.quality_report as Record<string, unknown>);
          if (refreshProject) await refreshProject();
          onStepChange("results");
          onDone();
        },
        onError: (event) => {
          setPhase("error");
          setErrorMsg(event.message || "生成过程中发生错误");
        },
      });
    } catch (err) {
      if (attempt !== generationAttemptRef.current) return;
      setPhase("idle");
      startedRef.current = false;
      if (err instanceof NetworkError) setErrorMsg("无法连接到服务器");
      else setErrorMsg(err instanceof Error ? err.message : "生成启动失败");
    }
  }, [projectId, onDone, isNew, title, topic, onStepChange, onCreated, refreshProject, resetTimeout, allowMaterialModelProcessing, selectedMaterialIds, selectedLibraryIds, linkedLibraryIds, libraryIndexStatus, materialsOnly, allowWebSearch, materials, discardCreatedProject]);

  const handleCancelGeneration = useCallback(async () => {
    generationAttemptRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    if (timeoutRef.current) clearTimeout(timeoutRef.current);

    const effectiveProjectId = realIdRef.current || (!isNew ? projectId : null);
    setCancelling(true);
    setErrorMsg(null);
    try {
      if (effectiveProjectId) {
        if (isNew) {
          await discardCreatedProject(effectiveProjectId);
        } else {
          forgetProjectStream(effectiveProjectId);
          await cancelGeneration(effectiveProjectId);
        }
      }
      setTeachingPlan(null);
      setQualityReport(null);
      setModuleStatuses(new Map());
      setProgress(0);
      setMessage("");
      setPhase("idle");
      startedRef.current = false;
      onStepChange("select");
    } catch (err) {
      setPhase("error");
      setErrorMsg(
        err instanceof NetworkError
          ? "取消生成失败，无法连接到服务器"
          : err instanceof Error
            ? err.message
            : "取消生成失败，请重试",
      );
    } finally {
      setCancelling(false);
    }
  }, [discardCreatedProject, isNew, onStepChange, projectId]);

  useEffect(() => {
    return () => { abortRef.current?.abort(); };
  }, []);

  // ── 审批操作 ─────────────────────────────────────────────────
  const handleApprove = useCallback(async () => {
    const pid = realIdRef.current || projectId;
    if (!pid) return;
    try {
      const res = await approvePlan(pid, selectedModules.length > 0 ? selectedModules : undefined, approvalIdentityRef.current);
      setPhase("reviewing");
      setErrorMsg(null);
      abortRef.current?.abort();
      abortRef.current = new AbortController();
      streamFromUrl(res.stream_url, {
        signal: abortRef.current.signal,
        onModuleStart: (event: SSEModuleStartEvent) => {
          setModuleStatuses((prev) => {
            const next = new Map(prev);
            const existing = next.get(event.module_id);
            if (existing) next.set(event.module_id, { ...existing, status: "running" });
            return next;
          });
          setMessage(event.message);
          setProgress(event.pct);
        },
        onModuleDone: (event: SSEModuleDoneEvent) => {
          setModuleStatuses((prev) => {
            const next = new Map(prev);
            const existing = next.get(event.module_id);
            if (existing) next.set(event.module_id, { ...existing, status: "done" });
            return next;
          });
          setProgress(event.pct);
        },
        onModuleError: (event: SSEModuleErrorEvent) => {
          setModuleStatuses((prev) => {
            const next = new Map(prev);
            const existing = next.get(event.module_id);
            if (existing) next.set(event.module_id, { ...existing, status: "error", error: event.error });
            return next;
          });
          setProgress(event.pct);
        },
        onProgress: (event: SSEProgressEvent) => {
          setProgress(event.pct);
          setMessage(event.message);
        },
        onDone: async () => {
          setPhase("done");
          setProgress(100);
          setMessage("模块生成完成");
          if (refreshProject) await refreshProject();
          onStepChange("results");
          onDone();
        },
        onError: (event) => {
          setPhase("error");
          setErrorMsg(event.message || "模块生成失败");
        },
      });
    } catch (err) {
      setPhase("error");
      if (err instanceof NetworkError) setErrorMsg("无法连接到服务器");
      else setErrorMsg(err instanceof Error ? err.message : "批准失败");
    }
  }, [projectId, onDone, onStepChange, refreshProject, selectedModules]);

  const handleReject = useCallback(async (feedback: string) => {
    const pid = realIdRef.current || projectId;
    if (!pid) return;
    try {
      const res = await rejectPlan(pid, feedback, approvalIdentityRef.current);
      streamFromUrl(res.stream_url, {
        onDone: () => {},
        onError: () => {},
      });
      setPhase("planning");
      startedRef.current = false;
      setMessage("已返回修改，正在根据反馈重新规划...");
      onStepChange("plan");
    } catch (err) {
      if (err instanceof NetworkError) setErrorMsg("无法连接到服务器");
      else setErrorMsg(err instanceof Error ? err.message : "提交失败");
    }
  }, [onStepChange, projectId]);

  return (
    <div className="mx-auto max-w-3xl p-6">
      <h2 className="text-lg font-bold mb-1">
        {currentStep === "select" ? "选择模块" : currentStep === "plan" ? "教学计划" : "成果预览"}
      </h2>
      <p className="text-sm text-muted-foreground mb-6">{project?.title}</p>

      {phase === "idle" && (
        <div className="space-y-6">
          {errorMsg && (
            <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
              {errorMsg}
            </div>
          )}
          {isNew && (
            <div className="rounded-xl border border-[var(--border)] p-6">
              <h3 className="font-semibold mb-3">推演标题 *</h3>
              <input
                className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-4 py-3 text-sm"
                placeholder="例如：Dijkstra 最短路径算法"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
          )}
          <div className="rounded-xl border border-[var(--border)] p-6">
            <h3 className="font-semibold mb-3">输入教学主题</h3>
            <p className="text-sm text-muted-foreground mb-4">
              描述你想讲解的 CS 知识点，AI 将制定教学计划并生成所选产物
            </p>
            <textarea
              className="w-full rounded-lg border border-[var(--border)] bg-[var(--card)] px-4 py-3 text-sm resize-none"
              rows={3}
              placeholder="例如：Dijkstra 最短路径算法的工作原理和正确性证明"
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
            />
          </div>
          <div className="rounded-xl border border-[var(--border)] p-6">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h3 className="font-semibold mb-1">添加课件（可选）</h3>
                <p className="text-sm text-muted-foreground">
                  上传 PDF、PPTX、TXT、Markdown 或代码文件，解析后可选入本项目。
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="shrink-0 gap-2"
                disabled={uploadingMaterial}
                onClick={() => materialInputRef.current?.click()}
              >
                {uploadingMaterial ? <Loader2 size={15} className="animate-spin" /> : <Upload size={15} />}
                {uploadingMaterial ? "上传中…" : "上传课件"}
              </Button>
            </div>
            <input
              ref={materialInputRef}
              type="file"
              className="hidden"
              accept=".pdf,.pptx,.docx,.txt,.md,.py,.c,.java,.cpp"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void handleMaterialUpload(file);
              }}
            />

            {materialError && (
              <p role="alert" className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950 dark:text-red-300">
                {materialError}
              </p>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
              <span>默认显示本推演已选或刚上传的课件，已有课件需手动选入。</span>
              {(existingMaterialCount > 0 || showExistingMaterials) && (
                <Button type="button" variant="outline" size="sm" aria-expanded={showExistingMaterials}
                  onClick={() => setShowExistingMaterials((value) => !value)}>
                  {showExistingMaterials ? "收起已有课件" : `从已有课件选择（${existingMaterialCount}）`}
                </Button>
              )}
            </div>
            {visibleMaterials.length > 0 ? (
              <div className="mt-4 space-y-2">
                {visibleMaterials.map((material) => {
                  const selected = selectedMaterialIds.includes(material.id);
                  const canSelect = material.status === "parsed";
                  const task = parseTasks[material.id];
                  const parseStage = material.status === "parsed" ? 3 : task?.status === "running" ? 2 : 1;
                  const parseFailed = material.status === "parse_failed";
                  const parseMessage = task?.disconnected ? "暂时无法获取进度，将继续查询；任务未被标为失败"
                    : parseFailed ? task?.error || "解析失败，请重试"
                    : material.status === "parsed" ? "解析成功，可以选入本推演"
                    : material.status === "uploaded" ? "已上传，等待开始解析"
                    : task?.status === "running" ? "正在解析文本 / OCR（按需），完成后可选入"
                    : "已上传，等待后台解析服务领取任务";
                  return (
                    <div key={material.id} className="rounded-lg border border-[var(--border)] bg-[var(--card)] px-3 py-2">
                    <div className="flex items-center justify-between gap-3">
                      <label className="flex min-w-0 items-center gap-3">
                        <input
                          type="checkbox"
                          className="h-4 w-4 shrink-0"
                          checked={selected}
                          disabled={!canSelect}
                          onChange={() => setSelectedMaterialIds((current) => (
                            current.includes(material.id)
                              ? current.filter((id) => id !== material.id)
                              : [...current, material.id]
                          ))}
                        />
                        <span className="min-w-0">
                          <span className="block truncate text-sm font-medium">{material.filename}</span>
                          <span className="block text-xs text-muted-foreground">
                            {formatMaterialSize(material.size_bytes)} · {materialStatusLabel(material.status)}
                          </span>
                        </span>
                      </label>
                      <div className="flex shrink-0 items-center gap-1">
                        {(material.status === "uploaded" || material.status === "parse_failed") && (
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            disabled={uploadingMaterial}
                            onClick={() => void handleParseMaterial(material.id)}
                          >
                            解析
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`删除 ${material.filename}`}
                          disabled={removingMaterialId === material.id}
                          onClick={() => void handleRemoveMaterial(material.id)}
                        >
                          {removingMaterialId === material.id ? <Loader2 size={15} className="animate-spin" /> : <Trash2 size={15} />}
                        </Button>
                      </div>
                    </div>
                    <div className="mt-3 space-y-1">
                      <div role="progressbar" aria-label={`${material.filename}解析进度`}
                        aria-valuemin={0} aria-valuemax={3} aria-valuenow={parseFailed ? 1 : parseStage}
                        aria-valuetext={parseMessage} className="h-2 overflow-hidden rounded-full bg-[var(--muted)]">
                        <div className={`h-full rounded-full transition-all ${parseFailed ? "bg-red-500" : material.status === "parse_queued" ? "animate-pulse bg-[var(--primary)]" : "bg-[var(--primary)]"}`}
                          style={{ width: `${parseStage / 3 * 100}%` }} />
                      </div>
                      <div className="flex justify-between text-[10px] text-muted-foreground">
                        <span>1. 已上传 / 排队</span><span>2. 解析中</span><span>3. 完成</span>
                      </div>
                      <p role={parseFailed ? "alert" : "status"} className={`text-xs ${parseFailed ? "text-red-600" : "text-muted-foreground"}`}>
                        {parseMessage}
                      </p>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-3 border-t border-[var(--border)] pt-2 text-xs">
                      {libraryIndexStatus[material.id] === "published" ? (
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={selectedLibraryIds.includes(material.id)}
                            onChange={() => setSelectedLibraryIds((current) => (
                              current.includes(material.id)
                                ? current.filter((id) => id !== material.id)
                                : [...current, material.id]
                            ))}
                          />
                          选入资料库检索（可跨项目复用）
                        </label>
                      ) : (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={material.status !== "parsed" || indexingMaterialId !== null || !["pdf", "pptx", "docx", "md", "txt"].includes(material.type)}
                          onClick={() => void handleIndexLibraryMaterial(material.id, libraryIndexStatus[material.id] === "failed")}
                        >
                          {indexingMaterialId === material.id ? "索引中…" : libraryIndexStatus[material.id] === "failed" ? "重试关键词索引" : material.is_library ? "关键词索引（免费）" : "加入资料库并建立关键词索引"}
                        </Button>
                      )}
                      <Button type="button" variant="outline" size="sm"
                        disabled={material.status !== "parsed" || indexingMaterialId !== null || !["pdf", "pptx", "docx", "md", "txt"].includes(material.type)}
                        onClick={() => void handleIndexLibraryMaterial(material.id, false, true)}>
                        启用语义索引（需授权，可能收费）
                      </Button>
                      {libraryIndexStatus[material.id] && libraryIndexStatus[material.id] !== "published" && (
                        <span className="text-muted-foreground">索引状态：{({ queued: "排队中", running: "索引中", failed: "索引失败", draft: "待索引" } as Record<string, string>)[libraryIndexStatus[material.id]] || "待索引"}</span>
                      )}
                      {libraryIndexStatus[material.id] === "published" && libraryIndexErrors[material.id] && (
                        <Button type="button" variant="outline" size="sm" onClick={() => void handleIndexLibraryMaterial(material.id, true)}>
                          重试新版索引：{materialJobError(libraryIndexErrors[material.id])}
                        </Button>
                      )}
                      {libraryRebuildStatus[material.id]?.status === "failed" && (
                        <Button type="button" variant="outline" size="sm" onClick={() => void handleParseMaterial(material.id)}>
                          重试新版解析：{materialJobError(libraryRebuildStatus[material.id].error)}
                        </Button>
                      )}
                    </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="mt-4 rounded-lg border border-dashed border-[var(--border)] px-3 py-3 text-xs text-muted-foreground">
                本推演尚未选入课件。可上传新文件或从已有课件选择，也可以直接使用通用知识生成。
              </p>
            )}
            <p className="mt-3 text-xs text-muted-foreground">
              下方授权仅用于本次生成；语义索引需单独确认发送资料给 Embedding 服务。未选中的课件不会参与本次生成。
            </p>
            <label className="mt-3 flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                checked={materialsOnly}
                onChange={(event) => setMaterialsOnly(event.target.checked)}
              />
              <span>仅依据本项目选入的资料生成；资料证据不足时提示补充，不编造确定性内容。</span>
            </label>
            <label className="mt-3 flex items-start gap-2 text-sm">
              <input type="checkbox" checked={!materialsOnly && allowWebSearch} disabled={materialsOnly}
                onChange={(event) => setAllowWebSearch(event.target.checked)} />
              <span>证据不足时允许联网补充公开来源，并保存本项目引用的正文片段。仅资料模式禁止联网。</span>
            </label>
          </div>
          <div className="rounded-xl border border-[var(--border)] p-4">
            <p className="text-sm font-medium text-[var(--foreground)] mb-3">选择产出形式</p>
            <ModuleSelector
              modules={availableModules}
              onStart={handleStart}
              defaultSelected={selectedModules}
            />
          </div>
          <label className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/60 p-4 text-sm dark:border-amber-900 dark:bg-amber-950/30">
            <input
              type="checkbox"
              className="mt-0.5 h-4 w-4"
              checked={allowMaterialModelProcessing}
              onChange={(event) => setAllowMaterialModelProcessing(event.target.checked)}
            />
            <span>
              <span className="font-medium">允许将本项目选入的课件片段发送给模型</span>
              <span className="mt-1 block text-xs text-muted-foreground">
                仅在你明确勾选时处理材料；数据会发送到你配置的 DeepSeek/阿里百炼账户，并记录本次同意。
              </span>
            </span>
          </label>
        </div>
      )}

      {(phase === "connecting" || phase === "planning" || phase === "generating" || phase === "validating") && (
        <div className="space-y-6">
          <div className="rounded-xl border p-6">
            <div className="flex items-center gap-3 mb-4">
              <Sparkles size={20} className="text-primary animate-pulse" />
              <div>
                <p className="font-medium">
                  {phase === "connecting" && "正在连接..."}
                  {phase === "planning" && "正在制定教学计划"}
                  {phase === "generating" && "正在生成推演帧"}
                  {phase === "validating" && "正在校验质量"}
                </p>
                <p className="text-sm text-muted-foreground">{message}</p>
              </div>
            </div>
            <Progress value={progress} className="h-2" />
            <p className="mt-2 text-right text-xs text-muted-foreground">{progress}%</p>
          </div>

          {teachingPlan && (
            <div className="rounded-xl border p-6">
              <h3 className="font-semibold mb-4">教学计划</h3>
              <pre className="max-h-64 overflow-auto rounded-lg bg-muted p-4 text-xs">
                {JSON.stringify(teachingPlan, null, 2)}
              </pre>
            </div>
          )}

          <div className="text-center">
            <Button
              variant="outline"
              size="sm"
              onClick={() => void handleCancelGeneration()}
              disabled={cancelling}
              className="gap-2"
            >
              {cancelling ? <Loader2 size={16} className="animate-spin" /> : <XCircle size={16} />}
              {cancelling ? "正在取消..." : "取消"}
            </Button>
          </div>
        </div>
      )}

      {phase === "waiting_approval" && teachingPlan && (
        <div className="space-y-6">
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-6">
            <div className="flex items-start gap-3">
              <AlertTriangle size={20} className="text-amber-500 mt-0.5 shrink-0" />
              <div>
                <h3 className="font-semibold text-amber-800 mb-1">确认教学计划</h3>
                <p className="text-sm text-amber-600">{approvalIdentityRef.current ? "AI 已生成教学计划，请审核后决定是否继续" : "流程已升级，请主动重新生成计划后审批；重新生成可能产生模型费用。"}</p>
              </div>
            </div>
          </div>

          <div className="rounded-xl border p-6">
            <h3 className="font-semibold mb-4">教学计划预览</h3>
            <pre className="max-h-96 overflow-auto rounded-lg bg-muted p-4 text-xs">
              {JSON.stringify(teachingPlan, null, 2)}
            </pre>
          </div>

          {/* 反悔机制：可折叠模块微调 */}
          <details className="rounded-xl border border-[var(--border)] p-4">
            <summary className="cursor-pointer text-sm text-[var(--muted-foreground)]">
              已选 {selectedModules.length} 个模块 · 点击调整
            </summary>
            <div className="mt-3">
              <ModuleSelector
                modules={availableModules}
                onStart={(ids) => setSelectedModules(ids)}
                defaultSelected={selectedModules}
                showStartButton={false}
              />
            </div>
          </details>

          <div className="flex gap-3 justify-center">
            {!approvalIdentityRef.current && <Button onClick={() => void handleStart(selectedModules)}>重新生成计划</Button>}
            <Button
              disabled={!approvalIdentityRef.current}
              onClick={handleApprove}
              className="gap-2"
            >
              <CheckCircle2 size={16} /> 批准，继续生成
            </Button>
            <Button
              variant="outline"
              disabled={!approvalIdentityRef.current}
              onClick={() => {
                const feedback = prompt("请输入修改意见（可选）：") || "";
                handleReject(feedback);
              }}
              className="gap-2"
            >
              <RefreshCw size={16} /> 需要修改
            </Button>
          </div>
        </div>
      )}





      {phase === "reviewing" && (
        <div className="space-y-6">
          <div className="rounded-xl border p-6">
            <div className="flex items-center gap-3 mb-4">
              <Sparkles size={20} className="text-primary animate-pulse" />
              <div>
                <p className="font-medium">正在生成模块产物...</p>
                <p className="text-sm text-muted-foreground">{message}</p>
              </div>
            </div>
            <Progress value={progress} className="mb-4 h-2" />
            {moduleStatuses.size > 0 && (
              <ModuleProgress
                modules={[...moduleStatuses.values()]}
                totalPct={progress}
              />
            )}
          </div>
        </div>
      )}

      {phase === "done" && (
        <div className="space-y-6">
          <div className="rounded-xl border border-green-200 bg-green-50 p-6 text-center">
            <CheckCircle2 size={48} className="mx-auto mb-4 text-green-500" />
            <h3 className="font-semibold text-green-800 mb-2">生成完成</h3>
            <p className="text-sm text-green-600">教学计划和所选成果已生成完毕</p>
          </div>
          {qualityReport && (
            <div className="rounded-xl border p-6">
              <h3 className="font-semibold mb-4">质量报告</h3>
              <pre className="max-h-64 overflow-auto rounded-lg bg-muted p-4 text-xs">
                {JSON.stringify(qualityReport, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}

      {phase === "error" && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-6 text-center">
          <AlertTriangle size={48} className="mx-auto mb-4 text-red-400" />
          <h3 className="font-semibold text-red-800 mb-2">{toUserFacingError(errorMsg).title}</h3>
          <p className="text-sm text-red-600 mb-2">{toUserFacingError(errorMsg).message}</p>
          <p className="text-xs text-red-500 mb-6">{toUserFacingError(errorMsg).suggestion}</p>
          <Button variant="outline" onClick={() => { setPhase("idle"); startedRef.current = false; }} className="gap-2">
            <RefreshCw size={16} /> 重试
          </Button>
        </div>
      )}
    </div>
  );
}




