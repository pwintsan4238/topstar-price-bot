"""Late-bound hooks into bot.py (avoids circular imports). bot.py calls ai.configure(...) once."""
import os
from types import SimpleNamespace

B = SimpleNamespace()


def configure(**funcs):
    for k, v in funcs.items():
        setattr(B, k, v)


def cfg():
    """Read settings from the environment at call time (so tests/ops can change them)."""
    e = os.environ.get
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ids = {int(x) for x in (e("AI_TEST_CHAT_IDS") or "").replace(" ", "").split(",") if x.lstrip("-").isdigit()}
    return SimpleNamespace(
        enabled=(e("AI_ENABLED", "false").lower() == "true"),
        mock=(e("AI_MOCK", "false").lower() == "true"),
        api_key=e("ANTHROPIC_API_KEY", ""),
        model=e("CLAUDE_MODEL", "claude-sonnet-5-5"),
        db_path=e("AI_DB_PATH") or os.path.join(root, "data", "ai.db"),
        services_path=e("SERVICES_PATH") or os.path.join(root, "phone_shop_services.json"),
        catalog_dir=e("CATALOG_DIR") or os.path.join(root, "catalog"),
        photos_json=e("PHOTOS_JSON") or os.path.join(root, "product_photos.json"),
        test_ids=ids,
        max_rounds=int(e("MAX_AI_ROUNDS", "6")),
        history_turns=int(e("HISTORY_TURNS", "16")),
        rate_per_min=int(e("AI_RATE_PER_MIN", "8")),
        admin_id=int(e("ADMIN_CHAT_ID", "0") or 0),
        max_upload_mb=int(e("MAX_UPLOAD_MB", "15")),
    )
