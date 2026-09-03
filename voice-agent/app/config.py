from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    # Safe defaults: opt in explicitly for local debugging.
    debug: bool = False
    log_level: str = "INFO"
    debug_transcripts: bool = False

    host: str = "0.0.0.0"
    port: int = 8000

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""
    verify_twilio_signature: bool = True

    public_base_url: str = ""
    public_wss_url: str = ""

    stt_provider: str = "faster_whisper"
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    indicconformer_enabled: bool = False
    indicconformer_model_path: str = ""

    llm_provider: str = "ollama"
    llm_base_url: str = ""
    llm_model: str = "qwen3:14b"
    llm_api_key: str = "not-needed"
    llm_timeout_seconds: float = 90.0
    # Preferred aliases (map onto llm_*). Env: OLLAMA_BASE_URL / OLLAMA_MODEL
    ollama_base_url: str = ""
    ollama_model: str = ""
    # Keep model resident in VRAM between turns (Ollama). "-1" = forever; "30m" etc.
    ollama_keep_alive: str = "30m"
    nlg_use_llm: bool = True
    # Qwen3 reasons before answering by default. On a live call that triples
    # generation and overruns max_tokens (truncated JSON → parse retry → 2x cost).
    llm_disable_thinking: bool = True
    # agentic = Qwen semantic brain (recommended). llm_first ≈ agentic. heuristic = offline only.
    language_agent_mode: str = "agentic"
    # Language brain: semantic understanding + financial critic (Hybrid B complements).
    semantic_agent_enabled: bool = True
    extraction_critic_enabled: bool = True
    semantic_tool_loop_enabled: bool = True
    semantic_tool_loop_max_steps: int = 2

    cors_origins: str = "*"
    chat_api_token: str = ""

    # Architecture X-ray / observability
    trace_logging_enabled: bool = True
    trace_redaction: bool = True
    trace_store_max_turns: int = 200
    # Allow /api/dev/trace/* in production when true (still requires CHAT_API_TOKEN).
    trace_debug_api: bool = False
    # LangGraph orchestration of existing Hybrid B nodes (not a civic-ticket rewrite).
    langgraph_enabled: bool = True
    langgraph_max_extract_retries: int = 1

    @property
    def is_production(self) -> bool:
        return self.app_env.lower().strip() == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        raw = (self.cors_origins or "").strip()
        if not raw or raw == "*":
            if self.is_production:
                return []
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]

    tts_provider: str = "edge"
    tts_fallback: str = "espeak"
    tts_device: str = "cpu"
    tts_voice: str = "hi-IN-SwaraNeural"
    # IndicF5 (open-source Indian TTS). Empty path → load from Hugging Face repo id.
    indicf5_model_path: str = ""
    indicf5_repo_id: str = "ai4bharat/IndicF5"
    indicf5_ref_audio: str = ""
    indicf5_ref_text: str = (
        "ਭਹੰਪੀ ਵਿੱਚ ਸਮਾਰਕਾਂ ਦੇ ਭਵਨ ਨਿਰਮਾਣ ਕਲਾ ਦੇ ਵੇਰਵੇ ਗੁੰਝਲਦਾਰ ਅਤੇ ਹੈਰਾਨ ਕਰਨ ਵਾਲੇ ਹਨ, "
        "ਜੋ ਮੈਨੂੰ ਖੁਸ਼ ਕਰਦੇ ਹਨ।"
    )
    indicf5_ref_prompt_file: str = "prompts/PAN_F_HAPPY_00001.wav"
    indicf5_sample_rate: int = 24000
    # GPU quality knobs for F5 infer_process (higher NFE = clearer, slower).
    indicf5_nfe_step: int = 48
    indicf5_cfg_strength: float = 2.0
    indicf5_speed: float = 0.95

    telephony_sample_rate: int = 8000
    internal_sample_rate: int = 16000
    telephony_codec: str = "mulaw"

    vad_threshold: float = 0.45
    vad_min_speech_ms: int = 250
    vad_min_silence_ms: int = 700

    default_language: str = "hi"
    max_conversation_turns: int = 50
    max_call_duration_seconds: int = 1800
    max_failures: int = 3

    grievance_output_dir: str = "./data/grievances"
    call_log_dir: str = "./data/calls"

    vllm_gpu_memory_utilization: float = 0.85
    vllm_max_model_len: int = 4096

    @property
    def resolved_llm_base_url(self) -> str:
        """Central Ollama/OpenAI base — prefer OLLAMA_BASE_URL when set."""
        return (self.ollama_base_url or self.llm_base_url or "").rstrip("/")

    @property
    def resolved_llm_model(self) -> str:
        """Central model name — prefer OLLAMA_MODEL when set. Never hardcode in call sites."""
        return (self.ollama_model or self.llm_model or "").strip()

    @property
    def openai_compat_base_url(self) -> str:
        raw = self.resolved_llm_base_url
        if not raw:
            return ""
        return raw if raw.endswith("/v1") else raw + "/v1"

    @property
    def ollama_chat_url(self) -> str:
        raw = self.resolved_llm_base_url
        if not raw:
            return ""
        if raw.endswith("/api/chat"):
            return raw
        return raw + "/api/chat"

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "ollama":
            return bool(self.ollama_chat_url and self.resolved_llm_model)
        return bool(self.openai_compat_base_url and self.resolved_llm_model)

    @property
    def is_agentic_language(self) -> bool:
        mode = (self.language_agent_mode or "agentic").strip().lower()
        return mode in {"agentic", "llm_first"}

    @property
    def twilio_configured(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_auth_token)

    def grievance_dir(self) -> Path:
        p = Path(self.grievance_output_dir)
        if not p.is_absolute():
            p = ROOT / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    def call_log_dir_path(self) -> Path:
        p = Path(self.call_log_dir)
        if not p.is_absolute():
            p = ROOT / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    def public_stream_url(self, call_id: str = "") -> str:
        if self.public_wss_url:
            base = self.public_wss_url.rstrip("/")
        else:
            raw = self.public_base_url.rstrip("/")
            if raw.startswith("https://"):
                base = "wss://" + raw[len("https://") :] + "/api/twilio/media-stream"
            elif raw.startswith("http://"):
                base = "ws://" + raw[len("http://") :] + "/api/twilio/media-stream"
            else:
                base = "ws://127.0.0.1:8000/api/twilio/media-stream"
        if call_id:
            sep = "&" if "?" in base else "?"
            return f"{base}{sep}call_id={call_id}"
        return base


@lru_cache
def get_settings() -> Settings:
    return Settings()
