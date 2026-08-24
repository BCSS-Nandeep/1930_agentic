"""IndicF5 open-source Indian TTS provider (AI4Bharat).

GPU-oriented path: keep DiT + Vocos on CUDA, call ``infer_process`` directly
with tunable NFE / CFG (stock ``INF5Model.forward`` does CPU pydub post and
hides quality knobs).

Returns PCM s16le mono 16 kHz for the voice pipeline.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import time
from pathlib import Path

import numpy as np

from app.audio.normalization import normalize_for_tts
from app.audio.resampler import resample
from app.config import get_settings
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics
from app.tts.base import TTSProvider

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CACHE_DIR = ROOT / "data" / "models" / "indicf5"


class IndicF5Provider(TTSProvider):
    name = "indicf5"

    def __init__(self) -> None:
        self._ready = False
        self._error = "IndicF5 not loaded"
        self._ema_model = None
        self._vocoder = None
        self._ref_audio: str = ""
        self._ref_text: str = ""
        self._ref_cache = None  # (audio_tensor_path_or_preprocessed, text)
        self._sample_rate = 24000
        self._device = "cpu"
        self._nfe_step = 32
        self._cfg_strength = 2.0
        self._speed = 1.0
        self._dtype = None

    def load(self) -> None:
        if self._ready:
            return
        s = get_settings()
        try:
            import torch  # noqa: F401
        except ImportError as exc:
            self._error = (
                "IndicF5 requires torch + transformers. "
                "Install optional GPU stack or keep TTS_PROVIDER=edge."
            )
            raise RuntimeError(self._error) from exc

        model_dir = self._resolve_model_dir(s)
        self._device = self._resolve_device(s.tts_device)
        self._sample_rate = int(s.indicf5_sample_rate or 24000)
        self._ref_text = (s.indicf5_ref_text or "").strip()
        self._ref_audio = self._resolve_ref_audio(s)
        self._nfe_step = max(16, int(getattr(s, "indicf5_nfe_step", 32) or 32))
        self._cfg_strength = float(getattr(s, "indicf5_cfg_strength", 2.0) or 2.0)
        self._speed = float(getattr(s, "indicf5_speed", 1.0) or 1.0)

        log_event(
            "TTS",
            "indicf5_loading",
            model=str(model_dir),
            device=self._device,
            ref=Path(self._ref_audio).name,
            nfe=self._nfe_step,
            cfg=self._cfg_strength,
            speed=self._speed,
        )
        try:
            self._ema_model, self._vocoder = self._load_inf5(
                model_dir, repo_id=s.indicf5_repo_id or "ai4bharat/IndicF5"
            )
            self._warmup()
        except Exception as exc:
            self._error = f"IndicF5 load failed: {exc}"[:300]
            raise RuntimeError(self._error) from exc

        self._ready = True
        self._error = ""
        log_event(
            "TTS",
            "indicf5_ready",
            device=self._device,
            nfe=self._nfe_step,
            cfg=self._cfg_strength,
        )

    def _resolve_model_dir(self, s) -> Path:
        if s.indicf5_model_path:
            path = Path(s.indicf5_model_path)
            if not path.exists():
                self._error = f"IndicF5 path missing: {path}"
                raise RuntimeError(self._error)
            return path
        fallback = DEFAULT_CACHE_DIR / "weights"
        if fallback.exists():
            return fallback
        self._error = (
            "INDICF5_MODEL_PATH not set and default weights missing. "
            "Run: python scripts/download_models.py --indicf5"
        )
        raise RuntimeError(self._error)

    def _load_inf5(self, model_dir: Path, repo_id: str):
        import torch
        from safetensors.torch import load_file

        model_py = model_dir / "model.py"
        if not model_py.exists():
            raise RuntimeError(f"IndicF5 model.py missing under {model_dir}")

        # Remote code wraps vocoder/DiT in torch.compile(); disable for stable load.
        _orig_compile = torch.compile
        torch.compile = lambda *args, **kwargs: (args[0] if args else kwargs.get("model"))  # type: ignore[assignment]
        try:
            sys.path.insert(0, str(model_dir))
            mod_name = "indicf5_inf5_model"
            spec = importlib.util.spec_from_file_location(mod_name, str(model_py))
            if spec is None or spec.loader is None:
                raise RuntimeError("Could not load IndicF5 model.py")
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)

            cfg = mod.INF5Config.from_json_file(str(model_dir / "config.json"))
            cfg.name_or_path = repo_id
            wrapper = mod.INF5Model(cfg)

            weights = model_dir / "model.safetensors"
            if weights.exists():
                state = load_file(str(weights), device="cpu")
                mapped = {_remap_weight_key(k): v for k, v in state.items()}
                ema_state = {k: v for k, v in mapped.items() if not k.startswith("vocoder.")}
                missing, unexpected = wrapper.ema_model.load_state_dict(ema_state, strict=False)
                if missing:
                    log_event("TTS", "indicf5_weights_missing", count=len(missing))
                if unexpected:
                    log_event("TTS", "indicf5_weights_unexpected", count=len(unexpected))

            ema = wrapper.ema_model
            vocoder = wrapper.vocoder
        finally:
            torch.compile = _orig_compile

        # Pin permanently on the target device (Ada: prefer bf16/fp16 compute).
        if self._device.startswith("cuda") and torch.cuda.is_available():
            ema = ema.to(self._device)
            vocoder = vocoder.to(self._device)
            if torch.cuda.is_bf16_supported():
                self._dtype = torch.bfloat16
            else:
                self._dtype = torch.float16
        else:
            ema = ema.to("cpu")
            vocoder = vocoder.to("cpu")
            self._dtype = torch.float32

        ema.eval()
        vocoder.eval()
        return ema, vocoder

    def _warmup(self) -> None:
        """One short CUDA synth so first real turn isn't cold."""
        try:
            _ = self._synthesize_sync("नमस्ते।")
        except Exception as exc:  # noqa: BLE001 — warmup must not block ready
            log_event("TTS", "indicf5_warmup_failed", error=str(exc)[:160])

    def _resolve_device(self, configured: str) -> str:
        requested = (configured or "cpu").lower().strip()
        try:
            import torch
        except ImportError:
            return "cpu"
        if requested.startswith("cuda") and torch.cuda.is_available():
            return "cuda"
        return "cpu"

    def _resolve_ref_audio(self, s) -> str:
        if s.indicf5_ref_audio:
            path = Path(s.indicf5_ref_audio)
            if not path.exists():
                raise RuntimeError(f"INDICF5_REF_AUDIO missing: {path}")
            return str(path)

        cache_dir = DEFAULT_CACHE_DIR
        cache_dir.mkdir(parents=True, exist_ok=True)
        prompt_rel = (s.indicf5_ref_prompt_file or "prompts/PAN_F_HAPPY_00001.wav").lstrip("/")
        local = cache_dir / "prompts" / Path(prompt_rel).name
        if not local.exists():
            local = cache_dir / Path(prompt_rel).name
        if local.exists() and local.stat().st_size > 1000:
            return str(local)

        try:
            from huggingface_hub import hf_hub_download
        except ImportError as exc:
            raise RuntimeError(
                "Set INDICF5_REF_AUDIO to a local WAV, or install huggingface_hub "
                "to auto-download the default IndicF5 prompt."
            ) from exc

        repo = (s.indicf5_repo_id or "ai4bharat/IndicF5").strip()
        prompts_dir = cache_dir / "prompts"
        prompts_dir.mkdir(parents=True, exist_ok=True)
        downloaded = hf_hub_download(
            repo_id=repo,
            filename=prompt_rel,
            local_dir=str(cache_dir),
            local_dir_use_symlinks=False,
        )
        return str(downloaded)

    def _synthesize_sync(self, text: str) -> bytes:
        assert self._ema_model is not None and self._vocoder is not None
        import torch
        from f5_tts.infer.utils_infer import infer_process, preprocess_ref_audio_text

        spoken = normalize_for_tts(text)[:800]
        if not spoken:
            spoken = "।"

        ref_audio, ref_text = preprocess_ref_audio_text(self._ref_audio, self._ref_text)

        with torch.inference_mode():
            # Autocast only on CUDA — diffusion quality benefits from extra NFE on GPU.
            ctx = (
                torch.autocast(device_type="cuda", dtype=self._dtype)
                if self._device.startswith("cuda") and self._dtype is not None
                else torch.autocast(device_type="cpu", enabled=False)
            )
            with ctx:
                audio, _sr, _ = infer_process(
                    ref_audio,
                    ref_text,
                    spoken,
                    self._ema_model,
                    self._vocoder,
                    mel_spec_type="vocos",
                    show_info=lambda *_a, **_k: None,
                    progress=lambda x, *a, **k: x,  # disable tqdm
                    nfe_step=self._nfe_step,
                    cfg_strength=self._cfg_strength,
                    sway_sampling_coef=-1.0,
                    speed=self._speed,
                    device=self._device,
                )

        pcm = _to_pcm16(audio, src_rate=self._sample_rate, dst_rate=16000)
        return pcm

    async def synthesize(self, text: str) -> bytes:
        if not self._ready:
            self.load()
        t0 = time.perf_counter()
        pcm = await asyncio.to_thread(self._synthesize_sync, text)
        metrics.observe_tts((time.perf_counter() - t0) * 1000)
        log_event(
            "TTS",
            "first_audio",
            provider="indicf5",
            ms=int((time.perf_counter() - t0) * 1000),
            bytes=len(pcm),
            nfe=self._nfe_step,
            device=self._device,
        )
        return pcm


def _remap_weight_key(key: str) -> str:
    """Map safetensors keys (saved under torch.compile) onto live ema_model."""
    if key.startswith("ema_model."):
        key = key[len("ema_model.") :]
    return key.replace("_orig_mod.", "")


def _to_pcm16(audio, src_rate: int, dst_rate: int) -> bytes:
    arr = np.asarray(audio)
    if arr.ndim > 1:
        arr = arr.reshape(-1)
    if arr.dtype == np.int16:
        pcm = arr.tobytes()
    else:
        arr = arr.astype(np.float32)
        peak = float(np.max(np.abs(arr))) if arr.size else 0.0
        if peak > 1.0:
            arr = arr / peak
        arr = np.clip(arr, -1.0, 1.0)
        pcm = (arr * 32767.0).astype(np.int16).tobytes()
    if src_rate != dst_rate:
        pcm = resample(pcm, src_rate, dst_rate)
    return pcm
