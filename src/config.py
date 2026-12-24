import os
from pathlib import Path
from typing import Dict, Any, Optional

# Base paths
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

# Gracefully load .env if python-dotenv is installed
try:
    from dotenv import load_dotenv
    if (ROOT_DIR / ".env").exists():
        load_dotenv(ROOT_DIR / ".env")
    elif (ROOT_DIR / "env").exists():
        load_dotenv(ROOT_DIR / "env")
except ImportError:
    # Minimal fallback parser for .env / env
    env_file = ROOT_DIR / ".env" if (ROOT_DIR / ".env").exists() else (ROOT_DIR / "env")
    if env_file.exists():
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


ALLOWED_ENV_KEYS = {
    "BRVA_API_BASE_URL",
    "OFFICIAL_TEST_TOKEN",
    "BRVA_AGENT_API_KEY",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "LLM_PROVIDER",
    "OLLAMA_BASE_URL",
    "OLLAMA_MODEL",
    "TEST_PILOT_USERNAME",
    "TEST_PILOT_PASSWORD",
    "MAX_REFLECTION_RETRIES",
    "AGENT_TIMEOUT",
    "ROUTING_MODE",
}


def _sanitize_env_value(value: Any) -> str:
    return str(value).replace("\r", "").replace("\n", "")


def parse_secret_string(content: str) -> Dict[str, str]:
    """
    Parses allowlisted key-value pairs from a text string (e.g. sercet.txt, secret.txt, or uploaded file),
    sets corresponding environment variables, and returns a dictionary of mapped settings.
    """
    loaded: Dict[str, str] = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            v = _sanitize_env_value(v.strip().strip("'").strip('"'))
            ku = k.upper()
            if ku in ("API_SERVER", "BRVA_API_BASE_URL", "BASE_URL"):
                os.environ["BRVA_API_BASE_URL"] = v
                loaded["BRVA_API_BASE_URL"] = v
            elif ku in ("CREWCENTER_TOKEN", "OFFICIAL_TEST_TOKEN", "TEST_PILOT_TOKEN", "BACKEND_KEY", "PILOT_TOKEN", "TOKEN", "CREW_TOKEN", "CREWCENTER_KEY", "PILOT_KEY", "BEARER_TOKEN"):
                os.environ["OFFICIAL_TEST_TOKEN"] = v
                loaded["OFFICIAL_TEST_TOKEN"] = v
            elif ku in ("BRVA_AGENT_API_KEY", "X_AGENT_KEY"):
                os.environ["BRVA_AGENT_API_KEY"] = v
                loaded["BRVA_AGENT_API_KEY"] = v
            elif ku in ("LLM_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "API_KEY", "GEMINI_KEY", "GEMINI_APIKEY"):
                os.environ["GEMINI_API_KEY"] = v
                loaded["GEMINI_API_KEY"] = v
            elif ku in ("TEST_PILOT_USERNAME", "PILOT_USERNAME", "CREWCENTER_USERNAME", "TEST_USERNAME"):
                os.environ["TEST_PILOT_USERNAME"] = v
                loaded["TEST_PILOT_USERNAME"] = v
            elif ku in ("TEST_PILOT_PASSWORD", "PILOT_PASSWORD", "CREWCENTER_PASSWORD", "TEST_PASSWORD"):
                os.environ["TEST_PILOT_PASSWORD"] = v
                loaded["TEST_PILOT_PASSWORD"] = v
            elif ku in ALLOWED_ENV_KEYS:
                os.environ[ku] = v
                loaded[ku] = v
    return loaded


def load_secret_file(target_path: Optional[Path] = None) -> Dict[str, str]:
    """
    Loads secret credentials from .env, secret.txt, or sercet.txt (or target_path) if present.
    Supports API_SERVER, CREWCENTER_TOKEN, BACKEND_KEY, LLM_API_KEY, OFFICIAL_TEST_TOKEN, etc.
    Returns the loaded dictionary of settings.
    """
    targets = [target_path] if target_path else [
        ROOT_DIR / ".env",
        ROOT_DIR / "env",
        ROOT_DIR / ".env.txt",
        ROOT_DIR / "secret.txt",
        ROOT_DIR / "sercet.txt",
    ]
    for s_path in targets:
        if s_path and s_path.exists():
            try:
                with open(s_path, "r", encoding="utf-8") as f:
                    data = parse_secret_string(f.read())
                    if data:
                        if "config" in globals() and globals()["config"] is not None:
                            globals()["config"].refresh()
                        return data
            except Exception as e:
                print(f"[Config] Warning loading {s_path.name}: {e}")
    return {}


# Load private secrets from sercet.txt / secret.txt
load_secret_file()


SUPPORTED_PROVIDERS = ["gemini", "ollama", "offline", "auto"]
SUPPORTED_ROUTING_MODES = ["two_stage_llm", "hybrid", "llm_first", "deterministic"]
SUPPORTED_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
]
SUPPORTED_OLLAMA_MODELS = [
    "qwen2.5:7b",
    "qwen2.5:3b",
    "llama3.2:3b",
    "llama3.1:8b",
    "llama3",
    "qwen2.5",
    "mistral",
    "deepseek-r1",
]


def clean_api_url(url: Optional[str]) -> str:
    """Normalizes the API base URL, trimming trailing slashes and redundant '/api' suffixes."""
    s = (url or "").strip().rstrip("/")
    if s.endswith("/api"):
        s = s[:-4].rstrip("/")
    return s or "https://api.eva-virtual.com"


class Config:
    ROOT_DIR: Path = ROOT_DIR
    DATA_DIR: Path = DATA_DIR

    # LLM Provider Configuration ('auto' | 'ollama' | 'gemini' | 'offline')
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "auto").lower()

    # Routing Mode ('hybrid' | 'llm_first' | 'deterministic')
    ROUTING_MODE: str = os.getenv("ROUTING_MODE", "hybrid").lower()

    # Ollama Settings (Local or LAN Server, e.g. http://192.168.0.216:11434)
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "llama3")
    OLLAMA_TIMEOUT_SECONDS: float = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "60.0"))

    # Gemini Settings (Google Cloud AI)
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY") or os.getenv("LLM_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    # Backend Connection
    BRVA_API_BASE_URL: str = clean_api_url(os.getenv("BRVA_API_BASE_URL") or os.getenv("API_SERVER") or "https://api.eva-virtual.com")
    BRVA_AGENT_API_KEY: str = os.getenv("BRVA_AGENT_API_KEY") or os.getenv("X_AGENT_KEY") or ""

    # Execution & Safety
    BACKEND_TIMEOUT_SECONDS: float = float(os.getenv("BACKEND_TIMEOUT_SECONDS", "5.0"))
    FALLBACK_TO_LOCAL: bool = os.getenv("FALLBACK_TO_LOCAL", "true").lower() in ("true", "1", "yes")

    # Official Test Pilot & Credentials (loaded from sercet.txt, .env, or env)
    OFFICIAL_TEST_TOKEN: str = os.getenv("OFFICIAL_TEST_TOKEN") or os.getenv("CREWCENTER_TOKEN") or os.getenv("TEST_PILOT_TOKEN") or os.getenv("PILOT_TOKEN") or ""
    TEST_PILOT_USERNAME: str = os.getenv("TEST_PILOT_USERNAME") or os.getenv("PILOT_USERNAME") or os.getenv("CREWCENTER_USERNAME") or ""
    TEST_PILOT_PASSWORD: str = os.getenv("TEST_PILOT_PASSWORD") or os.getenv("PILOT_PASSWORD") or os.getenv("CREWCENTER_PASSWORD") or ""

    # Local Data Files
    LOCAL_ROUTES_FILE: Path = DATA_DIR / "local_fallback_routes.csv"
    SAMPLE_PASS_FILE: Path = DATA_DIR / "sample_flight_pass.csv"
    SAMPLE_FAIL_FILE: Path = DATA_DIR / "sample_flight_fail.csv"

    def refresh(self):
        """Reload attributes from environment variables."""
        self.LLM_PROVIDER = os.getenv("LLM_PROVIDER", "auto").lower()
        self.ROUTING_MODE = os.getenv("ROUTING_MODE", "hybrid").lower()
        self.OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        self.OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3")
        self.OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "60.0"))
        self.GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("LLM_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
        self.GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.BRVA_API_BASE_URL = clean_api_url(os.getenv("BRVA_API_BASE_URL") or os.getenv("API_SERVER") or "https://api.eva-virtual.com")
        self.BRVA_AGENT_API_KEY = os.getenv("BRVA_AGENT_API_KEY") or os.getenv("X_AGENT_KEY") or ""
        self.OFFICIAL_TEST_TOKEN = os.getenv("OFFICIAL_TEST_TOKEN") or os.getenv("CREWCENTER_TOKEN") or os.getenv("TEST_PILOT_TOKEN") or os.getenv("PILOT_TOKEN") or ""
        self.TEST_PILOT_USERNAME = os.getenv("TEST_PILOT_USERNAME") or os.getenv("PILOT_USERNAME") or os.getenv("CREWCENTER_USERNAME") or ""
        self.TEST_PILOT_PASSWORD = os.getenv("TEST_PILOT_PASSWORD") or os.getenv("PILOT_PASSWORD") or os.getenv("CREWCENTER_PASSWORD") or ""
        self.BACKEND_TIMEOUT_SECONDS = float(os.getenv("BACKEND_TIMEOUT_SECONDS", "5.0"))
        self.FALLBACK_TO_LOCAL = os.getenv("FALLBACK_TO_LOCAL", "true").lower() in ("true", "1", "yes")


config = Config()


def mask_secret(val: Optional[str], prefix_len: int = 4, suffix_len: int = 4) -> str:
    """Masks sensitive credentials for terminal/UI display."""
    if not val or not val.strip():
        return "(未設定 / Empty)"
    s = val.strip()
    if s in ("your_gemini_api_key_here", "brva_sk_live_your_agent_key_here"):
        return "(範例佔位符 / 未設定)"
    if len(s) <= prefix_len + suffix_len:
        return "****"
    return f"{s[:prefix_len]}...{s[-suffix_len:]}"


def update_runtime_config(updates: Dict[str, Any], persist_to_env: bool = False, persist_to_secret: bool = False) -> None:
    """
    Updates runtime environment variables and config object.
    Optionally persists updates to the .env file or sercet.txt.
    """
    filtered_updates: Dict[str, Any] = {}
    for k, v in updates.items():
        if k not in ALLOWED_ENV_KEYS:
            continue
        val_str = _sanitize_env_value(v)
        if k == "BRVA_API_BASE_URL":
            val_str = clean_api_url(val_str)
        os.environ[k] = val_str
        filtered_updates[k] = val_str
        if hasattr(config, k):
            if isinstance(getattr(config, k), float):
                setattr(config, k, float(val_str))
            elif isinstance(getattr(config, k), bool):
                setattr(config, k, val_str.lower() in ("true", "1", "yes"))
            else:
                setattr(config, k, val_str)

    if persist_to_env and filtered_updates:
        save_config_to_env(filtered_updates)

    if persist_to_secret and filtered_updates:
        save_config_to_secret_file(filtered_updates)

    # Synchronize backend client if initialized
    try:
        from src.client import backend_client
        backend_client.configure(
            base_url=config.BRVA_API_BASE_URL,
            api_key=config.BRVA_AGENT_API_KEY
        )
    except Exception:
        pass


def save_config_to_secret_file(updates: Dict[str, Any]) -> bool:
    """
    Persists configuration parameters into sercet.txt and secret.txt if they exist.
    """
    written_any = False
    for fname in ("sercet.txt", "secret.txt"):
        s_file = ROOT_DIR / fname
        if not s_file.exists():
            continue
        try:
            with open(s_file, "r", encoding="utf-8") as f:
                lines = f.readlines()
            new_lines = []
            updated_keys = set()
            for line in lines:
                trimmed = line.strip()
                if trimmed and not trimmed.startswith("#") and "=" in trimmed:
                    k, _ = trimmed.split("=", 1)
                    k = k.strip()
                    ku = k.upper()
                    matched_val = None
                    if ku in ("API_SERVER", "BRVA_API_BASE_URL") and "BRVA_API_BASE_URL" in updates:
                        matched_val = updates["BRVA_API_BASE_URL"]
                    elif ku in ("CREWCENTER_TOKEN", "OFFICIAL_TEST_TOKEN", "TEST_PILOT_TOKEN", "BACKEND_KEY") and "OFFICIAL_TEST_TOKEN" in updates:
                        matched_val = updates["OFFICIAL_TEST_TOKEN"]
                    elif ku in ("BRVA_AGENT_API_KEY", "X_AGENT_KEY") and "BRVA_AGENT_API_KEY" in updates:
                        matched_val = updates["BRVA_AGENT_API_KEY"]
                    elif ku in ("LLM_API_KEY", "GEMINI_API_KEY") and "GEMINI_API_KEY" in updates:
                        matched_val = updates["GEMINI_API_KEY"]
                    elif k in updates:
                        matched_val = updates[k]

                    if matched_val is not None:
                        new_lines.append(f"{k}={_sanitize_env_value(matched_val)}\n")
                        updated_keys.add(k)
                        continue
                new_lines.append(line)
            with open(s_file, "w", encoding="utf-8") as f:
                f.writelines(new_lines)
            written_any = True
        except Exception as e:
            print(f"[Config] Warning saving {fname}: {e}")
    return written_any


def save_config_to_env(updates: Dict[str, Any]) -> bool:
    """
    Persists configuration parameters into the project's .env file,
    updates os.environ, and refreshes the global `config` object.
    """
    env_file = ROOT_DIR / ".env"
    existing_lines = []
    if env_file.exists():
        with open(env_file, "r", encoding="utf-8") as f:
            existing_lines = f.readlines()
    elif (ROOT_DIR / ".env.example").exists():
        with open(ROOT_DIR / ".env.example", "r", encoding="utf-8") as f:
            existing_lines = f.readlines()

    updated_keys = set()
    new_lines = []
    for line in existing_lines:
        trimmed = line.strip()
        if trimmed and not trimmed.startswith("#") and "=" in trimmed:
            k, _ = trimmed.split("=", 1)
            k = k.strip()
            if k in updates and k in ALLOWED_ENV_KEYS:
                new_lines.append(f"{k}={_sanitize_env_value(updates[k])}\n")
                updated_keys.add(k)
                continue
        new_lines.append(line)

    for k, v in updates.items():
        if k not in updated_keys and k in ALLOWED_ENV_KEYS:
            new_lines.append(f"{k}={_sanitize_env_value(v)}\n")

    try:
        with open(env_file, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
    except Exception as e:
        print(f"[Config] Warning: failed to write .env file: {e}")
        return False

    update_runtime_config(updates, persist_to_env=False)
    return True
