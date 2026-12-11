from fastapi import APIRouter

from backend.database import db_session
from backend.models import SettingsPayload, TestAiResponse
from backend.services.ai_verifier import test_ai_connection
from backend.services.grading_pipeline import get_settings_dict

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=SettingsPayload)
def read_settings() -> SettingsPayload:
    with db_session() as conn:
        s = get_settings_dict(conn)
    return SettingsPayload(
        ai_provider=s.get("ai_provider", "disabled"),  # type: ignore[arg-type]
        ai_mode=s.get("ai_mode", "smart"),  # type: ignore[arg-type]
        ai_api_key=s.get("ai_api_key", ""),
        ai_base_url=s.get("ai_base_url", ""),
        ai_model=s.get("ai_model", "gemini-3.5-flash-lite"),
        omr_fill_threshold=float(s.get("omr_fill_threshold", "0.22")),
        omr_low_threshold=float(s.get("omr_low_threshold", "0.11")),
        omr_margin_threshold=float(s.get("omr_margin_threshold", "0.09")),
        homework_refine_bbox=str(s.get("homework_refine_bbox", "true")).lower() == "true",
    )


@router.put("/settings", response_model=SettingsPayload)
def update_settings(payload: SettingsPayload) -> SettingsPayload:
    items = {
        "ai_provider": payload.ai_provider,
        "ai_mode": payload.ai_mode,
        "ai_api_key": payload.ai_api_key.strip(),
        "ai_base_url": payload.ai_base_url.strip(),
        "ai_model": payload.ai_model.strip(),
        "omr_fill_threshold": str(payload.omr_fill_threshold),
        "omr_low_threshold": str(payload.omr_low_threshold),
        "omr_margin_threshold": str(payload.omr_margin_threshold),
        "homework_refine_bbox": "true" if payload.homework_refine_bbox else "false",
    }
    with db_session() as conn:
        for k, v in items.items():
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, v),
            )
    return payload


@router.post("/settings/test-ai", response_model=TestAiResponse)
def test_ai(payload: SettingsPayload | None = None) -> dict:
    if payload is not None:
        settings = {
            "ai_provider": payload.ai_provider,
            "ai_mode": payload.ai_mode,
            "ai_api_key": payload.ai_api_key.strip(),
            "ai_base_url": payload.ai_base_url.strip(),
            "ai_model": payload.ai_model.strip(),
        }
    else:
        with db_session() as conn:
            settings = get_settings_dict(conn)
    return test_ai_connection(settings)
