"""Unit tests validating Vertex AI asia-south1 google-genai SDK config compatibility."""

from __future__ import annotations

from typing import Any

import pytest
from google.genai import models as genai_models
from google.genai import types as genai_types

from ist_api.domains.ai.provider import CopilotIntentPlan, VertexGeminiProvider
from ist_api.domains.ai.schemas import OcrExtractionPayload
from ist_workers.ai_ocr_radar import (
    WorkerOcrSchema,
    WorkerRadarBriefSchema,
    _build_vertex_client,
    _build_vertex_generate_config,
)


def _serialize_vertex_config(cfg: genai_types.GenerateContentConfig) -> dict[str, Any]:
    parent_obj: dict[str, Any] = {}
    root_obj: dict[str, Any] = {}
    return genai_models._GenerateContentConfig_to_vertex(  # noqa: SLF001
        None,
        cfg,
        parent_obj,
        root_obj,
    )


def test_vertex_provider_rejects_non_mumbai_location() -> None:
    with pytest.raises(ValueError, match="asia-south1"):
        VertexGeminiProvider(
            project_id="ist-pilot-demo",
            location="us-central1",
            flash_model="gemini-3.5-flash",
            ocr_model="gemini-3.1-pro",
            embedding_model="gemini-embedding-001",
        )


def test_vertex_api_generate_configs_serialize_without_store() -> None:
    provider = VertexGeminiProvider(
        project_id="ist-pilot-demo",
        location="asia-south1",
        flash_model="gemini-3.5-flash",
        ocr_model="gemini-3.1-pro",
        embedding_model="gemini-embedding-001",
    )

    configs = (
        provider._build_generate_config(response_schema=CopilotIntentPlan),  # noqa: SLF001
        provider._build_generate_config(),  # noqa: SLF001
        provider._build_generate_config(response_schema=OcrExtractionPayload),  # noqa: SLF001
    )

    for cfg in configs:
        assert cfg.store is None
        assert cfg.labels == {"residency": "asia-south1", "zero_retention": "true"}
        serialized = _serialize_vertex_config(cfg)
        assert serialized["temperature"] == 0.0

    embed_cfg = genai_types.EmbedContentConfig(output_dimensionality=1536)
    assert embed_cfg.output_dimensionality == 1536


def test_worker_vertex_configs_serialize_without_store() -> None:
    client = _build_vertex_client(
        project_id="ist-pilot-demo",
        location="asia-south1",
        timeout_sec=12.0,
    )
    assert client is not None

    for schema_cls in (WorkerOcrSchema, WorkerRadarBriefSchema):
        cfg = _build_vertex_generate_config(response_schema=schema_cls)
        assert cfg.store is None
        assert cfg.labels == {"residency": "asia-south1", "zero_retention": "true"}
        serialized = _serialize_vertex_config(cfg)
        assert serialized["responseMimeType"] == "application/json"
        assert "responseSchema" in serialized
