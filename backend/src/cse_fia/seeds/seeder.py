"""Deterministic, idempotent database seeder for CSE-FIA reference data (T-004).

Upserts the curated 11-company catalog (``COMPANY``), canonical metric definitions
(``METRIC_DEFINITION`` — all 19 core metrics plus supporting calculation-lineage
line items), and 1:1 beginner tooltips (``GLOSSARY_TOOLTIP``) inside a single
atomic transaction.

Safe to invoke repeatedly:
  * Inserts missing reference rows deterministically.
  * Synchronizes canonical metadata fields on existing rows if seed specs evolve.
  * Preserves runtime ``Company.is_active`` promotions if ``preserve_active_flags=True``
    (e.g., after Batch 2 is promoted in ``T-029``), while defaulting to exact
    Stage 05 Batch 1 active / Batch 2 inactive flags on initial seed.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from cse_fia.db.models import Company, GlossaryTooltip, MetricDefinition
from cse_fia.db.session import create_write_engine, create_write_session_factory, init_db
from cse_fia.seeds.catalog_data import (
    ALL_METRIC_SEEDS,
    COMPANY_SEEDS,
    CORE_19_CATALOG_SLOTS,
    CORE_19_METRIC_SEEDS,
    CompanySeedSpec,
    MetricSeedSpec,
)


@dataclass(frozen=True, slots=True)
class SeedSummary:
    """Counts of reference records inserted vs. updated/unchanged during seeding."""

    companies_inserted: int
    companies_updated: int
    companies_unchanged: int
    metrics_inserted: int
    metrics_updated: int
    metrics_unchanged: int
    tooltips_inserted: int
    tooltips_updated: int
    tooltips_unchanged: int
    core_catalog_slot_count: int
    core_unique_metric_count: int
    total_metric_count: int


def _upsert_company(session: Session, spec: CompanySeedSpec, *, preserve_active_flags: bool) -> str:
    existing = session.get(Company, spec.ticker)
    if existing is None:
        session.add(
            Company(
                ticker=spec.ticker,
                legal_name=spec.legal_name,
                sector_schema=spec.sector_schema.value,
                gics_sector=spec.gics_sector,
                fiscal_year_end_mmdd=spec.fiscal_year_end_mmdd.value,
                rollout_batch=spec.rollout_batch,
                is_active=spec.is_active,
            )
        )
        return "inserted"

    changed = False
    target_active = existing.is_active if preserve_active_flags else spec.is_active
    updates = (
        ("legal_name", spec.legal_name),
        ("sector_schema", spec.sector_schema.value),
        ("gics_sector", spec.gics_sector),
        ("fiscal_year_end_mmdd", spec.fiscal_year_end_mmdd.value),
        ("rollout_batch", spec.rollout_batch),
        ("is_active", target_active),
    )
    for attr, new_val in updates:
        if getattr(existing, attr) != new_val:
            setattr(existing, attr, new_val)
            changed = True
    return "updated" if changed else "unchanged"


def _upsert_metric_and_tooltip(session: Session, spec: MetricSeedSpec) -> tuple[str, str]:
    existing_metric = session.get(MetricDefinition, spec.metric_code)
    if existing_metric is None:
        session.add(
            MetricDefinition(
                metric_code=spec.metric_code,
                display_name=spec.display_name,
                applicable_schema=spec.applicable_schema.value,
                canonical_unit=spec.canonical_unit.value,
                default_value_origin=spec.default_value_origin.value,
                current_formula_version=spec.current_formula_version,
                formula_expression=spec.formula_expression,
            )
        )
        metric_state = "inserted"
    else:
        changed = False
        metric_updates = (
            ("display_name", spec.display_name),
            ("applicable_schema", spec.applicable_schema.value),
            ("canonical_unit", spec.canonical_unit.value),
            ("default_value_origin", spec.default_value_origin.value),
            ("current_formula_version", spec.current_formula_version),
            ("formula_expression", spec.formula_expression),
        )
        for attr, new_val in metric_updates:
            if getattr(existing_metric, attr) != new_val:
                setattr(existing_metric, attr, new_val)
                changed = True
        metric_state = "updated" if changed else "unchanged"

    # Flush metric parent before inserting/updating 1:1 GlossaryTooltip child FK
    session.flush()

    existing_tooltip = session.get(GlossaryTooltip, spec.metric_code)
    if existing_tooltip is None:
        session.add(
            GlossaryTooltip(
                metric_code=spec.metric_code,
                beginner_summary=spec.beginner_summary,
                interpretation_guide=spec.interpretation_guide,
            )
        )
        tooltip_state = "inserted"
    else:
        t_changed = False
        if existing_tooltip.beginner_summary != spec.beginner_summary:
            existing_tooltip.beginner_summary = spec.beginner_summary
            t_changed = True
        if existing_tooltip.interpretation_guide != spec.interpretation_guide:
            existing_tooltip.interpretation_guide = spec.interpretation_guide
            t_changed = True
        tooltip_state = "updated" if t_changed else "unchanged"

    return metric_state, tooltip_state


def seed_reference_data(session: Session, *, preserve_active_flags: bool = True) -> SeedSummary:
    """Idempotently seed ``COMPANY``, ``METRIC_DEFINITION``, and ``GLOSSARY_TOOLTIP``.

    Defaults ``preserve_active_flags=True`` so routine re-seeding heals metadata
    and tooltips without accidentally deactivating promoted Batch 2 companies;
    initial inserts always apply Stage 05 flags (Batch 1 ``True``, Batch 2 ``False``).
    Pass ``preserve_active_flags=False`` to force-reset ``is_active`` to Stage 05 defaults.
    """
    comp_counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    metric_counts = {"inserted": 0, "updated": 0, "unchanged": 0}
    tooltip_counts = {"inserted": 0, "updated": 0, "unchanged": 0}

    for company_spec in COMPANY_SEEDS:
        state = _upsert_company(session, company_spec, preserve_active_flags=preserve_active_flags)
        comp_counts[state] += 1

    for metric_spec in ALL_METRIC_SEEDS:
        m_state, t_state = _upsert_metric_and_tooltip(session, metric_spec)
        metric_counts[m_state] += 1
        tooltip_counts[t_state] += 1

    session.commit()

    return SeedSummary(
        companies_inserted=comp_counts["inserted"],
        companies_updated=comp_counts["updated"],
        companies_unchanged=comp_counts["unchanged"],
        metrics_inserted=metric_counts["inserted"],
        metrics_updated=metric_counts["updated"],
        metrics_unchanged=metric_counts["unchanged"],
        tooltips_inserted=tooltip_counts["inserted"],
        tooltips_updated=tooltip_counts["updated"],
        tooltips_unchanged=tooltip_counts["unchanged"],
        core_catalog_slot_count=len(CORE_19_CATALOG_SLOTS),
        core_unique_metric_count=len(CORE_19_METRIC_SEEDS),
        total_metric_count=len(ALL_METRIC_SEEDS),
    )


def seed_database_url(database_url: str, *, preserve_active_flags: bool = True) -> SeedSummary:
    """Initialize schema (if needed) and idempotently seed a target ``DATABASE_URL``."""
    engine: Engine = create_write_engine(database_url)
    try:
        init_db(engine)
        factory = create_write_session_factory(engine)
        with factory() as session:
            return seed_reference_data(session, preserve_active_flags=preserve_active_flags)
    finally:
        engine.dispose()
