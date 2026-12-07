"""Export the live, policy, attribution, analysis and identity router OpenAPI and TypeScript contracts."""

import json
import re
from pathlib import Path

from fastapi.openapi.utils import get_openapi

from agentwatch_worker.admin_analysis_api import router as admin_analysis_router
from agentwatch_worker.attribution_api import router as attribution_router
from agentwatch_worker.identity_api import admin_router, auth_router, enterprise_router
from agentwatch_worker.live_api import router, whoami_router
from agentwatch_worker.policy_api import router as policy_router
from agentwatch_worker.run_analysis_api import router as analysis_router

# Credentials are plain bearer headers and the documents carry no securitySchemes, so each says so.
BEARER_NOTE = (
    "In the default `required` mode every route needs `Authorization: Bearer <token>`: an SDK key "
    "(`aw_live_...`), a session token from `POST /v1/auth/login` or `POST /v1/auth/accept-invite`, "
    "or the platform service token. See docs/ingestion-api.md for principals and route access."
)
PLATFORM_BEARER_NOTE = (
    "In the default `required` mode every route needs `Authorization: Bearer <token>` of a "
    "platform principal: a platform-admin session token from `POST /v1/auth/login` or the "
    "platform service token. SDK keys and enterprise member sessions are refused with 403. See "
    "docs/ingestion-api.md for principals and route access."
)


def openapi_document() -> dict:
    return get_openapi(
        title="AgentWatch live ingestion API",
        version="live-contracts-v1",
        routes=[*router.routes, *whoami_router.routes],
        description="Bounded incremental ingestion and UUID-specific polling. "
        "See docs/live-ingestion.md for lifecycle, retry, gap and cleanup semantics. "
        + BEARER_NOTE,
    )


def policy_openapi_document() -> dict:
    return get_openapi(
        title="AgentWatch concurrency policy API",
        version="live-contracts-v1",
        routes=policy_router.routes,
        description="Versioned manual concurrency policy with append-only audit history. "
        + PLATFORM_BEARER_NOTE,
    )


def attribution_openapi_document() -> dict:
    return get_openapi(
        title="AgentWatch live attribution API",
        version="live-contracts-v1",
        routes=attribution_router.routes,
        description="UUID-specific polling of stored step attributions and the serving model's "
        "status. See docs/live-ingestion.md (Attribution) for cursor, state and wording rules. "
        + BEARER_NOTE
        + " `GET /v1/live/attribution/model` and `POST /v1/live/drift` are platform-only: SDK keys "
        "and enterprise member sessions get 403 there.",
    )


def analysis_openapi_document() -> dict:
    return get_openapi(
        title="AgentWatch live run analysis API",
        version="live-contracts-v1",
        routes=analysis_router.routes,
        description="Read-only analyses of the caller's live runs: unusually slow runs and where "
        "their extra seconds went, and the step paths of passed and failed runs. See "
        "docs/live-ingestion.md (Run analyses) for the rules and their limits. " + BEARER_NOTE,
    )


def identity_openapi_document() -> dict:
    return get_openapi(
        title="AgentWatch identity API",
        version="live-contracts-v1",
        routes=[
            *auth_router.routes,
            *admin_router.routes,
            *admin_analysis_router.routes,
            *enterprise_router.routes,
        ],
        description="Sign-in, invites, password resets, platform administration and enterprise SDK "
        "keys. `POST /v1/auth/login`, `POST /v1/auth/accept-invite` and "
        "`POST /v1/auth/reset-password` need no credential and return a session token; "
        "every other route needs `Authorization: Bearer <token>` of a session: "
        "`/v1/admin/*` (including the read-only `/v1/admin/analysis/*`) a platform-admin session, "
        "`/v1/enterprise/keys*` an enterprise member "
        "session, `/v1/auth/logout` and `/v1/auth/me` either. SDK keys are refused. See "
        "docs/ingestion-api.md for principals, modes and route access.",
    )


def typescript_type(schema: dict) -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(value) for value in schema["enum"])
    if "anyOf" in schema:
        return " | ".join(typescript_type(item) for item in schema["anyOf"])
    if "oneOf" in schema:
        return " | ".join(typescript_type(item) for item in schema["oneOf"])
    kind = schema.get("type")
    if kind is None:
        return "unknown"
    if kind in {"integer", "number"}:
        return "number"
    if kind == "string":
        return "string"
    if kind == "boolean":
        return "boolean"
    if kind == "null":
        return "null"
    if kind == "array":
        return f"Array<{typescript_type(schema['items'])}>"
    if kind == "object" and "properties" not in schema:
        value = schema.get("additionalProperties", {})
        return f"Record<string, {typescript_type(value) if isinstance(value, dict) else 'unknown'}>"
    raise ValueError(f"Unsupported TypeScript schema: {schema}")


def typescript_document(document: dict, doc_path: str = "docs/live-ingestion.md") -> str:
    lines = [
        "// Generated by uv run python -m agentwatch_worker.export_live_contracts.",
        f"// Wire types only: the service validates semantic invariants. See {doc_path}.",
        "",
    ]
    for name, schema in sorted(document["components"]["schemas"].items()):
        lines.append(f"export interface {name} {{")
        required = set(schema.get("required", []))
        for key, field in schema["properties"].items():
            optional = "" if key in required else "?"
            lines.append(f"  {key}{optional}: {typescript_type(field)};")
        lines.extend(["}", ""])
    return "\n".join(lines)


def dependent_typescript_document(document: dict, live_document: dict, doc_path: str) -> str:
    """Declare only schemas absent from live.ts; `export type *` re-exports would collide.

    Shared schemas the declared ones reference are imported from ./live.
    """
    shared = set(live_document["components"]["schemas"])
    schemas = document["components"]["schemas"]
    own = {name: schema for name, schema in schemas.items() if name not in shared}
    referenced = sorted(set(re.findall(r"#/components/schemas/(\w+)", json.dumps(own))) & shared)
    text = typescript_document({"components": {"schemas": own}}, doc_path)
    if not referenced:
        return text
    lines = text.split("\n", 3)
    imports = f'import type {{ {", ".join(referenced)} }} from "./live";'
    return "\n".join([*lines[:3], imports, "", lines[3]])


def policy_typescript_document(policy_document: dict, live_document: dict) -> str:
    return dependent_typescript_document(
        policy_document, live_document, "docs/concurrency-policy.md"
    )


def attribution_typescript_document(attribution_document: dict, live_document: dict) -> str:
    return dependent_typescript_document(
        attribution_document, live_document, "docs/live-ingestion.md"
    )


def analysis_typescript_document(analysis_document: dict, live_document: dict) -> str:
    return dependent_typescript_document(analysis_document, live_document, "docs/live-ingestion.md")


def main() -> None:
    root = Path(__file__).resolve().parents[4]
    document = openapi_document()
    (root / "api/openapi/live.json").write_text(json.dumps(document, indent=2) + "\n")
    (root / "packages/sdk-typescript/src/live.ts").write_text(typescript_document(document))
    policy_document = policy_openapi_document()
    (root / "api/openapi/policy.json").write_text(json.dumps(policy_document, indent=2) + "\n")
    (root / "packages/sdk-typescript/src/policy.ts").write_text(
        policy_typescript_document(policy_document, document)
    )
    attribution_document = attribution_openapi_document()
    (root / "api/openapi/attribution.json").write_text(
        json.dumps(attribution_document, indent=2) + "\n"
    )
    (root / "packages/sdk-typescript/src/attribution.ts").write_text(
        attribution_typescript_document(attribution_document, document)
    )
    analysis_document = analysis_openapi_document()
    (root / "api/openapi/analysis.json").write_text(json.dumps(analysis_document, indent=2) + "\n")
    (root / "packages/sdk-typescript/src/analysis.ts").write_text(
        analysis_typescript_document(analysis_document, document)
    )
    (root / "api/openapi/identity.json").write_text(
        json.dumps(identity_openapi_document(), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
