from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.fixtures import crm_appmodel, saas_appmodel
from app.pipeline.orchestrator import CompileOutcome, PipelineOrchestrator
from app.runtime.app_factory import build_runtime_app
from app.runtime.manifest import RuntimeManifest
from eval.dataset import DATASET, Scenario
from eval.scripted_llm import ScriptedLLM


class CompileRequest(BaseModel):
    prompt: str = Field(..., min_length=1, description="Natural-language app prompt.")


class DemoAppResponse(BaseModel):
    app_id: str
    app_url: str
    app_name: str
    source: str
    manifest: dict
    spec: dict
    diagnostics: List[dict]
    demo_users: Dict[str, str]


@dataclass
class MountedApp:
    app_id: str
    slug: str
    source: str
    manifest: RuntimeManifest
    spec: dict
    diagnostics: List[dict]
    demo_users: Dict[str, str]


settings = get_settings()
orchestrator = PipelineOrchestrator(settings)
app = FastAPI(
    title="AppCompiler Live API",
    version="0.1.0",
    description=(
        "Compile natural-language app ideas into validated specs and runnable "
        "FastAPI CRUD demo apps."
    ),
)
mounted_apps: Dict[str, MountedApp] = {}


def _dataset_index() -> Dict[str, Scenario]:
    return {scenario.id: scenario for scenario in DATASET}


DATASET_BY_ID = _dataset_index()


def _outcome_payload(outcome: CompileOutcome) -> dict:
    return {
        "success": outcome.success,
        "spec": outcome.spec.model_dump(mode="json") if outcome.spec else None,
        "manifest": outcome.manifest.model_dump(mode="json") if outcome.manifest else None,
        "verdict": outcome.verdict.model_dump(mode="json") if outcome.verdict else None,
        "diagnostics": [d.model_dump(mode="json") for d in outcome.diagnostics],
        "repaired": outcome.repaired,
        "pre_repair_errors": outcome.pre_repair_errors,
        "repair_iterations": outcome.repair_iterations,
        "trace": {
            "request_id": outcome.trace.request_id,
            "total_latency_ms": outcome.trace.total_latency_ms,
            "total_retries": outcome.trace.total_retries,
            "success": outcome.trace.success,
            "spec_hash": outcome.trace.spec_hash,
        },
    }


def _scripted_for(scenario: Scenario) -> ScriptedLLM:
    return ScriptedLLM(
        intent=scenario.intent.model_dump(mode="json"),
        appmodel=scenario.appmodel.model_dump(mode="json"),
    )


def _existing_by_slug(slug: str) -> Optional[MountedApp]:
    for record in mounted_apps.values():
        if record.slug == slug:
            return record
    return None


def _mount_compiled_app(
    *,
    outcome: CompileOutcome,
    source: str,
    slug_hint: Optional[str] = None,
) -> MountedApp:
    if not outcome.success or outcome.spec is None or outcome.manifest is None:
        raise HTTPException(status_code=400, detail="Compilation did not produce a runnable app.")

    slug = slug_hint or uuid4().hex[:8]
    existing = _existing_by_slug(slug)
    if existing is not None:
        return existing

    app_id = uuid4().hex[:8]
    db_path = outcome.manifest.db_path.replace("\\", "/")
    runtime_app = build_runtime_app(outcome.spec, db_url=f"sqlite:///{db_path}")
    app.mount(f"/apps/{slug}", runtime_app)

    record = MountedApp(
        app_id=app_id,
        slug=slug,
        source=source,
        manifest=outcome.manifest,
        spec=outcome.spec.model_dump(mode="json"),
        diagnostics=[d.model_dump(mode="json") for d in outcome.diagnostics],
        demo_users=dict(getattr(runtime_app.state, "demo_users", {})),
    )
    mounted_apps[app_id] = record
    return record


@app.get("/")
def root() -> dict:
    return {
        "name": "AppCompiler Live API",
        "docs": "/docs",
        "health": "/health",
        "examples": "/examples",
        "demo_apps": "/demo-apps",
        "notes": [
            "POST /compile compiles a natural-language prompt using Gemini.",
            "POST /demo/scenario/{scenario_id} creates a runnable demo app from the offline dataset.",
            "POST /demo/fixture/{fixture_name} creates a runnable demo app from built-in fixtures.",
        ],
    }


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "gemini_configured": bool(settings.gemini_api_key),
        "mounted_apps": len(mounted_apps),
    }


@app.get("/examples")
def examples() -> dict:
    return {
        "fixtures": ["crm", "saas"],
        "scenarios": [
            {
                "id": scenario.id,
                "prompt": scenario.prompt,
                "expected": scenario.expected,
                "category": scenario.category,
            }
            for scenario in DATASET
        ],
    }


@app.get("/demo-apps")
def list_demo_apps() -> List[dict]:
    return [
        {
            "app_id": record.app_id,
            "source": record.source,
            "app_name": record.manifest.app_name,
            "app_url": f"/apps/{record.slug}",
            "routes": len(record.manifest.routes),
        }
        for record in mounted_apps.values()
    ]


@app.post("/compile")
def compile_prompt(payload: CompileRequest) -> dict:
    try:
        outcome = orchestrator.compile(payload.prompt)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return _outcome_payload(outcome)


@app.post("/demo/scenario/{scenario_id}", response_model=DemoAppResponse)
def launch_scenario_demo(scenario_id: str) -> DemoAppResponse:
    scenario = DATASET_BY_ID.get(scenario_id)
    if scenario is None:
        raise HTTPException(status_code=404, detail=f"Unknown scenario '{scenario_id}'.")

    outcome = orchestrator.compile(
        scenario.prompt,
        request_id=scenario.id,
        llm=_scripted_for(scenario),
    )
    record = _mount_compiled_app(outcome=outcome, source=f"scenario:{scenario_id}", slug_hint=scenario_id)
    return DemoAppResponse(
        app_id=record.app_id,
        app_url=f"/apps/{record.slug}",
        app_name=record.manifest.app_name,
        source=record.source,
        manifest=record.manifest.model_dump(mode="json"),
        spec=record.spec,
        diagnostics=record.diagnostics,
        demo_users=record.demo_users,
    )


@app.post("/demo/fixture/{fixture_name}", response_model=DemoAppResponse)
def launch_fixture_demo(fixture_name: str) -> DemoAppResponse:
    fixtures = {
        "crm": crm_appmodel,
        "saas": saas_appmodel,
    }
    builder = fixtures.get(fixture_name)
    if builder is None:
        raise HTTPException(status_code=404, detail=f"Unknown fixture '{fixture_name}'.")

    outcome = orchestrator.compile_from_appmodel(builder(), request_id=f"fixture_{fixture_name}")
    record = _mount_compiled_app(outcome=outcome, source=f"fixture:{fixture_name}", slug_hint=fixture_name)
    return DemoAppResponse(
        app_id=record.app_id,
        app_url=f"/apps/{record.slug}",
        app_name=record.manifest.app_name,
        source=record.source,
        manifest=record.manifest.model_dump(mode="json"),
        spec=record.spec,
        diagnostics=record.diagnostics,
        demo_users=record.demo_users,
    )
