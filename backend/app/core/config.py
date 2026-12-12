from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# Host layout is repo/backend/app; the backend image uses /app/app. Detect the
# backend application root first so both layouts keep runtime paths under /app.
BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = (
    BACKEND_ROOT.parent if BACKEND_ROOT.name == "backend" else BACKEND_ROOT
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    db_host: str = "127.0.0.1"
    db_port: int = 3307
    db_name: str = "superagent"
    db_user: str = "superagent"
    db_password: str = ""
    test_db_name: str = "superagent_test"
    log_level: str = "INFO"
    service_name: str = "superagent-api"
    db_timeout_seconds: int = 3

    auth_session_cookie: str = "superagent_session"
    auth_session_absolute_seconds: int = 8 * 60 * 60
    auth_session_idle_seconds: int = 30 * 60
    auth_cookie_secure: bool = False
    auth_require_origin: bool = True
    auth_require_csrf: bool = True
    auth_allowed_origins: str = (
        "http://127.0.0.1:5173,http://localhost:5173,"
        "http://127.0.0.1:8080,http://localhost:8080"
    )
    auth_login_max_failures: int = 5
    auth_login_lock_seconds: int = 15 * 60
    auth_max_failed_attempts: int = 10_000
    auth_bootstrap_company_slug: str = ""
    auth_bootstrap_company_name: str = ""
    auth_bootstrap_username: str = ""
    auth_bootstrap_display_name: str = ""
    auth_bootstrap_password: SecretStr = SecretStr("")

    mock_features_enabled: bool = True
    runtime_default_adapter: str = "mock"
    runtime_default_environment: str = "local"
    runtime_allowed_workspace_roots: str = str(
        PROJECT_ROOT / "run" / "runtime-workspaces"
    )
    runtime_default_timeout_seconds: float = 120
    runtime_max_concurrency: int = 4
    runtime_event_buffer_bytes: int = 1024 * 1024
    runtime_display_output_bytes: int = 64 * 1024
    runtime_protocol_line_bytes: int = 4 * 1024 * 1024
    runtime_stop_grace_seconds: float = 5
    runtime_cleanup_grace_seconds: float = 5
    runtime_handle_retention_seconds: float = 10 * 60
    runtime_environment_allowlist: str = (
        "PATH,HOME,CODEX_HOME,LANG,LC_ALL,TZ,"
        "HTTPS_PROXY,HTTP_PROXY,NO_PROXY,SSL_CERT_FILE,SSL_CERT_DIR"
    )
    runtime_passthrough_environment: str = ""

    runtime_mock_scenario: str = "success"
    runtime_codex_executable: str = "codex"
    runtime_codex_docker_program: str = "/usr/local/bin/codex"
    runtime_codex_use_user_config: bool = False

    runtime_docker_executable: str = "docker"
    runtime_docker_image: str = "superagent-runtime-mock:06"
    runtime_docker_user: str = "65532:65532"
    runtime_docker_cpu_limit: str = "1.0"
    runtime_docker_memory_limit: str = "512m"
    runtime_docker_pids_limit: int = 128

    chat_identity: str = "local-dev-user"
    chat_agent_id: str = "superagent.default"
    chat_model_id: str | None = None
    chat_max_message_bytes: int = 32 * 1024
    chat_max_reply_bytes: int = 1024 * 1024
    chat_event_queue_max_events: int = 256
    chat_event_queue_max_bytes: int = 256 * 1024
    chat_save_max_retries: int = 3
    task_draft_ttl_seconds: int = 30 * 60
    agent_draft_ttl_seconds: int = 30 * 60
    agent_max_name_chars: int = 200
    agent_max_role_bytes: int = 8 * 1024
    agent_max_personality_bytes: int = 8 * 1024
    agent_max_skills: int = 20
    agent_max_per_owner: int = 50
    agent_allowed_execution_configs: str = ""
    agent_material_max_bytes: int = 2 * 1024 * 1024

    mcp_server_name: str = "superagent-platform"
    mcp_server_url: str = "http://127.0.0.1:8000/mcp"
    mcp_grant_ttl_seconds: int = 15 * 60
    mcp_max_request_body_bytes: int = 256 * 1024
    mcp_allowed_hosts: str = (
        "127.0.0.1:*,localhost:*,backend:*,app:*"
    )
    mcp_allowed_origins: str = (
        "http://127.0.0.1:*,http://localhost:*"
    )

    task_identity: str = "local-dev-user"
    task_agent_id: str = "superagent.default"
    task_model_id: str | None = None
    task_allowed_tools: str = "Read,Write,Edit,Bash"
    task_max_concurrency: int = 2
    task_scheduler_scan_seconds: float = 5
    task_watchdog_scan_seconds: float = 30
    task_no_output_seconds: float = 120
    task_handle_timeout_seconds: float = 30
    task_max_title_chars: int = 200
    task_max_goal_bytes: int = 32 * 1024
    task_max_acceptance_bytes: int = 32 * 1024
    task_max_review_comment_bytes: int = 8 * 1024
    task_event_max_bytes: int = 1024 * 1024
    task_result_max_bytes: int = 1024 * 1024
    task_file_max_bytes: int = 5 * 1024 * 1024
    task_artifacts_limit: int = 20
    task_template_max_total_bytes: int = 10 * 1024 * 1024
    task_template_root: str = str(BACKEND_ROOT / "templates")
    task_artifact_subdir: str = "results"
    task_final_save_max_retries: int = 3
    task_final_save_retry_seconds: float = 1
    task_shutdown_timeout_seconds: float = 10

    collaboration_invite_ttl_seconds: int = 24 * 60 * 60
    collaboration_project_context_chars: int = 6000
    collaboration_project_file_max_bytes: int = 5 * 1024 * 1024
    collaboration_require_docker: bool = True
    collaboration_max_projects_per_user: int = 100
    collaboration_max_agent_members: int = 100
    collaboration_history_limit: int = 20
    collaboration_history_max_bytes: int = 64 * 1024

    automation_scheduler_enabled: bool = True
    automation_scheduler_scan_seconds: float = 30
    automation_scheduler_batch_size: int = 100
    automation_max_name_chars: int = 200
    automation_max_goal_bytes: int = 32 * 1024
    automation_max_acceptance_bytes: int = 32 * 1024
    automation_runs_page_size: int = 20

    inbox_identity: str = "local-dev-user"
    inbox_mock_source_enabled: bool = True
    inbox_scheduler_enabled: bool = True
    inbox_scheduler_scan_seconds: float = 5
    inbox_tracking_scan_seconds: float = 10
    inbox_analysis_max_concurrency: int = 1
    inbox_max_events_per_batch: int = 50
    inbox_scan_candidate_limit: int = 300
    inbox_input_max_bytes: int = 64 * 1024
    inbox_event_text_max_bytes: int = 32 * 1024
    inbox_result_max_bytes: int = 64 * 1024
    inbox_summary_max_bytes: int = 8 * 1024
    inbox_explanation_max_bytes: int = 4 * 1024
    inbox_goal_max_bytes: int = 32 * 1024
    inbox_acceptance_max_bytes: int = 32 * 1024
    inbox_detail_max_bytes: int = 8 * 1024
    inbox_proposal_ttl_seconds: int = 30 * 60
    inbox_p1_wait_seconds: int = 60 * 60
    inbox_p2_wait_seconds: int = 24 * 60 * 60
    inbox_batch_max_attempts: int = 3
    inbox_retry_delay_seconds: int = 60
    inbox_retry_delay_2_seconds: int = 300
    inbox_auto_create_task_enabled: bool = False
    inbox_advance_mock_clarification_enabled: bool = False
    inbox_advancement_daily_limit: int = 10
    inbox_advancement_task_request_limit: int = 2
    inbox_task_input_template_id: str = "member-feature-code"
    inbox_mock_task_clarification: bool = True

    skill_max_name_chars: int = 200
    skill_max_description_chars: int = 1000
    skill_max_content_bytes: int = 200 * 1024

    connector_identity: str = "local-dev-user"
    connector_admin_identity: str = "local-dev-user"
    connector_credential_key: SecretStr = SecretStr("")
    connector_credential_key_version: str = "v1"
    connector_allow_loopback_http: bool = False
    connector_allowed_hosts: str = ""
    connector_test_allowed_hosts: str = ""
    connector_connect_timeout_seconds: float = 10
    connector_read_timeout_seconds: float = 30
    connector_max_response_bytes: int = 256 * 1024
    connector_max_tools: int = 200
    connector_max_tool_description_chars: int = 1000
    connector_max_schema_bytes: int = 16 * 1024
    connector_max_token_bytes: int = 8 * 1024
    connector_chat_allowlist: str = ""
    connector_chat_required: str = ""
    connector_task_allowlist: str = ""
    connector_task_required: str = ""

    def database_url(self) -> URL:
        return URL.create(
            "mysql+pymysql",
            username=self.db_user,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"charset": "utf8mb4"},
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
