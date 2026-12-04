"""Automated unit and database integration tests for T-004 reference seeds.

Verifies:
  1. Exact 11-company CSE catalog (6 Batch 1 active, 5 Batch 2 inactive; 3 Banks + 8
     Corporates; Dec 31 vs. Mar 31 fiscal year-ends; ``PKME`` PickMe label matching
     ``product-scope.md``).
  2. Exact 19-slot product metric catalog (3 Valuation + 8 Bank + 8 Corporate across
     18 unique ``MetricDefinition`` PKs with canonical shared ``COMMON_DPS``, matching
     Architecture Proposal v1.1 Sections 8.6 & 10.2-10.4 and ``OQ-008``), plus 23
     supporting statement line-item definitions (``BASIC_EPS``, ``NAV_PER_SHARE``, etc.).
  3. 100% 1:1 ``GLOSSARY_TOOLTIP`` mapping for every ``metric_code`` (zero missing or
     empty beginner summaries or interpretation guides), plus general CSE glossary terms.
  4. Curated beginner starter prompts (``FR-019``) for Bank, Corporate, and Peer
     Comparison views with zero Buy/Sell/Hold or target-price advice language.
  5. Deterministic, idempotent database seeding (``seed_reference_data`` /
     ``seed_database_url`` / ``seed_cli``), safe default preservation of runtime
     ``Company.is_active`` promotions, explicit ``--reset-active-flags`` reset, drift
     healing, and compatibility with ``create_readonly_engine``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import func, select

from cse_fia.db import (
    ApplicableSchema,
    Company,
    FiscalYearEndMMDD,
    GlossaryTooltip,
    MetricDefinition,
    NormalizedUnit,
    SectorSchema,
    create_readonly_engine,
    create_readonly_session_factory,
    create_write_engine,
    create_write_session_factory,
    init_db,
)
from cse_fia.seeds import (
    ALL_METRIC_SEEDS,
    BANK_8_METRIC_CODES,
    COMPANY_SEEDS,
    CORE_19_CATALOG_SLOTS,
    CORE_19_METRIC_SEEDS,
    CORPORATE_8_METRIC_CODES,
    GENERAL_GLOSSARY_TERMS,
    STARTER_PROMPTS,
    SUPPORTING_INPUT_METRIC_SEEDS,
    VALUATION_3_METRIC_CODES,
    StarterPromptSurface,
    get_starter_prompts_for_company,
    get_starter_prompts_for_comparison,
    seed_database_url,
)
from cse_fia_ingestion.seed_cli import main as seed_cli_main

EXPECTED_BATCH_1 = {"COMB", "HNB", "SAMP", "DIAL", "JKH", "ACL"}
EXPECTED_BATCH_2 = {"HHL", "HAYL", "SINS", "LIOC", "PKME"}
EXPECTED_BANKS = {"COMB", "HNB", "SAMP"}
EXPECTED_DEC_31 = {"COMB", "HNB", "SAMP", "DIAL"}
EXPECTED_MAR_31 = {"JKH", "ACL", "HHL", "HAYL", "SINS", "LIOC", "PKME"}

EXPECTED_CORE_SPECS: dict[str, tuple[ApplicableSchema, NormalizedUnit, str | None]] = {
    # 3 Valuation metrics
    "VAL_PE_RATIO": (ApplicableSchema.BOTH, NormalizedUnit.RATIO, "val_pe_v1.0"),
    "VAL_PB_RATIO": (ApplicableSchema.BOTH, NormalizedUnit.RATIO, "val_pb_v1.0"),
    "VAL_DIVIDEND_YIELD": (ApplicableSchema.BOTH, NormalizedUnit.PERCENT, "val_dy_v1.0"),
    # 7 Bank-exclusive core metrics
    "BANK_NIM": (ApplicableSchema.BANK, NormalizedUnit.PERCENT, "bank_nim_v1.0"),
    "BANK_COST_TO_INCOME": (ApplicableSchema.BANK, NormalizedUnit.PERCENT, "bank_cti_v1.0"),
    "BANK_STAGE3_RATIO": (ApplicableSchema.BANK, NormalizedUnit.PERCENT, None),
    "BANK_TIER1_CAR": (ApplicableSchema.BANK, NormalizedUnit.PERCENT, None),
    "BANK_TOTAL_CAR": (ApplicableSchema.BANK, NormalizedUnit.PERCENT, None),
    "BANK_CASA_RATIO": (ApplicableSchema.BANK, NormalizedUnit.PERCENT, "bank_casa_v1.0"),
    "BANK_ROE": (ApplicableSchema.BANK, NormalizedUnit.PERCENT, "bank_roe_v1.0"),
    # Shared Bank #8 & Corporate #8 DPS metric (Architecture v1.1 §8.6, §10.2-10.4)
    "COMMON_DPS": (ApplicableSchema.BOTH, NormalizedUnit.LKR_PER_SHARE, None),
    # 7 Corporate-exclusive core metrics
    "CORP_REVENUE": (ApplicableSchema.CORPORATE, NormalizedUnit.LKR_MN, None),
    "CORP_OPERATING_MARGIN": (ApplicableSchema.CORPORATE, NormalizedUnit.PERCENT, "corp_opm_v1.0"),
    "CORP_NET_MARGIN": (ApplicableSchema.CORPORATE, NormalizedUnit.PERCENT, "corp_npm_v1.0"),
    "CORP_DEBT_TO_EQUITY": (ApplicableSchema.CORPORATE, NormalizedUnit.RATIO, "corp_dte_v1.0"),
    "CORP_INTEREST_COVERAGE": (ApplicableSchema.CORPORATE, NormalizedUnit.RATIO, "corp_ic_v1.0"),
    "CORP_OCF": (ApplicableSchema.CORPORATE, NormalizedUnit.LKR_MN, "corp_cf_v1.0"),
    "CORP_ROE": (ApplicableSchema.CORPORATE, NormalizedUnit.PERCENT, "corp_roe_v1.0"),
}


def test_company_catalog_spec_matches_approved_scope() -> None:
    assert len(COMPANY_SEEDS) == 11
    by_ticker = {c.ticker: c for c in COMPANY_SEEDS}
    assert set(by_ticker.keys()) == EXPECTED_BATCH_1 | EXPECTED_BATCH_2
    assert "PickMe" in by_ticker["PKME"].legal_name

    batch1 = {c.ticker for c in COMPANY_SEEDS if c.rollout_batch == 1}
    batch2 = {c.ticker for c in COMPANY_SEEDS if c.rollout_batch == 2}
    assert batch1 == EXPECTED_BATCH_1
    assert batch2 == EXPECTED_BATCH_2

    assert all(by_ticker[t].is_active is True for t in EXPECTED_BATCH_1)
    assert all(by_ticker[t].is_active is False for t in EXPECTED_BATCH_2)

    banks = {c.ticker for c in COMPANY_SEEDS if c.sector_schema == SectorSchema.BANK}
    corporates = {c.ticker for c in COMPANY_SEEDS if c.sector_schema == SectorSchema.CORPORATE}
    assert banks == EXPECTED_BANKS
    assert corporates == (EXPECTED_BATCH_1 | EXPECTED_BATCH_2) - EXPECTED_BANKS

    dec31 = {c.ticker for c in COMPANY_SEEDS if c.fiscal_year_end_mmdd == FiscalYearEndMMDD.DEC_31}
    mar31 = {c.ticker for c in COMPANY_SEEDS if c.fiscal_year_end_mmdd == FiscalYearEndMMDD.MAR_31}
    assert dec31 == EXPECTED_DEC_31
    assert mar31 == EXPECTED_MAR_31


def test_19_core_catalog_slots_and_supporting_inputs_spec() -> None:
    # 3 Valuation + 8 Bank + 8 Corporate = 19 catalog slots (18 unique codes; COMMON_DPS shared)
    assert len(VALUATION_3_METRIC_CODES) == 3
    assert len(BANK_8_METRIC_CODES) == 8
    assert len(CORPORATE_8_METRIC_CODES) == 8
    assert len(CORE_19_CATALOG_SLOTS) == 19
    assert set(BANK_8_METRIC_CODES) & set(CORPORATE_8_METRIC_CODES) == {"COMMON_DPS"}

    assert len(CORE_19_METRIC_SEEDS) == 18
    core_by_code = {m.metric_code: m for m in CORE_19_METRIC_SEEDS}
    assert set(core_by_code.keys()) == set(EXPECTED_CORE_SPECS.keys())

    for code, (exp_schema, exp_unit, exp_ver) in EXPECTED_CORE_SPECS.items():
        spec = core_by_code[code]
        assert spec.applicable_schema == exp_schema
        assert spec.canonical_unit == exp_unit
        assert spec.current_formula_version == exp_ver

    # Canonical valuation input codes match financial-metric-catalog.md verbatim
    supporting_by_code = {m.metric_code: m for m in SUPPORTING_INPUT_METRIC_SEEDS}
    for required_input in ("BASIC_EPS", "DILUTED_EPS", "NAV_PER_SHARE"):
        assert required_input in supporting_by_code

    all_codes = [m.metric_code for m in ALL_METRIC_SEEDS]
    assert len(all_codes) == len(set(all_codes))
    assert len(SUPPORTING_INPUT_METRIC_SEEDS) == 23
    assert len(ALL_METRIC_SEEDS) == 41

    # Every metric must have plain-English beginner tooltip copy
    for metric in ALL_METRIC_SEEDS:
        assert len(metric.beginner_summary.strip()) >= 30
        assert len(metric.interpretation_guide.strip()) >= 30


def test_general_glossary_and_starter_prompts_non_advisory() -> None:
    assert len(GENERAL_GLOSSARY_TERMS) >= 6
    term_codes = [t.term_code for t in GENERAL_GLOSSARY_TERMS]
    assert len(term_codes) == len(set(term_codes))

    surfaces = {p.surface for p in STARTER_PROMPTS}
    assert surfaces == {
        StarterPromptSurface.COMPANY_BANK,
        StarterPromptSurface.COMPANY_CORPORATE,
        StarterPromptSurface.PEER_COMPARISON,
    }

    bank_prompts = get_starter_prompts_for_company("comb", SectorSchema.BANK)
    corp_prompts = get_starter_prompts_for_company("jkh", SectorSchema.CORPORATE)
    cmp_prompts = get_starter_prompts_for_comparison("comb", "samp")
    assert len(bank_prompts) >= 3
    assert len(corp_prompts) >= 3
    assert len(cmp_prompts) >= 2
    assert all("COMB" in p["question"] for p in bank_prompts)
    assert all("JKH" in p["question"] for p in corp_prompts)
    assert all("COMB" in p["question"] and "SAMP" in p["question"] for p in cmp_prompts)

    forbidden_advice = re.compile(
        r"\b(should i buy|should i sell|buy or sell|target price|good investment|predict)\b",
        re.IGNORECASE,
    )
    for spec in STARTER_PROMPTS:
        assert not forbidden_advice.search(spec.question_template)


def test_idempotent_seeding_safe_active_preservation_and_readonly_access(tmp_path: Path) -> None:
    db_file = tmp_path / "seed_test.db"
    db_url = f"sqlite:///{db_file}"

    # 1. Initial seed inserts 11 companies (Batch 1 True, Batch 2 False) & 100% metrics + tooltips
    first = seed_database_url(db_url)
    assert first.companies_inserted == 11
    assert first.companies_updated == 0
    assert first.companies_unchanged == 0
    assert first.core_catalog_slot_count == 19
    assert first.core_unique_metric_count == 18
    assert first.metrics_inserted == len(ALL_METRIC_SEEDS)
    assert first.tooltips_inserted == len(ALL_METRIC_SEEDS)

    # 2. Immediate second seed is a deterministic no-op
    second = seed_database_url(db_url)
    assert second.companies_inserted == 0
    assert second.companies_updated == 0
    assert second.companies_unchanged == 11
    assert second.metrics_inserted == 0
    assert second.metrics_updated == 0
    assert second.metrics_unchanged == len(ALL_METRIC_SEEDS)
    assert second.tooltips_inserted == 0
    assert second.tooltips_updated == 0
    assert second.tooltips_unchanged == len(ALL_METRIC_SEEDS)

    # 3. Verify 100% 1:1 tooltip join & Batch 1/2 flags via read-only session factory
    ro_engine = create_readonly_engine(db_url)
    ro_factory = create_readonly_session_factory(ro_engine)
    try:
        with ro_factory() as ro_session:
            company_count = ro_session.scalar(select(func.count()).select_from(Company))
            active_tickers = set(
                ro_session.scalars(select(Company.ticker).where(Company.is_active.is_(True))).all()
            )
            inactive_tickers = set(
                ro_session.scalars(select(Company.ticker).where(Company.is_active.is_(False))).all()
            )
            assert company_count == 11
            assert active_tickers == EXPECTED_BATCH_1
            assert inactive_tickers == EXPECTED_BATCH_2

            metrics = ro_session.scalars(select(MetricDefinition)).all()
            tooltips = ro_session.scalars(select(GlossaryTooltip)).all()
            assert len(metrics) == len(ALL_METRIC_SEEDS)
            assert len(tooltips) == len(ALL_METRIC_SEEDS)
            tooltip_codes = {t.metric_code for t in tooltips}
            for _, slot_code in CORE_19_CATALOG_SLOTS:
                assert slot_code in tooltip_codes
    finally:
        ro_engine.dispose()

    # 4. Simulate Batch 2 promotion + metadata drift; default re-seed preserves is_active!
    w_engine = create_write_engine(db_url)
    init_db(w_engine)
    w_factory = create_write_session_factory(w_engine)
    try:
        with w_factory() as w_session:
            hhl = w_session.get(Company, "HHL")
            assert hhl is not None
            hhl.is_active = True  # simulate runtime Batch 2 activation
            hhl.legal_name = "Drifted Name"
            nim_tip = w_session.get(GlossaryTooltip, "BANK_NIM")
            assert nim_tip is not None
            nim_tip.beginner_summary = "Stale summary"
            w_session.commit()

        # Default call (preserve_active_flags=True) heals drift without deactivating HHL
        preserved = seed_database_url(db_url)
        assert preserved.companies_updated == 1
        assert preserved.tooltips_updated == 1
        with w_factory() as w_session:
            hhl_after = w_session.get(Company, "HHL")
            assert hhl_after is not None
            assert hhl_after.legal_name == "Hemas Holdings PLC"
            assert hhl_after.is_active is True

        # Explicit preserve_active_flags=False resets Batch 2 back to Stage 05 baseline (False)
        reset_summary = seed_database_url(db_url, preserve_active_flags=False)
        assert reset_summary.companies_updated == 1
        with w_factory() as w_session:
            hhl_reset = w_session.get(Company, "HHL")
            assert hhl_reset is not None
            assert hhl_reset.is_active is False
            # Re-enable to test CLI --reset-active-flags below
            hhl_reset.is_active = True
            w_session.commit()
    finally:
        w_engine.dispose()


def test_seed_cli_entrypoint_preserves_by_default_and_resets_explicitly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    cli_db = tmp_path / "nested" / "cli_seed.db"
    monkeypatch.setenv("DATABASE_URL", "")  # empty env var falls back cleanly to --database-url
    rc1 = seed_cli_main(["--database-url", f"sqlite:///{cli_db}"])
    assert rc1 == 0
    out1 = capsys.readouterr().out
    assert "companies(ins=11, upd=0, unchanged=0)" in out1
    assert "slots19=19, core_unique=18, total=41" in out1

    # Promote PKME in DB, run CLI without flags -> preserved; run with --reset-active-flags -> reset
    w_engine = create_write_engine(f"sqlite:///{cli_db}")
    w_factory = create_write_session_factory(w_engine)
    try:
        with w_factory() as s:
            pkme = s.get(Company, "PKME")
            assert pkme is not None
            pkme.is_active = True
            s.commit()

        rc2 = seed_cli_main(["--database-url", f"sqlite:///{cli_db}"])
        assert rc2 == 0
        out2 = capsys.readouterr().out
        assert "companies(ins=0, upd=0, unchanged=11)" in out2

        rc3 = seed_cli_main(["--database-url", f"sqlite:///{cli_db}", "--reset-active-flags"])
        assert rc3 == 0
        out3 = capsys.readouterr().out
        assert "companies(ins=0, upd=1, unchanged=10)" in out3
    finally:
        w_engine.dispose()
