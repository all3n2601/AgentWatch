"""The profile an administrator declares for an enterprise when onboarding it.

Everything here is declared, like a questionnaire or a contract, never measured: the worker
stores it, shows it labelled as declared and never mixes it with what it measures (runs, resource
samples, health). A field left out is "not provided", never zero. Sizes are bounded so a profile
cannot grow without limit: at most 20 clusters, 8 providers, 20 regions and so on.

Changing a field here is a change to the identity API's contract (api/openapi/identity.json) and
to the web app's matching schema (apps/web/lib/enterprise-profile.ts).
"""

from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from agentwatch_worker.request_text import RequestBody, clean_text

PROFILE_SCHEMA_VERSION = 1
MAX_CLUSTERS = 20


def text(max_length: int):
    """A trimmed, non-empty string without control characters."""
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length),
        AfterValidator(clean_text),
    ]


Website = Annotated[str, Field(pattern=r"^https?://[^\s]{1,190}$", max_length=200)]
Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
TimeZone = Annotated[str, Field(pattern=r"^[A-Za-z_]+(/[A-Za-z0-9_+-]+){0,2}$", max_length=64)]
PersonEmail = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=254),
    AfterValidator(clean_text),
    Field(pattern=r"^[^@\s]+@[^@\s]+$"),
]
SizeBand = Literal["1-10", "11-50", "51-200", "201-1000", "1001-5000", "5000+"]
Tier = Literal["pilot", "standard", "enterprise"]
DeploymentModel = Literal["cloud", "on_premises", "hybrid"]
Orchestrator = Literal["kubernetes", "slurm", "nomad", "ray", "bare_metal", "other"]
Interconnect = Literal["none", "pcie", "nvlink", "infiniband", "ethernet_rdma", "other"]
WorkloadKind = Literal["training", "fine_tuning", "inference", "batch"]
EscalationChannel = Literal["email", "slack", "pagerduty", "phone"]


class Company(RequestBody):
    legal_name: text(120) | None = None
    industry: text(60) | None = None
    size_band: SizeBand | None = None
    website: Website | None = None
    country: Country | None = Field(default=None, description="ISO 3166-1 alpha-2, upper case.")
    time_zone: TimeZone | None = Field(
        default=None, description="An IANA name such as Europe/Paris."
    )
    tier: Tier | None = None
    contract_start: date | None = None


class Person(RequestBody):
    name: text(120)
    email: PersonEmail


class Escalation(Person):
    channel: EscalationChannel | None = None


class People(RequestBody):
    primary_admin: Person | None = None
    technical_owner: Person | None = None
    billing_contact: Person | None = None
    escalation: Escalation | None = None


class Cluster(RequestBody):
    name: text(80)
    site: text(80) | None = None
    node_count: int = Field(ge=0, le=100_000)
    gpu_model: text(80) | None = None
    gpus_per_node: int = Field(ge=0, le=64, description="0 for a cluster without GPUs.")
    vram_gb_per_gpu: float | None = Field(default=None, gt=0, le=2048, allow_inf_nan=False)
    cpu_cores_per_node: int | None = Field(default=None, ge=1, le=4096)
    ram_gb_per_node: int | None = Field(default=None, ge=1, le=65_536)
    interconnect: Interconnect | None = None
    storage_tb: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)


class Infrastructure(RequestBody):
    deployment_model: DeploymentModel | None = None
    providers: list[text(40)] = Field(default_factory=list, max_length=8)
    regions: list[text(40)] = Field(default_factory=list, max_length=20)
    orchestrator: Orchestrator | None = None
    clusters: list[Cluster] = Field(default_factory=list, max_length=MAX_CLUSTERS)


class Workloads(RequestBody):
    frameworks: list[text(40)] = Field(default_factory=list, max_length=12)
    kinds: list[WorkloadKind] = Field(default_factory=list, max_length=4)
    expected_runs_per_day: int | None = Field(default=None, ge=0, le=10_000_000)
    peak_concurrent_runs: int | None = Field(default=None, ge=0, le=1_000_000)
    models_served: list[text(80)] = Field(default_factory=list, max_length=30)


class Limits(RequestBody):
    max_active_keys: int | None = Field(default=None, ge=1, le=1000)
    data_retention_days: int | None = Field(default=None, ge=1, le=3650)
    default_sampling_interval_seconds: float | None = Field(
        default=None, gt=0, le=3600, allow_inf_nan=False
    )
    run_quota_per_day: int | None = Field(default=None, ge=0, le=10_000_000)
    gpu_hour_budget_per_month: int | None = Field(default=None, ge=0, le=100_000_000)
    data_residency_region: text(40) | None = None
    sso_required: bool | None = None


class EnterpriseProfile(RequestBody):
    company: Company = Field(default_factory=Company)
    people: People = Field(default_factory=People)
    infrastructure: Infrastructure = Field(default_factory=Infrastructure)
    workloads: Workloads = Field(default_factory=Workloads)
    limits: Limits = Field(default_factory=Limits)


class ProfileTotals(BaseModel):
    """Sums of the declared clusters. A figure is null when a cluster leaves out what it needs."""

    clusters: int
    nodes: int
    gpus: int
    vram_gb: float | None = Field(
        description="Total GPU memory; null unless every cluster with GPUs declares its VRAM."
    )


def profile_totals(profile: EnterpriseProfile) -> ProfileTotals:
    clusters = profile.infrastructure.clusters
    gpus = sum(c.node_count * c.gpus_per_node for c in clusters)
    gpu_clusters = [c for c in clusters if c.node_count * c.gpus_per_node > 0]
    vram = (
        None
        if any(c.vram_gb_per_gpu is None for c in gpu_clusters)
        else sum(c.node_count * c.gpus_per_node * (c.vram_gb_per_gpu or 0) for c in gpu_clusters)
    )
    return ProfileTotals(
        clusters=len(clusters),
        nodes=sum(c.node_count for c in clusters),
        gpus=gpus,
        vram_gb=vram,
    )
