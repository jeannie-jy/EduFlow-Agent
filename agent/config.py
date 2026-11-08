"""EduFlow-Agent 配置模块。

所有环境变量统一从这里加载，使用 pydantic-settings 做校验。
"""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用配置。"""

    model_config = SettingsConfigDict(
        # 使用绝对路径：无论从哪个目录启动，都能找到项目根目录的 .env
        env_file=str(Path(__file__).resolve().parent.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # ── 项目 ──────────────────────────────────────────────
    project_root: Path = Path(__file__).resolve().parent.parent
    app_version: str = "1.0.0"  # 版本号唯一来源（/api/health 与 FastAPI version 同源）
    log_level: str = "INFO"
    log_format: str = "text"  # text | json
    environment: Literal["development", "test", "staging", "production"] = "development"
    public_origin: str = "http://localhost:5173"
    enforce_origin_check: bool = False
    trusted_proxy_ips: str = ""
    expose_api_docs: bool = True
    metrics_access_token: str = ""
    # Only one dedicated maintenance worker should run retention and account
    # deletion loops in a multi-replica deployment. Local Compose keeps the
    # historical default for convenience; production sets this false on API
    # replicas and runs the maintenance service separately.
    run_maintenance: bool = True

    # ── 数据库 ────────────────────────────────────────────
    db_user: str = "agent"
    db_password: str = "changeme"
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "eduflow"

    # 允许通过 DATABASE_URL 环境变量直接覆盖（CI 切 SQLite 用）
    database_url_override: str | None = Field(
        default=None,
        alias="DATABASE_URL",
        description="完整数据库 URL。设置后将忽略拆分字段。",
    )

    @property
    def database_url(self) -> str:
        """数据库连接 URL。环境变量 DATABASE_URL 优先，否则从拆分字段拼接。

        自动将 postgresql:// 转换为 postgresql+asyncpg://（SQLAlchemy async 引擎要求）。
        """
        url = self.database_url_override
        if url:
            # 自动修正 scheme：确保 async 引擎可用
            if url.startswith("postgresql://") and "+" not in url.split("://")[0]:
                url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
            return url
        return (
            f"postgresql+asyncpg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    # ── Redis ─────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379"

    # ── LLM ───────────────────────────────────────────────
    llm_endpoint: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-v4-flash"
    # Provider credentials are user-owned and resolved from the encrypted
    # credential store. Global keys are intentionally unsupported.
    llm_api_key: str = ""
    llm_backup_endpoint: str = ""
    llm_backup_model: str = ""
    llm_backup_api_key: str = ""
    llm_planner_model: str = ""
    llm_knowledge_model: str = ""
    llm_coder_model: str = ""
    llm_quality_model: str = ""
    llm_reflection_model: str = ""
    llm_module_model: str = ""
    llm_manim_model: str = ""
    llm_timeout_seconds: float = Field(default=120.0, ge=1, le=600)
    # ``auto`` uses provider capability defaults (DeepSeek/MaaS currently use
    # JSON mode); ``json_schema`` opts into strict OpenAI-compatible schemas
    # and automatically falls back to JSON mode when the endpoint rejects it.
    llm_response_format: Literal["auto", "json_object", "json_schema"] = "auto"
    llm_gateway_max_retries: int = Field(default=2, ge=0, le=8)
    llm_gateway_retry_base_seconds: float = Field(default=0.5, ge=0, le=30)
    llm_gateway_max_concurrency: int = Field(default=8, ge=1, le=128)
    llm_circuit_failure_threshold: int = Field(default=5, ge=1, le=100)
    llm_circuit_reset_seconds: float = Field(default=30.0, ge=1, le=3600)
    llm_input_cost_per_million: float = Field(default=0.0, ge=0)
    llm_output_cost_per_million: float = Field(default=0.0, ge=0)
    llm_request_max_tokens: int = Field(default=200_000, ge=1, le=10_000_000)
    llm_request_max_cost_usd: float = Field(default=10.0, ge=0.01, le=10_000)
    byok_required: bool = True

    @field_validator("byok_required", mode="before")
    @classmethod
    def _require_byok(cls, value: object) -> bool:
        if value is True or (isinstance(value, str) and value.strip().lower() in {"1", "true", "yes", "on"}):
            return True
        raise ValueError("BYOK_REQUIRED cannot be disabled")
    credential_kms_backend: Literal["local", "http"] = "local"
    credential_kek_b64: str = ""
    credential_kek_version: str = "local-v1"
    credential_fingerprint_key_b64: str = ""
    credential_kms_wrap_url: str = ""
    credential_kms_unwrap_url: str = ""
    credential_kms_bearer_token: str = ""
    credential_kms_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    credential_cache_seconds: int = Field(default=30, ge=0, le=300)
    deepseek_endpoint: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"
    dashscope_endpoint: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    dashscope_model: str = "qwen-plus"
    dashscope_embedding_model: str = "text-embedding-v4"

    # ── Embedding ─────────────────────────────────────────
    embedding_endpoint: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-v4"
    embedding_api_key: str = ""
    # The configured Alibaba-compatible text-embedding-v4 endpoint returns
    # 1024-dimensional vectors. Keep this explicit: pgvector dimensions must
    # match the provider response exactly.
    embedding_dimension: int = Field(default=1024, ge=1, le=8192)
    # Every persisted vector in the shared knowledge index uses this model.
    knowledge_embedding_model: str = "text-embedding-v4"
    unified_evidence_enabled: bool = False  # Gray rollout; remove legacy routing after quality acceptance.
    knowledge_v2_enabled: bool = False
    teaching_evidence_enabled: bool = False  # Candidate rollout; semantic/coverage acceptance required before enabling.
    structured_material_enabled: bool = False  # Versioned v3 candidate; keep old parser readable during rollout.
    agentic_rag_enabled: bool = False  # Goal-level retrieval/repair candidate; acceptance required.
    reranker_model_dir: Path = Path(__file__).resolve().parent / ".cache/models/bge-reranker-v2-m3"
    reranker_device: Literal["auto", "cpu", "cuda"] = "auto"
    web_search_enabled: bool = False  # Enable only after provider and evidence acceptance.
    agentic_open_rag_enabled: bool = False  # Candidate open-scope evidence loop; requires agentic_rag_enabled.
    tavily_api_key: str = Field(default="", repr=False)
    web_search_daily_credits: int = Field(default=30, ge=0, le=10000)
    web_search_monthly_credits: int = Field(default=300, ge=0, le=100000)

    # ── 知识库 ────────────────────────────────────────────
    knowledge_search_top_k: int = 5
    knowledge_similarity_threshold: float = 0.7
    retrieval_query_count: int = Field(default=3, ge=1, le=5)
    retrieval_context_max_chars: int = Field(default=6000, ge=500, le=30000)

    # ── Agent ─────────────────────────────────────────────
    agent_log_level: str = "INFO"
    agent_max_retries: int = 3
    agent_timeout_ms: int = 120_000
    quality_score_threshold: float = 0.6  # 低于此分数触发 Reflection
    max_reflection_cycles: int = 3
    max_replan_cycles: int = Field(default=3, ge=1, le=10)
    module_generation_concurrency: int = Field(default=3, ge=1, le=16)
    tool_calling_enabled: bool = True
    tool_max_rounds: int = Field(default=3, ge=1, le=8)
    tool_max_calls: int = Field(default=8, ge=1, le=32)
    tool_max_concurrency: int = Field(default=3, ge=1, le=16)
    tool_timeout_seconds: float = Field(default=10.0, ge=0.1, le=120)
    tool_result_max_chars: int = Field(default=12000, ge=500, le=100000)
    sse_stream_lease_seconds: int = Field(default=90, ge=15, le=600)
    sse_stream_poll_seconds: float = Field(default=0.5, ge=0.1, le=10)
    sse_event_retention_hours: int = Field(default=24, ge=1, le=168)
    readiness_timeout_seconds: float = Field(default=3.0, ge=0.5, le=30)

    # ── 文件存储 ──────────────────────────────────────────
    upload_dir: Path = Path("data/uploads")
    upload_max_size_bytes: int = 52_428_800  # 50 MB
    material_retention_days: int = Field(default=30, ge=1, le=3650)
    material_cleanup_interval_seconds: int = Field(default=21600, ge=60, le=604800)
    material_parse_execution_mode: Literal["inline", "sandbox"] = "inline"
    material_sandbox_dir: Path = Path("data/material-sandbox")
    material_parse_timeout_seconds: int = Field(default=600, ge=5, le=1800)
    material_parse_result_max_bytes: int = Field(
        default=2 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024
    )
    material_index_result_max_bytes: int = Field(
        default=64 * 1024 * 1024, ge=1024, le=128 * 1024 * 1024
    )
    allowed_upload_types: list[str] = [
        "application/pdf",
        "text/plain",
        "text/markdown",
        "text/x-python",
        "text/x-csrc",
        "text/x-java-source",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ]
    artifact_store_backend: Literal["local", "minio"] = "local"
    artifact_store_dir: Path = Path("data/artifacts")
    minio_endpoint: str = "localhost:9000"
    minio_public_endpoint: str = "localhost:9000"
    # Compose historically names these MINIO_USER / MINIO_PASSWORD while the
    # application-facing names are MINIO_ACCESS_KEY / MINIO_SECRET_KEY. Accept
    # both so a host-run API and container workers share one .env file.
    minio_access_key: str = Field(
        default="",
        validation_alias=AliasChoices("MINIO_ACCESS_KEY", "MINIO_USER"),
    )
    minio_secret_key: str = Field(
        default="",
        validation_alias=AliasChoices("MINIO_SECRET_KEY", "MINIO_PASSWORD"),
    )
    minio_bucket: str = "eduflow-artifacts"
    minio_secure: bool = False

    # ── 导出 ──────────────────────────────────────────────
    # 默认放到用户目录下，避免放在项目内触发 uvicorn --reload 重启
    export_dir: Path = Path.home() / ".eduflow" / "exports"
    manim_timeout_seconds: int = 600
    # Host/API remains disabled by default; video startup explicitly selects queue.
    manim_execution_mode: Literal["disabled", "queue", "worker"] = "disabled"
    # Deterministic compilation is the reliable/fast default. The optional LLM
    # director always falls back to the same compiler before a job can fail.
    manim_script_mode: Literal["deterministic", "llm"] = "deterministic"
    export_worker_poll_seconds: float = Field(default=2.0, ge=0.2, le=60)
    export_sandbox_claim_stale_seconds: int = Field(default=120, ge=10, le=86400)
    export_worker_heartbeat_seconds: float = Field(default=30.0, ge=1, le=300)
    export_worker_max_attempts: int = Field(default=3, ge=1, le=10)
    export_retry_base_seconds: float = Field(default=5.0, ge=0.1, le=3600)
    export_retry_max_seconds: float = Field(default=300.0, ge=0.1, le=86400)
    export_max_artifact_bytes: int = Field(default=500 * 1024 * 1024, ge=1)
    export_max_workspace_bytes: int = Field(default=1024 * 1024 * 1024, ge=1)
    export_max_workspace_files: int = Field(default=5000, ge=1, le=100000)
    ffmpeg_path: str = ""  # FFmpeg 目录路径，留空则自动从 PATH 查找

    # ── 通用后台任务 ──────────────────────────────────────
    task_worker_poll_seconds: float = Field(default=2.0, ge=0.2, le=60)
    task_worker_heartbeat_seconds: float = Field(default=30.0, ge=1, le=300)
    task_worker_lease_seconds: int = Field(default=300, ge=30, le=3600)
    task_worker_max_attempts: int = Field(default=3, ge=1, le=10)
    task_retry_base_seconds: float = Field(default=5.0, ge=0.1, le=3600)
    task_retry_max_seconds: float = Field(default=300.0, ge=0.1, le=86400)
    external_sync_enabled: bool = True
    external_sync_scheduler_seconds: int = Field(default=3600, ge=60, le=86400)

    # ── 认证 ──────────────────────────────────────────────
    # 本地/既有测试默认兼容匿名模式；Compose 生产入口显式开启。
    auth_required: bool = False
    auth_cookie_secure: bool = False
    auth_session_days: int = Field(default=14, ge=1, le=90)
    auth_allow_registration: bool = True
    auth_require_email_verification: bool = False
    auth_registration_challenge_required: bool = False
    auth_registration_challenge_secret: str = ""
    auth_registration_challenge_difficulty: int = Field(default=3, ge=1, le=6)
    auth_token_minutes: int = Field(default=30, ge=5, le=1440)
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    auth_login_attempts: int = Field(default=10, ge=1, le=1000)
    auth_login_window_seconds: int = Field(default=300, ge=1, le=86400)
    auth_register_attempts: int = Field(default=5, ge=1, le=1000)
    auth_register_window_seconds: int = Field(default=3600, ge=1, le=86400)
    api_write_rate_limit: int = Field(default=120, ge=1, le=10000)
    api_write_rate_window_seconds: int = Field(default=60, ge=1, le=86400)
    api_generation_rate_limit: int = Field(default=20, ge=1, le=1000)
    api_generation_rate_window_seconds: int = Field(default=300, ge=1, le=86400)
    audit_retention_days: int = Field(default=90, ge=7, le=3650)
    audit_archive_max_events: int = Field(default=10000, ge=1, le=100000)
    audit_archive_hmac_key: str = ""

    # Public beta infrastructure quotas. Provider token charges belong to BYOK users.
    quota_generation_daily: int = Field(default=5, ge=1, le=10000)
    quota_generation_monthly: int = Field(default=50, ge=1, le=100000)
    quota_video_daily: int = Field(default=1, ge=0, le=1000)
    quota_video_monthly: int = Field(default=5, ge=0, le=10000)
    quota_projects: int = Field(default=50, ge=1, le=100000)
    quota_material_bytes: int = Field(default=500 * 1024 * 1024, ge=1)
    quota_artifact_bytes: int = Field(default=2 * 1024 * 1024 * 1024, ge=1)
    quota_generation_concurrent: int = Field(default=1, ge=1, le=100)
    quota_video_concurrent: int = Field(default=1, ge=1, le=100)
    # Public video export stays off until task-level isolation has been
    # implemented and reviewed. Admins can still exercise the queue locally.
    video_public_enabled: bool = False
    video_public_isolation_approved: bool = False

    # OTLP/HTTP tracing. Header value uses the standard comma-separated
    # key=value format and must be injected by the deployment secret manager.
    otel_enabled: bool = False
    otel_service_name: str = "eduflow-agent"
    otel_exporter_otlp_endpoint: str = ""
    otel_exporter_otlp_headers: str = ""
    otel_trace_sample_ratio: float = Field(default=0.1, ge=0.0, le=1.0)


@lru_cache
def get_settings() -> Settings:
    """获取配置单例。"""
    return Settings()


def validate_runtime_settings(settings: Settings) -> None:
    """Fail closed when a staging/production deployment uses unsafe defaults."""
    if settings.environment not in {"staging", "production"}:
        return
    errors: list[str] = []
    if not settings.auth_required:
        errors.append("AUTH_REQUIRED must be true")
    if not settings.auth_cookie_secure:
        errors.append("AUTH_COOKIE_SECURE must be true")
    if not settings.enforce_origin_check:
        errors.append("ENFORCE_ORIGIN_CHECK must be true")
    if not settings.public_origin.startswith("https://"):
        errors.append("PUBLIC_ORIGIN must use https")
    if settings.expose_api_docs:
        errors.append("EXPOSE_API_DOCS must be false")
    if not settings.metrics_access_token:
        errors.append("METRICS_ACCESS_TOKEN must be provided for internal scrapes")
    if not settings.byok_required:
        errors.append("BYOK_REQUIRED must be true")
    if settings.credential_kms_backend != "http":
        errors.append("CREDENTIAL_KMS_BACKEND must be http")
    if not settings.credential_kms_wrap_url.startswith("https://"):
        errors.append("CREDENTIAL_KMS_WRAP_URL must use https")
    if not settings.credential_kms_unwrap_url.startswith("https://"):
        errors.append("CREDENTIAL_KMS_UNWRAP_URL must use https")
    if not settings.credential_kms_bearer_token:
        errors.append("CREDENTIAL_KMS_BEARER_TOKEN must be provided by the secret manager")
    if not settings.credential_fingerprint_key_b64:
        errors.append("CREDENTIAL_FINGERPRINT_KEY_B64 must be provided by the secret manager")
    else:
        try:
            fingerprint_key = base64.b64decode(settings.credential_fingerprint_key_b64, validate=True)
            if len(fingerprint_key) < 32:
                errors.append("CREDENTIAL_FINGERPRINT_KEY_B64 must decode to at least 32 bytes")
        except Exception:
            errors.append("CREDENTIAL_FINGERPRINT_KEY_B64 must be valid base64")
    for label, endpoint, expected_host in (
        ("DEEPSEEK_ENDPOINT", settings.deepseek_endpoint, "api.deepseek.com"),
        ("DASHSCOPE_ENDPOINT", settings.dashscope_endpoint, "dashscope.aliyuncs.com"),
    ):
        parsed = urlsplit(endpoint)
        try:
            port = parsed.port
        except ValueError:
            port = -1
        if (
            parsed.scheme != "https"
            or (parsed.hostname or "").lower() != expected_host
            or port not in {None, 443}
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            errors.append(f"{label} must be the HTTPS {expected_host} endpoint")
    if settings.llm_api_key or settings.embedding_api_key or settings.llm_backup_api_key:
        errors.append("Global LLM/embedding keys must be empty; production uses BYOK only")
    if not settings.trusted_proxy_ips:
        errors.append("TRUSTED_PROXY_IPS must name the ingress proxy network")
    if settings.auth_allow_registration and not settings.auth_require_email_verification:
        errors.append("AUTH_REQUIRE_EMAIL_VERIFICATION must be true when registration is open")
    if settings.auth_allow_registration and (not settings.smtp_host or not settings.smtp_from):
        errors.append("SMTP_HOST and SMTP_FROM are required when registration is open")
    if settings.auth_allow_registration and settings.auth_registration_challenge_required and not settings.auth_registration_challenge_secret:
        errors.append("AUTH_REGISTRATION_CHALLENGE_SECRET is required when registration challenges are enabled")
    if errors:
        raise RuntimeError("Unsafe production configuration: " + "; ".join(errors))
