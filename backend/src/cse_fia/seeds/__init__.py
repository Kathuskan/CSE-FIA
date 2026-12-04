"""CSE-FIA reference-data seeds package (T-004: Catalog, Metrics, Glossary & Starter Prompts)."""

from cse_fia.seeds.catalog_data import (
    ALL_METRIC_SEEDS,
    COMPANY_SEEDS,
    CORE_19_METRIC_SEEDS,
    GENERAL_GLOSSARY_TERMS,
    STARTER_PROMPTS,
    SUPPORTING_INPUT_METRIC_SEEDS,
    CompanySeedSpec,
    GlossaryTermSpec,
    MetricCategory,
    MetricSeedSpec,
    StarterPromptSpec,
    StarterPromptSurface,
    get_starter_prompts_for_company,
    get_starter_prompts_for_comparison,
)
from cse_fia.seeds.seeder import SeedSummary, seed_database_url, seed_reference_data

__all__ = [
    "ALL_METRIC_SEEDS",
    "COMPANY_SEEDS",
    "CORE_19_METRIC_SEEDS",
    "GENERAL_GLOSSARY_TERMS",
    "STARTER_PROMPTS",
    "SUPPORTING_INPUT_METRIC_SEEDS",
    "CompanySeedSpec",
    "GlossaryTermSpec",
    "MetricCategory",
    "MetricSeedSpec",
    "SeedSummary",
    "StarterPromptSpec",
    "StarterPromptSurface",
    "get_starter_prompts_for_company",
    "get_starter_prompts_for_comparison",
    "seed_database_url",
    "seed_reference_data",
]
