"""生成流程服务。

负责：
- 调用 LangGraph Agent 编排
- 通过 SSE 将中间状态推送给前端
- 处理 Human-in-the-Loop 审批
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import aclosing
from typing import Any

from agents.state import AgentState

logger = logging.getLogger(__name__)


async def run_generation_stream(
    project_id: str,
    user_input: str,
    *,
    action: str = "full",
    constraints: dict[str, Any] | None = None,
    materials: list[dict[str, Any]] | None = None,
    selected_modules: list[str] | None = None,
    actor_id: str | None = None,
    actor_role: str | None = None,
    workflow_run_id: str | None = None,
) -> AsyncGenerator[str, None]:
    """执行生成流程并以 SSE 格式流式推送进度。

    Args:
        project_id: 项目 ID
        user_input: 用户输入主题
        action: 生成模式 (full / plan_only / frames_only)
        constraints: 教师约束
        materials: 上传材料解析结果
    """
    graph = await _get_graph()
    # plan_only 模式：启用 HITL 审批（Planner 后 interrupt 等待确认）
    approval_mode = action in ("plan_only", "modules")
    initial_state: AgentState = {
        "workflow_entry": "planner",
        "user_input": user_input,
        "project_id": project_id,
        "actor_id": actor_id,
        "actor_role": actor_role,
        "materials": materials or [],
        "constraints": constraints or {},
        "enable_retrieval": True,
        "enable_tools": True,
        "approval_mode": approval_mode,
        "selected_modules": selected_modules or [],
        "coder_batch_mode": True,
        "status": "draft",
        "reflection_count": 0,
        "replan_count": 0,
        "revision_history": [],
    }

    config = await _project_thread_config(project_id, fresh=True, run_id=workflow_run_id)
    graph_input = initial_state
    if workflow_run_id is not None:
        saved = await graph.aget_state(config)
        if saved.values:
            graph_input = None

    try:
        with _workflow_llm_budget():
            async with aclosing(_drive_graph(graph, graph_input, config, project_id)) as chunks:
                async for chunk in chunks:
                    yield chunk
    except Exception:
        logger.exception("生成流程失败")
        yield _sse_event("error", {
            "phase": "error",
            "message": "生成流程内部错误，请稍后重试",
            "error_code": "GENERATION_FAILED",
        })


async def resume_generation_stream(
    project_id: str,
    resume_value: dict[str, Any],
) -> AsyncGenerator[str, None]:
    """Resume the persisted HITL interrupt inside the canonical LangGraph.

    Once approval has been consumed, the checkpoint no longer contains an
    interrupt. If the browser disconnects while the module node is running,
    sending ``Command(resume=...)`` again would start duplicate resume runs
    against a checkpoint that is already past the interrupt. In that case,
    recover from the durable project snapshot and continue only the modules
    that have not been checkpointed yet.
    """
    from langgraph.types import Command

    try:
        graph = await _get_graph()
        config = await _project_thread_config(project_id)
        checkpoint = await graph.aget_state(config)
        if await _has_retired_checkpoint_task(graph, config, checkpoint):
            yield _sse_event("error", {"phase": "error", "error_code": "WORKFLOW_RESTART_REQUIRED",
                                      "message": "生成流程已升级，请重新启动生成。已有成果仍可查看。"})
            return
        payload = _extract_interrupt(checkpoint)
        if payload is not None:
            from services.plan_approval import validate_identity
            validate_identity(payload.get("teaching_plan", {}), payload)
            validate_identity(payload.get("teaching_plan", {}), resume_value)
            if payload.get("approval_id") != resume_value.get("approval_id"):
                raise ValueError("STALE_PLAN_APPROVAL")

        if payload is None and "approval" in checkpoint.next:
            async with aclosing(_drive_graph(graph, None, config, project_id)) as chunks:
                async for chunk in chunks:
                    yield chunk
            return
        if checkpoint is not None and _extract_interrupt(checkpoint) is None:
            recovery = await _load_pending_module_recovery(project_id)
            if recovery is not None:
                pending_modules, state = recovery
                if not pending_modules:
                    yield _sse_event("done", {
                        "phase": "done",
                        "pct": 100,
                        "module_outputs": state.get("module_context_outputs", {}),
                        "module_errors": state.get("module_errors", {}),
                    })
                    return
                async with aclosing(run_modules_stream(project_id, state, pending_modules)) as chunks:
                    async for chunk in chunks:
                        yield chunk
                return

        if payload is None:
            raise ValueError("NO_PENDING_APPROVAL")
        with _workflow_llm_budget():
            async with aclosing(_drive_graph(
                graph,
                Command(resume=resume_value),
                config,
                project_id,
            )) as chunks:
                async for chunk in chunks:
                    yield chunk
    except Exception:
        logger.exception("恢复生成流程失败")
        yield _sse_event("error", {
            "phase": "error",
            "message": "恢复生成失败，请确认审批状态后重试",
            "error_code": "RESUME_FAILED",
        })


async def _load_pending_module_recovery(
    project_id: str,
) -> tuple[list[str], AgentState] | None:
    """Build a module-only recovery state after an approved run disconnects."""
    from api.deps import parse_project_id
    from db.database import async_session_factory
    from db.models import Project as ProjectModel

    async with async_session_factory() as session:
        project = await session.get(ProjectModel, parse_project_id(project_id))
        if project is None or project.status != "generating":
            return None
        snapshot = project.dsl_snapshot if isinstance(project.dsl_snapshot, dict) else {}
        if snapshot.get("approval_pending"):
            return None
        requested = snapshot.get("_pending_modules") or snapshot.get("selected_modules")
        if not isinstance(requested, list) or not requested:
            return None
        requested_modules = [module_id for module_id in requested if isinstance(module_id, str)]
        existing_outputs = snapshot.get("module_outputs")
        if not isinstance(existing_outputs, dict):
            existing_outputs = {}
        pending_modules = [module_id for module_id in requested_modules if module_id not in existing_outputs]
        if not pending_modules:
            # The prior stream may have delivered every module result before
            # the browser disconnected, but never reached graph finalization.
            # Close that durable project now instead of leaving it stuck in
            # ``generating`` forever.
            project.status = "failed" if (snapshot.get("citation_audit") or {}).get("status") in {
                "unverified", "incomplete", "no_evidence", "stale_after_frame_edit",
            } else "done"
            await session.commit()
        state: AgentState = {
            "workflow_entry": "modules",
            "user_input": str(snapshot.get("input_content", snapshot.get("topic", ""))),
            "project_id": project_id,
            "teaching_plan": snapshot.get("teaching_plan", {}),
            "knowledge_graph": snapshot.get("knowledge_graph", {}),
            "constraints": snapshot.get("constraints", {}),
            "selected_modules": pending_modules,
            "module_context_outputs": existing_outputs,
            "module_errors": snapshot.get("module_errors", {}),
            "ensure_frames": False,
            "status": "generating",
            "reflection_count": 0,
            "revision_history": [],
        }
        return pending_modules, state


async def run_regenerate_stream(
    project_id: str,
    *,
    scope: dict[str, Any] | None = None,
    actor_id: str | None = None,
    actor_role: str | None = None,
    stream_id: str | None = None,
) -> AsyncGenerator[str, None]:
    """Enter Modules with a scoped frames request."""

    from api.deps import parse_project_id
    from db.database import async_session_factory
    from db.models import Project as ProjectModel
    from services.project_persistence import frame_baseline, load_canonical_project_dsl
    from services.regeneration import (
        frame_edit_source,
        normalize_regeneration_scope,
        resolve_target_frame_ids,
    )

    try:
        scope = normalize_regeneration_scope(scope)
    except ValueError:
        yield _sse_event("error", {
            "phase": "error",
            "message": "重生成范围无效",
            "error_code": "INVALID_REGENERATE_SCOPE",
        })
        return
    try:
        async with async_session_factory() as db_session:
            project = await db_session.get(ProjectModel, parse_project_id(project_id), with_for_update=True)
            if project is None or not project.dsl_snapshot:
                await db_session.rollback()
                yield _sse_event("error", {
                    "phase": "error",
                    "message": "项目无已有 DSL，请先生成",
                    "error_code": "NO_DSL",
                })
                return
            frame_request_id = project.dsl_snapshot.get("_frame_regeneration_stream")
            if frame_request_id and stream_id and frame_request_id != stream_id:
                await db_session.rollback()
                yield _sse_event("error", {"phase": "error", "error_code": "FRAME_VERSION_CONFLICT",
                                          "message": "这次重生成已被新请求替换，请刷新后重试。"})
                return
            snap = await load_canonical_project_dsl(project, db_session)
            if snap is None:
                raise ValueError("missing_frame_baseline")
            baseline = frame_baseline(project, snap)
            locked_frame_ids = [frame["frame_id"] for frame in snap.get("frames", []) if frame.get("is_locked")]
    except Exception:
        logger.exception("读取 regenerate 上下文失败")
        yield _sse_event("error", {
            "phase": "error",
            "message": "读取项目数据失败，请稍后重试",
            "error_code": "REGENERATE_CONTEXT_FAILED",
        })
        return

    existing_dsl = frame_edit_source(snap)
    target_frame_ids = resolve_target_frame_ids(existing_dsl.get("frames", []), scope)
    if not target_frame_ids - set(locked_frame_ids):
        yield _sse_event("error", {
            "phase": "error",
            "message": "重生成范围未匹配任何现有帧",
            "error_code": "INVALID_REGENERATE_SCOPE",
        })
        return
    all_frame_ids = {
        str(frame.get("frame_id"))
        for frame in existing_dsl.get("frames", [])
        if isinstance(frame, dict) and frame.get("frame_id")
    }
    protected_frame_ids = set(locked_frame_ids) | (all_frame_ids - target_frame_ids)
    fresh_retrieval = None
    saved_pack = (snap.get("knowledge_graph") or {}).get("teaching_evidence_pack")
    if saved_pack and (snap.get("constraints") or {}).get("knowledge_scope") != "selected_materials":
        from services.teaching_evidence import validate_pack

        saved_sources = (snap.get("knowledge_graph") or {}).get("sources", [])
        try:
            validate_pack(saved_pack, saved_sources)
        except (ValueError, KeyError, TypeError):
            yield _sse_event("error", {"phase": "error", "message": "历史事实证据已过期，请重新生成",
                                       "error_code": "EVIDENCE_STALE"})
            return
        fresh_retrieval = {"status": "snapshot_reused", "sources": saved_sources}
    if (snap.get("constraints") or {}).get("knowledge_scope") == "selected_materials":
        if not actor_id:
            yield _sse_event("error", {
                "phase": "error", "message": "无法验证资料归属，未执行局部重生成",
                "error_code": "MATERIAL_OWNER_REQUIRED",
            })
            return
        from services.retrieval import retrieve_knowledge_context

        fresh_retrieval = await retrieve_knowledge_context(
            str(snap.get("topic", snap.get("input_content", ""))),
            project_id=project_id, owner_id=actor_id, selected_materials_only=True,
        )
        if not fresh_retrieval.get("sources"):
            yield _sse_event("error", {
                "phase": "error", "message": "指定资料没有可核验的片段，原有推演保持不变",
                "error_code": "MATERIAL_EVIDENCE_REQUIRED",
            })
            return
    state: AgentState = {
        "workflow_entry": "modules",
        "selected_modules": ["frames"],
        "ensure_frames": False,
        "frame_baseline": baseline,
        **({"frame_request_id": frame_request_id} if stream_id and frame_request_id else {}),
        "regenerate_scope": scope,
        "user_input": snap.get("topic", snap.get("input_content", "")),
        "project_id": project_id,
        "actor_id": actor_id,
        "actor_role": actor_role,
        "teaching_plan": snap.get("teaching_plan", {}),
        "knowledge_graph": (
            {**(snap.get("knowledge_graph") or {}), "sources": fresh_retrieval["sources"]}
            if fresh_retrieval else snap.get("knowledge_graph", {})
        ),
        "retrieval": fresh_retrieval or {},
        "citation_target_frame_ids": sorted(target_frame_ids - set(locked_frame_ids)),
        "dsl": existing_dsl,
        "constraints": snap.get("constraints", {}),
        "materials": [],
        "approval_mode": False,
        # Reflection uses this same protection set, so it cannot rewrite frames
        # outside the requested range after Coder's deterministic merge.
        "locked_frame_ids": sorted(protected_frame_ids),
        "status": "generating",
        "reflection_count": 0,
        "replan_count": 0,
        "revision_history": [],
        "coder_batch_mode": True,
    }
    graph = await _get_graph()
    run_id = f"{project_id}:regenerate:{uuid.uuid4().hex}"
    try:
        with _workflow_llm_budget():
            async with aclosing(_drive_graph(
                graph, state, _thread_config(run_id), project_id,
                change_summary=f"局部重生成 ({scope.get('type', 'from_frame')})",
            )) as chunks:
                async for chunk in chunks:
                    yield chunk
    except Exception:
        logger.exception("Regenerate 失败")
        yield _sse_event("error", {
            "phase": "error",
            "message": "重生成失败，请稍后重试",
            "error_code": "REGENERATE_FAILED",
        })


async def finish_failed_frame_regeneration(project_id: str, stream_id: str, event: dict) -> None:
    """Close the matching request without changing the last delivered DSL."""
    from api.deps import parse_project_id
    from db.database import async_session_factory
    from db.models import Project

    try:
        async with async_session_factory() as session:
            project = await session.get(Project, parse_project_id(project_id), with_for_update=True)
            if project is None:
                return
            snapshot = dict(project.dsl_snapshot or {})
            if snapshot.get("_frame_regeneration_stream") != stream_id:
                return
            snapshot.pop("_frame_regeneration_stream")
            quality = json.loads(event.get("data", "{}")).get("module_quality")
            if quality:
                snapshot["module_quality"] = {**(snapshot.get("module_quality") or {}), **quality}
            project.dsl_snapshot = snapshot
            if project.status == "generating":
                project.status = "done" if snapshot.get("frames") else "failed"
            await session.commit()
    except Exception:
        logger.exception("保存帧重生成失败状态失败")


async def _save_interim_teaching_plan(project_id: str, teaching_plan: dict, identity: dict | None = None) -> None:
    """HITL 中断时：将 teaching_plan 持久化到 DB，避免切 Tab 后丢失。"""
    try:
        from api.deps import parse_project_id
        from db.database import async_session_factory
        from db.models import Project as ProjectModel

        async with async_session_factory() as db_session:
            project = await db_session.get(ProjectModel, parse_project_id(project_id))
            if project is not None:
                snap = dict(project.dsl_snapshot or {})
                snap["teaching_plan"] = teaching_plan
                if identity is not None:
                    if (snap.get("plan_approval") or {}).get("approval_id") != identity["approval_id"]:
                        snap.pop("approval_decision", None)
                    snap["plan_approval"] = identity
                    snap["approval_pending"] = True
                    project.status = "planning"
                project.dsl_snapshot = snap
                project.current_version_id = None
                await db_session.commit()
    except Exception as exc:
        logger.warning("teaching_plan 暂存失败: %s", exc)
        raise


async def _drive_graph(
    graph,
    graph_input,
    config: dict[str, Any],
    project_id: str,
    *,
    change_summary: str = "Agent 生成",
) -> AsyncGenerator[str, None]:
    """Run one invocation inside a durable workflow trace."""
    from services.workflow_trace import workflow_trace_scope

    entrypoint = (
        str(graph_input.get("workflow_entry", "planner"))
        if isinstance(graph_input, dict)
        else "resume"
    )
    thread_id = str(config.get("configurable", {}).get("thread_id", project_id))
    async with workflow_trace_scope(
        project_id=project_id,
        thread_id=thread_id,
        entrypoint=entrypoint,
    ), aclosing(_drive_graph_events(
        graph,
        graph_input,
        config,
        project_id,
        change_summary=change_summary,
    )) as chunks:
        async for chunk in chunks:
            yield chunk


async def _drive_graph_events(
    graph,
    graph_input,
    config: dict[str, Any],
    project_id: str,
    *,
    change_summary: str = "Agent 生成",
) -> AsyncGenerator[str, None]:
    """驱动图执行、映射阶段事件、处理 interrupt 与最终持久化。

    graph_input 可为初始 state（首次）或 Command(resume=...)（恢复）。
    """
    # 立即推送连接事件，避免前端在 LLM 调用期间静默超时
    yield _sse_event("progress", {
        "phase": "connecting",
        "message": "正在连接 Agent 编排引擎...",
        "pct": 0,
    })

    async for event in graph.astream_events(graph_input, config=config, version="v2"):
        event_type = event.get("event", "")
        chain_name = event.get("name", "")
        traceable = chain_name in (
            "planner", "approval", "knowledge", "modules"
        )
        from services.workflow_trace import observe_graph_trace_event

        await observe_graph_trace_event(event)

        if event_type == "on_chain_start":
            if traceable:
                yield _sse_event("progress", {
                    "phase": chain_name,
                    "message": f"正在执行 {chain_name}...",
                    "pct": _phase_pct(chain_name),
                })

        elif event_type == "on_custom_event" and chain_name == "eduflow_module_event":
            custom = event.get("data", {})
            outbound_event = custom.get("event") if isinstance(custom, dict) else None
            payload = custom.get("payload") if isinstance(custom, dict) else None
            if outbound_event in {
                "progress",
                "module_start",
                "module_done",
                "module_error",
            } and isinstance(payload, dict):
                yield _sse_event(outbound_event, payload)

        elif event_type == "on_chain_end":
            output = event.get("data", {}).get("output", {})

            if chain_name == "planner" and isinstance(output, dict):
                yield _sse_event("progress", {
                    "phase": "planning",
                    "message": "教学范围复核未通过，已停止生成" if output.get("planning_failure") else "教学计划已生成",
                    "pct": 30,
                    "teaching_plan": output.get("teaching_plan", {}),
                })

            elif chain_name == "approval" and isinstance(output, dict):
                await _mark_approval_consumed(project_id)

            elif chain_name == "knowledge" and isinstance(output, dict):
                kg = output.get("knowledge_graph", {})
                terms = output.get("key_terms", [])
                yield _sse_event("progress", {
                    "phase": "knowledge",
                    "message": f"知识图谱构建完成 ({len(kg.get('concepts', []))} 概念, {len(terms)} 术语)",
                    "pct": 40,
                    "knowledge_graph": kg,
                })

            elif chain_name == "quality" and isinstance(output, dict):
                yield _sse_event("progress", {
                    "phase": "validating",
                    "message": "质量校验完成",
                    "pct": 90,
                    "quality_report": output.get("quality_report", {}),
                })

            elif chain_name == "modules" and isinstance(output, dict):
                module_outputs = output.get("module_outputs", {})
                module_errors = output.get("module_errors", {})
                yield _sse_event("progress", {
                    "phase": "modules",
                    "message": (
                        f"模块生成完成：{len(module_outputs)} 成功 / "
                        f"{len(module_errors)} 失败"
                    ),
                    "pct": 95,
                    "module_outputs": module_outputs,
                    "module_errors": module_errors or None,
                })

    # 图执行到断点或结束 —— 检查是否处于 HITL 中断态
    final_state = await graph.aget_state(config)
    interrupt_payload = _extract_interrupt(final_state)
    if interrupt_payload is not None:
        from services.workflow_trace import set_workflow_trace_status

        set_workflow_trace_status("waiting_approval")
        teaching_plan = interrupt_payload.get("teaching_plan", {})

        # 中断时持久化 teaching_plan 到 DB，避免切 Tab 后"计划也没保留"
        await _save_interim_teaching_plan(project_id, teaching_plan, {
            key: interrupt_payload[key] for key in ("approval_id", "plan_digest", "approval_protocol")
        } if "approval_id" in interrupt_payload else None)

        yield _sse_event("waiting_approval", {
            **{key: interrupt_payload[key] for key in ("approval_id", "plan_digest", "approval_protocol")
               if key in interrupt_payload},
            "phase": "waiting_approval",
            "message": "教学计划已生成，请确认后继续",
            "pct": 28,
            "teaching_plan": teaching_plan,
        })
        return

    # 未中断 → 正常收尾（可能因拒绝而无 DSL）
    async with aclosing(_finalize_done(
        final_state, project_id, change_summary=change_summary
    )) as chunks:
        async for chunk in chunks:
            yield chunk


def _extract_interrupt(final_state) -> dict[str, Any] | None:
    """从 graph state 中提取 HITL interrupt 载荷；无中断返回 None。"""
    if not final_state:
        return None
    # LangGraph 将待处理中断挂在 state.tasks[*].interrupts 上
    tasks = getattr(final_state, "tasks", None)
    if not isinstance(tasks, (list, tuple)):
        return None
    for task in tasks:
        interrupts = getattr(task, "interrupts", None)
        if not isinstance(interrupts, (list, tuple)):
            continue
        for intr in interrupts:
            value = getattr(intr, "value", None)
            if isinstance(value, dict):
                return value
    return None


async def _has_retired_checkpoint_task(graph, config: dict, snapshot) -> bool:
    retired = {"coder", "quality", "reflection"}
    if set(getattr(snapshot, "next", ())) & retired:
        return True
    if _extract_interrupt(snapshot) is not None or getattr(snapshot, "next", ()):
        return False
    from langgraph.checkpoint.base import BaseCheckpointSaver

    saver = getattr(graph, "checkpointer", None)
    if not isinstance(saver, BaseCheckpointSaver):
        return False
    saved = await saver.aget_tuple(config)
    if saved is None:
        return False
    # LangGraph's projection can omit tasks that are absent from the new graph.
    channels = {f"branch:to:{name}" for name in retired}
    return bool(channels & set(saved.checkpoint.get("channel_values", {})))


async def _finalize_done(
    final_state, project_id: str, *, change_summary: str = "Agent 生成"
) -> AsyncGenerator[str, None]:
    """流程结束：持久化生成产物并发送 done 事件。"""
    try:
        if final_state and final_state.values:
            values = final_state.values
            if values.get("planning_failure"):
                budget_failure = values["planning_failure"].get("code") == "budget_exceeded"
                planning_message = "规划预算不足，已停止生成" if budget_failure else "教学范围复核未通过，已停止生成"
                await _persist_module_result(
                    project_id, teaching_plan=values.get("teaching_plan", {}),
                    knowledge_graph={}, selected_modules=values.get("selected_modules", []),
                    module_dependencies={}, module_outputs={},
                    module_errors={"planning": planning_message},
                    change_summary=change_summary,
                )
                yield _sse_event("error", {"phase": "planning",
                    "error_code": "PLANNING_BUDGET_EXCEEDED" if budget_failure else "TASK_SCOPE_UNVERIFIED",
                    "message": planning_message})
                return
            dsl = values.get("dsl", {})
            quality_report = values.get("quality_report", {})
            if (
                values.get("regenerate_scope")
                and (dsl.get("citation_audit") or {}).get("status") in {"unverified", "incomplete", "no_evidence", "stale_after_frame_edit"}
            ):
                yield _sse_event("error", {
                    "phase": "error", "message": "新生成帧的资料引用未通过核验，原有推演保持不变",
                    "error_code": "MATERIAL_CITATION_UNVERIFIED",
                })
                return
            if dsl and not values.get("module_outputs") and (
                (values.get("constraints") or {}).get("knowledge_scope") == "selected_materials"
                        or dsl.get("teaching_evidence_pack")):
                from agents.nodes import _apply_material_citation_gate

                dsl = _apply_material_citation_gate(dsl, values, render=True)
                quality_report = {**quality_report, "citation_audit": dsl.get("citation_audit")}
            teaching_plan = values.get("teaching_plan", {})
            module_outputs = values.get("module_outputs", {})
            module_errors = values.get("module_errors", {})
            module_quality = values.get("module_quality", {})
            module_diagnostics = values.get("module_diagnostics", {})

            if values.get("frame_baseline") and "frames" not in module_outputs:
                yield _sse_event("error", {"phase": "error", "error_code": "FRAME_QUALITY_FAILED",
                                          "message": module_errors.get("frames") or "推演未通过质量检查",
                                          "module_quality": module_quality})
                return

            if module_outputs or module_errors:
                await _persist_module_result(
                    project_id,
                    teaching_plan=teaching_plan,
                    knowledge_graph=values.get("knowledge_graph", {}),
                    selected_modules=values.get("selected_modules", []),
                    module_dependencies=values.get("module_dependencies", {}),
                    module_outputs=module_outputs,
                    module_errors=module_errors,
                    module_quality=module_quality,
                    module_diagnostics=module_diagnostics,
                    baseline=values.get("frame_baseline"),
                    frame_request_id=values.get("frame_request_id"),
                    batch_id=values.get("module_batch_id"),
                    change_summary=change_summary,
                )
            # 拒绝导致无 DSL 时不持久化，直接 done。模块流程由上面的
            # 专用分支落库，避免 frames 产物再写一次通用版本。
            elif dsl:
                await _persist_dsl_result(
                    project_id, dsl,
                    quality_report=quality_report,
                    teaching_plan=teaching_plan,
                    change_summary=change_summary,
                )

            yield _sse_event("done", {
                "phase": "done",
                "pct": 100,
                "dsl": dsl,
                "quality_report": quality_report,
                "module_outputs": module_outputs,
                "module_errors": module_errors,
                "module_quality": module_quality,
                "module_diagnostics": module_diagnostics,
            })
        else:
            yield _sse_event("done", {"phase": "done", "pct": 100})
    except Exception as state_err:
        from services.project_persistence import FrameVersionConflict

        if isinstance(state_err, FrameVersionConflict):
            yield _sse_event("error", {"phase": "error", "error_code": "FRAME_VERSION_CONFLICT",
                                      "message": "推演已被编辑或锁定，请刷新后重试。"})
            return
        logger.warning("获取最终状态或持久化失败: %s", state_err)
        yield _sse_event("error", {"phase": "error", "error_code": "GENERATION_FINALIZE_FAILED",
                                  "message": "生成结果未能保存，请稍后重试。"})


async def _get_graph():
    """获取编排图（优先 async 工厂以接入 Postgres checkpointer）。"""
    from agents.graph import get_graph_async
    return await get_graph_async()


async def _mark_approval_consumed(project_id: str) -> None:
    from api.deps import parse_project_id
    from db.database import async_session_factory
    from db.models import Project

    async with async_session_factory() as session:
        project = await session.get(Project, parse_project_id(project_id), with_for_update=True)
        if project is None:
            raise ValueError("Project not found")
        snap = dict(project.dsl_snapshot or {})
        snap["approval_pending"] = False
        snap.pop("pending_approval", None)
        project.dsl_snapshot = snap
        await session.commit()


async def _project_thread_config(project_id: str, *, fresh: bool = False, run_id: str | None = None) -> dict:
    from api.deps import parse_project_id
    from db.database import async_session_factory
    from db.models import Project

    async with async_session_factory() as session:
        project = await session.get(Project, parse_project_id(project_id), with_for_update=fresh)
        if project is None:
            raise ValueError("Project not found")
        snap = dict(project.dsl_snapshot or {})
        if fresh and (run_id is None or snap.get("graph_generation_id") != run_id):
            snap["graph_generation_id"] = run_id or str(uuid.uuid4())
            snap["graph_thread_id"] = f"{project_id}:{uuid.uuid4()}"
            snap["graph_thread_ids"] = list(dict.fromkeys([*snap.get("graph_thread_ids", []), snap["graph_thread_id"]]))
            snap.pop("plan_approval", None)
            snap.pop("approval_decision", None)
            project.dsl_snapshot = snap
            await session.commit()
        return _thread_config(snap.get("graph_thread_id", project_id))


def _thread_config(project_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": project_id}}


def _workflow_llm_budget():
    from config import get_settings
    from services.telemetry import current_llm_budget_limits, llm_budget_scope

    settings = get_settings()
    limits = current_llm_budget_limits()
    return llm_budget_scope(
        limits[0] if limits else settings.llm_request_max_tokens,
        limits[1] if limits else settings.llm_request_max_cost_usd,
    )


async def run_generation_sync(
    project_id: str,
    user_input: str,
    *,
    constraints: dict[str, Any] | None = None,
    materials: list[dict[str, Any]] | None = None,
    thread_id: str | None = None,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """同步执行生成流程（非流式），返回最终状态。

    用于内部调用或测试。
    """
    result, _usage = await run_generation_sync_with_usage(
        project_id,
        user_input,
        constraints=constraints,
        materials=materials,
        thread_id=thread_id,
        actor_id=actor_id,
    )
    return result


async def run_generation_sync_with_usage(
    project_id: str,
    user_input: str,
    *,
    constraints: dict[str, Any] | None = None,
    materials: list[dict[str, Any]] | None = None,
    thread_id: str | None = None,
    actor_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, int | float]]:
    """Run the production graph and return per-workflow Token/cost accounting."""
    from agents.graph import get_graph
    from generators.registry import load_builtin_generators

    load_builtin_generators()
    graph = get_graph()
    initial_state: AgentState = {
        "workflow_entry": "planner",
        "user_input": user_input,
        "project_id": project_id,
        "actor_id": actor_id,
        "materials": materials or [],
        "constraints": constraints or {},
        # Keep the synchronous/internal entrypoint aligned with the streaming
        # production path: Knowledge must perform retrieval for benchmark and
        # worker invocations as well, otherwise end-to-end eval silently tests
        # a non-RAG graph.
        "enable_retrieval": True,
        "approval_mode": False,
        "coder_batch_mode": True,
        "status": "draft",
        "reflection_count": 0,
        "replan_count": 0,
        "revision_history": [],
    }

    with _workflow_llm_budget() as budget:
        result = await graph.ainvoke(initial_state, {
            "configurable": {"thread_id": thread_id or project_id},
        })

    if result.get("dsl") and not result.get("module_outputs") and (
        (result.get("constraints") or {}).get("knowledge_scope") == "selected_materials"
                              or result["dsl"].get("teaching_evidence_pack")):
        from agents.nodes import _apply_material_citation_gate

        result["dsl"] = _apply_material_citation_gate(result["dsl"], result, render=True)
        result["quality_report"] = {
            **(result.get("quality_report") or {}),
            "citation_audit": result["dsl"].get("citation_audit"),
        }

    return result, {
        "input": budget.input_tokens,
        "output": budget.output_tokens,
        "total": budget.used_tokens,
        "cost_usd": round(budget.used_cost_usd, 8),
    }


async def run_modules_stream(
    project_id: str,
    state: AgentState,
    selected_modules: list[str],
) -> AsyncGenerator[str, None]:
    """Enter the canonical graph at Modules for initial or retry batches."""
    refresh_evidence = _needs_evidence_refresh(state, selected_modules)
    if refresh_evidence and "video" in selected_modules and "frames" not in selected_modules:
        selected_modules = [*selected_modules, "frames"]
    graph_state: AgentState = {
        **state,
        "workflow_entry": "knowledge" if refresh_evidence else "modules",
        "enable_retrieval": True,
        "enable_tools": True,
        "selected_modules": selected_modules,
        "approval_mode": False,
    }
    graph = await _get_graph()
    run_id = f"{project_id}:modules:{uuid.uuid4().hex}"
    try:
        with _workflow_llm_budget():
            async with aclosing(_drive_graph(
                graph,
                graph_state,
                _thread_config(run_id),
                project_id,
                change_summary="模块产物生成",
            )) as chunks:
                async for chunk in chunks:
                    yield chunk
    except Exception:
        logger.exception("模块 Graph 执行失败")
        yield _sse_event("error", {
            "phase": "error",
            "message": "模块生成失败，请稍后重试",
            "error_code": "MODULE_GENERATION_FAILED",
        })

# ── Helpers ─────────────────────────────────────────────────


def _needs_evidence_refresh(state: AgentState, selected_modules: list[str]) -> bool:
    if not {"frames", "video"}.intersection(selected_modules):
        return False
    graph = state.get("knowledge_graph") or {}
    pack = graph.get("teaching_evidence_pack") or {}
    reason = graph.get("generation_stop_reason")
    return bool(pack.get("missing_component_ids") or pack.get("missing_goal_ids")
                or (reason and reason != "material_components_present_not_independently_verified"))


async def _persist_dsl_result(
    project_id: str,
    dsl: dict[str, Any],
    *,
    quality_report: dict[str, Any] | None,
    teaching_plan: dict[str, Any],
    change_summary: str,
) -> None:
    """持久化生成产物：merge dsl_snapshot + status=done + frames 表 + 版本记录。

    统一 full 生成 / resume / regenerate 三条链路的落库逻辑（此前为三份同构代码）。
    保持既有权衡：失败仅降级为 warning 日志，不中断 SSE 流。
    """
    try:
        from api.deps import parse_project_id
        from api.versions import save_version
        from db.database import async_session_factory
        from db.models import Project as ProjectModel
        from services.project_persistence import (
            merge_dsl_snapshot,
            persist_frames_to_table,
        )

        async with async_session_factory() as db_session:
            project = await db_session.get(ProjectModel, parse_project_id(project_id))
            if project is not None:
                project.dsl_snapshot = merge_dsl_snapshot(
                    project.dsl_snapshot,
                    dsl,
                    quality_report=quality_report,
                    teaching_plan=teaching_plan,
                )
                project.status = "failed" if (dsl.get("citation_audit") or {}).get("status") in {
                    "unverified", "incomplete", "no_evidence", "stale_after_frame_edit",
                } else "done"
                await persist_frames_to_table(
                    project_id, dsl.get("frames", []), db_session
                )
                await save_version(
                    project_id,
                    project.dsl_snapshot,
                    change_summary,
                    db_session,
                )
                await db_session.commit()
    except Exception as perr:
        logger.warning("生成产物持久化失败: %s", perr)


async def _persist_module_result(
    project_id: str,
    *,
    teaching_plan: dict[str, Any],
    knowledge_graph: dict[str, Any],
    selected_modules: list[str],
    module_dependencies: dict[str, list[str]],
    module_outputs: dict[str, Any],
    module_errors: dict[str, str],
    change_summary: str,
    module_quality: dict[str, dict] | None = None,
    module_diagnostics: dict[str, dict] | None = None,
    baseline: str | None = None,
    frame_request_id: str | None = None,
    batch_id: str | None = None,
) -> None:
    """Persist one module batch once, including its dependency provenance."""
    try:
        from api.deps import parse_project_id
        from api.versions import save_version
        from db.database import async_session_factory
        from db.models import Project as ProjectModel
        from services.project_persistence import (
            FrameVersionConflict,
            merge_dsl_snapshot,
            persist_frames_to_table,
            require_frame_baseline,
        )

        async with async_session_factory() as db_session:
            project = await db_session.get(ProjectModel, parse_project_id(project_id), with_for_update=True)
            if project is None:
                raise ValueError("module_project_not_found")
            if baseline:
                await require_frame_baseline(db_session, project, baseline)
            if frame_request_id and (project.dsl_snapshot or {}).get("_frame_regeneration_stream") != frame_request_id:
                raise FrameVersionConflict("frame_request_replaced")
            if batch_id and ((project.dsl_snapshot or {}).get("_module_batch") or {}).get("id") != batch_id:
                raise ValueError("module_batch_replaced")
            if batch_id:
                snapshot = project.dsl_snapshot or {}
                selected_modules = snapshot.get("_pending_modules") or selected_modules
                module_dependencies = {**(snapshot.get("module_dependencies") or {}), **module_dependencies}

            frames_output = module_outputs.get("frames")
            frames_dsl = (
                frames_output
                if isinstance(frames_output, dict) and frames_output.get("frames")
                else None
            )
            update_lesson_context = frames_dsl is not None or not (project.dsl_snapshot or {}).get("frames")
            if "planning" in module_errors:
                update_lesson_context = True
            project.dsl_snapshot = merge_dsl_snapshot(
                project.dsl_snapshot,
                frames_dsl,
                teaching_plan=teaching_plan if update_lesson_context else None,
                knowledge_graph=knowledge_graph if update_lesson_context else None,
                selected_modules=None if baseline else selected_modules,
                module_dependencies=None if baseline else module_dependencies,
                module_outputs=module_outputs,
                module_errors=module_errors,
                module_quality=module_quality,
                module_diagnostics=module_diagnostics,
                quality_report=(module_quality or {}).get("frames") if frames_dsl else None,
            )
            if frames_dsl is not None:
                await persist_frames_to_table(
                    project_id, frames_dsl.get("frames", []), db_session
                )
            if frame_request_id:
                project.dsl_snapshot = {key: value for key, value in project.dsl_snapshot.items()
                                        if key != "_frame_regeneration_stream"}
            if module_outputs:
                await save_version(
                    project_id,
                    project.dsl_snapshot,
                    change_summary,
                    db_session,
                )
            from services.project_persistence import module_delivery_status

            project.status = module_delivery_status(project.dsl_snapshot)
            await db_session.commit()
    except Exception as perr:
        logger.warning("模块产物持久化失败: %s", perr)
        raise


def _sse_event(event: str, data: dict[str, Any]) -> dict[str, str]:
    """构建 SSE 事件（返回 dict，由 sse-starlette EventSourceResponse 编码）。

    sse-starlette 3.x 对 string 会二次包 data: → 前端收不到。
    返 dict({"event": ..., "data": json.dumps(...)}) 由 sse-starlette 正确格式化。
    """
    return {"event": event, "data": json.dumps(data, ensure_ascii=False, default=str)}


async def with_sse_metadata(
    source: AsyncIterable[dict[str, str]], *, last_event_id: int = 0
) -> AsyncGenerator[dict[str, str], None]:
    """Add deterministic event IDs and skip events already seen by a client.

    This establishes the wire protocol. Durable event storage is intentionally
    separate; replay currently re-drives the checkpointed graph and filters the
    deterministic prefix.
    """
    sequence = 0
    terminal_sent = False
    async for event in source:
        sequence += 1
        event_name = str(event.get("event") or "progress")
        if sequence <= max(last_event_id, 0):
            continue
        if terminal_sent:
            continue
        try:
            payload = json.loads(event.get("data", "{}"))
        except (TypeError, json.JSONDecodeError):
            payload = {"message": "Malformed server event"}
        if not isinstance(payload, dict):
            payload = {"value": payload}
        payload["schema_version"] = "1.0"
        payload["event_id"] = sequence
        enriched = {
            **event,
            "id": str(sequence),
            "event": event_name,
            "data": json.dumps(payload, ensure_ascii=False, default=str),
        }
        yield enriched
        if event_name in {"done", "error", "waiting_approval"}:
            terminal_sent = True


def _phase_pct(phase: str) -> int:
    """各阶段的进度百分比。"""
    mapping = {
        "planner": 10,
        "knowledge": 25,
        "coder": 50,
        "quality": 80,
        "reflection": 85,
        "modules": 55,
    }
    return mapping.get(phase, 50)
