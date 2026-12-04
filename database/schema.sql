-- PostgreSQL schema for Building Value Discovery (Alembic head 0005), generated with:
--   DATABASE_URL=postgresql+psycopg://... alembic upgrade 0001 --sql
--   DATABASE_URL=postgresql+psycopg://... alembic upgrade 0002:head --sql
-- Reference only. Revision 0002 (the methodology catalogue seed rows) is omitted. Deploy with lembic upgrade head.
-- Needs the pgvector extension (CREATE EXTENSION vector, revision 0004).

BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001

CREATE TABLE airah_requirements (
    catalogue_version VARCHAR(64) NOT NULL, 
    tag VARCHAR(80) NOT NULL, 
    point_id VARCHAR(40), 
    description TEXT, 
    equipment VARCHAR(120), 
    object_type VARCHAR(40), 
    direction VARCHAR(8), 
    strategies JSONB NOT NULL, 
    data JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_airah_requirements PRIMARY KEY (id), 
    CONSTRAINT uq_airah_requirements_catalogue_version_tag UNIQUE (catalogue_version, tag)
);

CREATE INDEX ix_airah_requirements_catalogue_version ON airah_requirements (catalogue_version);

CREATE TABLE ashrae_g36_requirements (
    catalogue_version VARCHAR(64) NOT NULL, 
    kind VARCHAR(8) NOT NULL, 
    code VARCHAR(80) NOT NULL, 
    section VARCHAR(20), 
    description TEXT, 
    equipment VARCHAR(120), 
    data JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_ashrae_g36_requirements PRIMARY KEY (id), 
    CONSTRAINT ck_ashrae_g36_requirements_kind CHECK (kind IN ('point', 'clause')), 
    CONSTRAINT uq_ashrae_g36_requirements_catalogue_version_kind_code UNIQUE (catalogue_version, kind, code)
);

CREATE INDEX ix_ashrae_g36_requirements_catalogue_version ON ashrae_g36_requirements (catalogue_version);

CREATE TABLE audit_logs (
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    actor VARCHAR(120) NOT NULL, 
    action VARCHAR(40) NOT NULL, 
    entity_type VARCHAR(40) NOT NULL, 
    entity_id VARCHAR(64), 
    building_id UUID, 
    request_id VARCHAR(64), 
    changes JSONB NOT NULL, 
    id UUID NOT NULL, 
    CONSTRAINT pk_audit_logs PRIMARY KEY (id)
);

CREATE INDEX ix_audit_logs_building_created ON audit_logs (building_id, created_at);

CREATE INDEX ix_audit_logs_entity ON audit_logs (entity_type, entity_id);

CREATE TABLE buildings (
    name VARCHAR(200) NOT NULL, 
    is_demo BOOLEAN NOT NULL, 
    basis VARCHAR(8) NOT NULL, 
    banner TEXT, 
    notes TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_buildings PRIMARY KEY (id), 
    CONSTRAINT ck_buildings_basis CHECK (basis IN ('AIRAH', 'G36'))
);

CREATE TABLE optimisation_strategies (
    catalogue_version VARCHAR(64) NOT NULL, 
    n INTEGER NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    domain VARCHAR(120), 
    phase VARCHAR(120), 
    saving VARCHAR(120), 
    logic TEXT, 
    guard TEXT, 
    fallback TEXT, 
    kpi TEXT, 
    commissioning TEXT, 
    data JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_optimisation_strategies PRIMARY KEY (id), 
    CONSTRAINT uq_optimisation_strategies_catalogue_version_n UNIQUE (catalogue_version, n)
);

CREATE INDEX ix_optimisation_strategies_catalogue_version ON optimisation_strategies (catalogue_version);

CREATE TABLE building_documents (
    building_id UUID NOT NULL, 
    kind VARCHAR(20) NOT NULL, 
    original_filename VARCHAR(300) NOT NULL, 
    safe_filename VARCHAR(160) NOT NULL, 
    storage_key VARCHAR(200) NOT NULL, 
    content_type VARCHAR(120) NOT NULL, 
    size_bytes INTEGER NOT NULL, 
    sha256 VARCHAR(64) NOT NULL, 
    status VARCHAR(12) NOT NULL, 
    error TEXT, 
    page_count INTEGER, 
    pages JSONB NOT NULL, 
    summary JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_building_documents PRIMARY KEY (id), 
    CONSTRAINT ck_building_documents_kind CHECK (kind IN ('electricity_bill', 'gas_bill', 'water_bill', 'manual', 'matrix_airah', 'matrix_g36', 'pointlist')), 
    CONSTRAINT ck_building_documents_status CHECK (status IN ('processing', 'processed', 'failed')), 
    CONSTRAINT ck_building_documents_size CHECK (size_bytes >= 0), 
    CONSTRAINT fk_building_documents_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT uq_building_documents_building_id_sha256 UNIQUE (building_id, sha256)
);

CREATE INDEX ix_building_documents_building_id ON building_documents (building_id);

CREATE TABLE projects (
    building_id UUID NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    description TEXT, 
    status VARCHAR(16) NOT NULL, 
    is_default BOOLEAN NOT NULL, 
    start_date DATE, 
    end_date DATE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_projects PRIMARY KEY (id), 
    CONSTRAINT ck_projects_status CHECK (status IN ('active', 'completed', 'archived')), 
    CONSTRAINT fk_projects_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT uq_projects_building_id_name UNIQUE (building_id, name)
);

CREATE INDEX ix_projects_building_id ON projects (building_id);

CREATE TABLE analysis_runs (
    building_id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    framework VARCHAR(8) NOT NULL, 
    status VARCHAR(10) NOT NULL, 
    input_fingerprint VARCHAR(64) NOT NULL, 
    inputs JSONB NOT NULL, 
    error TEXT, 
    actor VARCHAR(120) NOT NULL, 
    started_at TIMESTAMP WITH TIME ZONE, 
    finished_at TIMESTAMP WITH TIME ZONE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_analysis_runs PRIMARY KEY (id), 
    CONSTRAINT ck_analysis_runs_framework CHECK (framework IN ('AIRAH', 'G36')), 
    CONSTRAINT ck_analysis_runs_status CHECK (status IN ('queued', 'running', 'succeeded', 'failed')), 
    CONSTRAINT fk_analysis_runs_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_analysis_runs_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE
);

CREATE INDEX ix_analysis_runs_building_id ON analysis_runs (building_id);

CREATE INDEX ix_analysis_runs_project_framework ON analysis_runs (project_id, framework, created_at);

CREATE TABLE bms_points (
    building_id UUID NOT NULL, 
    name VARCHAR(300) NOT NULL, 
    normalised_name VARCHAR(300) NOT NULL, 
    description TEXT, 
    device VARCHAR(120) NOT NULL, 
    object_type VARCHAR(40), 
    object_instance VARCHAR(40), 
    object_ref VARCHAR(160) NOT NULL, 
    units VARCHAR(40), 
    direction VARCHAR(8), 
    equipment VARCHAR(120), 
    is_duplicate BOOLEAN NOT NULL, 
    source_document_id UUID, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_bms_points PRIMARY KEY (id), 
    CONSTRAINT fk_bms_points_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_bms_points_source_document_id_building_documents FOREIGN KEY(source_document_id) REFERENCES building_documents (id) ON DELETE SET NULL, 
    CONSTRAINT identity UNIQUE (building_id, normalised_name, device, object_ref)
);

CREATE INDEX ix_bms_points_building_id ON bms_points (building_id);

CREATE INDEX ix_bms_points_building_name ON bms_points (building_id, normalised_name);

CREATE TABLE building_profiles (
    building_id UUID NOT NULL, 
    site_name VARCHAR(200), 
    currency VARCHAR(20) NOT NULL, 
    area FLOAT, 
    hours FLOAT, 
    bench FLOAT, 
    hvac FLOAT, 
    dem FLOAT, 
    rate FLOAT, 
    gas_heat FLOAT, 
    gas_rate FLOAT, 
    tower_w FLOAT, 
    wat_rate FLOAT, 
    user_fields JSONB NOT NULL, 
    nabers_on BOOLEAN NOT NULL, 
    nabers_type VARCHAR(8) NOT NULL, 
    nabers_ref FLOAT, 
    manual_text TEXT NOT NULL, 
    manual_name VARCHAR(300) NOT NULL, 
    manual_document_id UUID, 
    bill_text TEXT NOT NULL, 
    gas_text TEXT NOT NULL, 
    water_text TEXT NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_building_profiles PRIMARY KEY (building_id), 
    CONSTRAINT ck_building_profiles_area CHECK (area IS NULL OR area >= 0), 
    CONSTRAINT ck_building_profiles_gas_heat CHECK (gas_heat IS NULL OR (gas_heat >= 0 AND gas_heat <= 100)), 
    CONSTRAINT ck_building_profiles_hours CHECK (hours IS NULL OR (hours >= 0 AND hours <= 168)), 
    CONSTRAINT ck_building_profiles_hvac CHECK (hvac IS NULL OR (hvac >= 0 AND hvac <= 100)), 
    CONSTRAINT ck_building_profiles_tower_w CHECK (tower_w IS NULL OR (tower_w >= 0 AND tower_w <= 100)), 
    CONSTRAINT fk_building_profiles_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_building_profiles_manual_document_id_building_documents FOREIGN KEY(manual_document_id) REFERENCES building_documents (id) ON DELETE SET NULL
);

CREATE TABLE electricity_bills (
    building_id UUID NOT NULL, 
    source_document_id UUID, 
    kwh FLOAT, 
    peak_kw FLOAT, 
    peak_kva FLOAT, 
    power_factor FLOAT, 
    demand_charge FLOAT, 
    period VARCHAR(40) NOT NULL, 
    cost FLOAT, 
    notes TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_electricity_bills PRIMARY KEY (id), 
    CONSTRAINT ck_electricity_bills_kwh CHECK (kwh IS NULL OR kwh >= 0), 
    CONSTRAINT ck_electricity_bills_pf CHECK (power_factor IS NULL OR (power_factor > 0 AND power_factor <= 1)), 
    CONSTRAINT fk_electricity_bills_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_electricity_bills_source_document_id_building_documents FOREIGN KEY(source_document_id) REFERENCES building_documents (id) ON DELETE SET NULL, 
    CONSTRAINT uq_electricity_bills_building_id_period UNIQUE (building_id, period)
);

CREATE INDEX ix_electricity_bills_building_id ON electricity_bills (building_id);

CREATE TABLE equipment_inventory (
    building_id UUID NOT NULL, 
    equipment_type VARCHAR(60) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    quantity INTEGER, 
    capacity FLOAT, 
    capacity_unit VARCHAR(20), 
    description TEXT, 
    source VARCHAR(10) NOT NULL, 
    document_id UUID, 
    page INTEGER, 
    quote TEXT, 
    confidence VARCHAR(10) NOT NULL, 
    verification_status VARCHAR(12) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_equipment_inventory PRIMARY KEY (id), 
    CONSTRAINT ck_equipment_inventory_confidence CHECK (confidence IN ('stated', 'derived', 'inferred')), 
    CONSTRAINT ck_equipment_inventory_verification CHECK (verification_status IN ('unverified', 'confirmed', 'rejected')), 
    CONSTRAINT ck_equipment_inventory_quantity CHECK (quantity IS NULL OR quantity >= 0), 
    CONSTRAINT fk_equipment_inventory_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_equipment_inventory_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE SET NULL
);

CREATE INDEX ix_equipment_inventory_building_id ON equipment_inventory (building_id);

CREATE TABLE extracted_document_data (
    building_id UUID NOT NULL, 
    document_id UUID, 
    source_name VARCHAR(300) NOT NULL, 
    field VARCHAR(60) NOT NULL, 
    category VARCHAR(30) NOT NULL, 
    value TEXT NOT NULL, 
    numeric_value FLOAT, 
    unit VARCHAR(30), 
    page INTEGER, 
    quote TEXT, 
    method VARCHAR(60) NOT NULL, 
    confidence VARCHAR(10) NOT NULL, 
    verification_status VARCHAR(12) NOT NULL, 
    verified_by VARCHAR(120), 
    verified_at TIMESTAMP WITH TIME ZONE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_extracted_document_data PRIMARY KEY (id), 
    CONSTRAINT ck_extracted_document_data_confidence CHECK (confidence IN ('stated', 'derived', 'inferred')), 
    CONSTRAINT ck_extracted_document_data_verification CHECK (verification_status IN ('unverified', 'confirmed', 'rejected')), 
    CONSTRAINT fk_extracted_document_data_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_extracted_document_data_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE CASCADE
);

CREATE INDEX ix_extracted_document_data_building_id ON extracted_document_data (building_id);

CREATE INDEX ix_extracted_document_data_document_id ON extracted_document_data (document_id);

CREATE TABLE financial_assumptions (
    project_id UUID NOT NULL, 
    no_capex BOOLEAN NOT NULL, 
    pt FLOAT, 
    cx FLOAT, 
    plat FLOAT, 
    tar FLOAT, 
    esc FLOAT, 
    disc FLOAT, 
    yrs FLOAT, 
    grid FLOAT, 
    gas_co2 FLOAT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_financial_assumptions PRIMARY KEY (id), 
    CONSTRAINT ck_financial_assumptions_factors_non_negative CHECK ((grid IS NULL OR grid >= 0) AND (gas_co2 IS NULL OR gas_co2 >= 0)), 
    CONSTRAINT ck_financial_assumptions_costs_non_negative CHECK ((pt IS NULL OR pt >= 0) AND (cx IS NULL OR cx >= 0) AND (plat IS NULL OR plat >= 0) AND (tar IS NULL OR tar >= 0)), 
    CONSTRAINT ck_financial_assumptions_yrs CHECK (yrs IS NULL OR (yrs >= 1 AND yrs <= 25)), 
    CONSTRAINT fk_financial_assumptions_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    CONSTRAINT uq_financial_assumptions_project_id UNIQUE (project_id)
);

CREATE TABLE gas_bills (
    building_id UUID NOT NULL, 
    source_document_id UUID, 
    raw_value FLOAT, 
    raw_unit VARCHAR(20), 
    kwh FLOAT, 
    period VARCHAR(40) NOT NULL, 
    cost FLOAT, 
    notes TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_gas_bills PRIMARY KEY (id), 
    CONSTRAINT ck_gas_bills_kwh CHECK (kwh IS NULL OR kwh >= 0), 
    CONSTRAINT fk_gas_bills_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_gas_bills_source_document_id_building_documents FOREIGN KEY(source_document_id) REFERENCES building_documents (id) ON DELETE SET NULL, 
    CONSTRAINT uq_gas_bills_building_id_period UNIQUE (building_id, period)
);

CREATE INDEX ix_gas_bills_building_id ON gas_bills (building_id);

CREATE TABLE matrix_uploads (
    building_id UUID NOT NULL, 
    framework VARCHAR(8) NOT NULL, 
    document_id UUID, 
    source VARCHAR(300) NOT NULL, 
    workbook JSONB, 
    clause_status JSONB NOT NULL, 
    summary JSONB NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_matrix_uploads PRIMARY KEY (id), 
    CONSTRAINT ck_matrix_uploads_framework CHECK (framework IN ('AIRAH', 'G36')), 
    CONSTRAINT fk_matrix_uploads_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_matrix_uploads_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE SET NULL
);

CREATE INDEX ix_matrix_uploads_building_framework ON matrix_uploads (building_id, framework, is_active);

CREATE TABLE water_bills (
    building_id UUID NOT NULL, 
    source_document_id UUID, 
    raw_value FLOAT, 
    raw_unit VARCHAR(20), 
    kl FLOAT, 
    period VARCHAR(40) NOT NULL, 
    cost FLOAT, 
    notes TEXT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_water_bills PRIMARY KEY (id), 
    CONSTRAINT ck_water_bills_kl CHECK (kl IS NULL OR kl >= 0), 
    CONSTRAINT fk_water_bills_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_water_bills_source_document_id_building_documents FOREIGN KEY(source_document_id) REFERENCES building_documents (id) ON DELETE SET NULL, 
    CONSTRAINT uq_water_bills_building_id_period UNIQUE (building_id, period)
);

CREATE INDEX ix_water_bills_building_id ON water_bills (building_id);

CREATE TABLE analysis_results (
    run_id UUID NOT NULL, 
    building_id UUID NOT NULL, 
    overall INTEGER NOT NULL, 
    scores JSONB NOT NULL, 
    annual_savings FLOAT, 
    annual_kwh_savings FLOAT, 
    gap_count INTEGER NOT NULL, 
    meta TEXT NOT NULL, 
    results JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_analysis_results PRIMARY KEY (id), 
    CONSTRAINT fk_analysis_results_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_analysis_results_run_id_analysis_runs FOREIGN KEY(run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
    CONSTRAINT uq_analysis_results_run_id UNIQUE (run_id)
);

CREATE INDEX ix_analysis_results_building_id ON analysis_results (building_id);

CREATE TABLE generated_reports (
    building_id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    run_id UUID NOT NULL, 
    framework VARCHAR(8) NOT NULL, 
    kind VARCHAR(14) NOT NULL, 
    version INTEGER NOT NULL, 
    status VARCHAR(10) NOT NULL, 
    title VARCHAR(300) NOT NULL, 
    formats JSONB NOT NULL, 
    html_key VARCHAR(200), 
    html_sha256 VARCHAR(64), 
    html_size INTEGER, 
    pdf_key VARCHAR(200), 
    pdf_sha256 VARCHAR(64), 
    pdf_size INTEGER, 
    pdf_error TEXT, 
    error TEXT, 
    actor VARCHAR(120) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_generated_reports PRIMARY KEY (id), 
    CONSTRAINT ck_generated_reports_framework CHECK (framework IN ('AIRAH', 'G36')), 
    CONSTRAINT ck_generated_reports_kind CHECK (kind IN ('executive', 'detailed_gap')), 
    CONSTRAINT ck_generated_reports_status CHECK (status IN ('queued', 'rendering', 'ready', 'failed')), 
    CONSTRAINT fk_generated_reports_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_generated_reports_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    CONSTRAINT fk_generated_reports_run_id_analysis_runs FOREIGN KEY(run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE, 
    CONSTRAINT uq_generated_reports_project_id_framework_kind_version UNIQUE (project_id, framework, kind, version)
);

CREATE INDEX ix_generated_reports_building_id ON generated_reports (building_id);

CREATE INDEX ix_generated_reports_project ON generated_reports (project_id, framework, kind);

CREATE INDEX ix_generated_reports_run_id ON generated_reports (run_id);

CREATE TABLE identified_gaps (
    run_id UUID NOT NULL, 
    building_id UUID NOT NULL, 
    seq INTEGER NOT NULL, 
    layer VARCHAR(2) NOT NULL, 
    strategy_n INTEGER, 
    title TEXT NOT NULL, 
    standard TEXT, 
    observed TEXT, 
    evidence JSONB NOT NULL, 
    action TEXT, 
    priority VARCHAR(10) NOT NULL, 
    discipline VARCHAR(40) NOT NULL, 
    verification TEXT, 
    annual_value FLOAT, 
    kwh FLOAT, 
    unlock_value FLOAT, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_identified_gaps PRIMARY KEY (id), 
    CONSTRAINT fk_identified_gaps_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_identified_gaps_run_id_analysis_runs FOREIGN KEY(run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_identified_gaps_building_id ON identified_gaps (building_id);

CREATE INDEX ix_identified_gaps_run_seq ON identified_gaps (run_id, seq);

CREATE TABLE point_mappings (
    building_id UUID NOT NULL, 
    framework VARCHAR(8) NOT NULL, 
    tag VARCHAR(80) NOT NULL, 
    status INTEGER NOT NULL, 
    ref VARCHAR(300) NOT NULL, 
    bms_point_id UUID, 
    method VARCHAR(16) NOT NULL, 
    "user" BOOLEAN NOT NULL, 
    auto BOOLEAN NOT NULL, 
    verified_by VARCHAR(120), 
    verified_at TIMESTAMP WITH TIME ZONE, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_point_mappings PRIMARY KEY (id), 
    CONSTRAINT ck_point_mappings_pointlist_not_verified CHECK (NOT (status = 2 AND method = 'pointlist')), 
    CONSTRAINT ck_point_mappings_framework CHECK (framework IN ('AIRAH', 'G36')), 
    CONSTRAINT ck_point_mappings_method CHECK (method IN ('default', 'manual', 'matrix', 'g36_workbook', 'pointlist', 'auto_na', 'demo')), 
    CONSTRAINT ck_point_mappings_status CHECK (status IN (0, 1, 2, 3)), 
    CONSTRAINT fk_point_mappings_bms_point_id_bms_points FOREIGN KEY(bms_point_id) REFERENCES bms_points (id) ON DELETE SET NULL, 
    CONSTRAINT fk_point_mappings_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT uq_point_mappings_building_id_framework_tag UNIQUE (building_id, framework, tag)
);

CREATE INDEX ix_point_mappings_building_framework ON point_mappings (building_id, framework);

CREATE TABLE savings_opportunities (
    run_id UUID NOT NULL, 
    building_id UUID NOT NULL, 
    strategy_n INTEGER NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    status VARCHAR(12) NOT NULL, 
    phase VARCHAR(120), 
    readiness FLOAT NOT NULL, 
    kwh FLOAT NOT NULL, 
    gas_kwh FLOAT NOT NULL, 
    water_kl FLOAT NOT NULL, 
    annual_value FLOAT NOT NULL, 
    missing_points JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_savings_opportunities PRIMARY KEY (id), 
    CONSTRAINT fk_savings_opportunities_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_savings_opportunities_run_id_analysis_runs FOREIGN KEY(run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_savings_opportunities_building_id ON savings_opportunities (building_id);

CREATE INDEX ix_savings_opportunities_run ON savings_opportunities (run_id, strategy_n);

INSERT INTO alembic_version (version_num) VALUES ('0001') RETURNING alembic_version.version_num;

COMMIT;


-- Revision 0002 (catalogue seed rows) omitted.

BEGIN;

-- Running upgrade 0002 -> 0003

CREATE TABLE document_chunks (
    building_id UUID NOT NULL, 
    project_id UUID, 
    document_id UUID NOT NULL, 
    ordinal INTEGER NOT NULL, 
    text TEXT NOT NULL, 
    page INTEGER, 
    sheet VARCHAR(120), 
    cell_range VARCHAR(40), 
    section VARCHAR(300), 
    doc_kind VARCHAR(30) NOT NULL, 
    source VARCHAR(10) NOT NULL, 
    frameworks JSONB NOT NULL, 
    equipment JSONB NOT NULL, 
    refs JSONB NOT NULL, 
    token_estimate INTEGER NOT NULL, 
    embedding_model VARCHAR(120), 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_document_chunks PRIMARY KEY (id), 
    CONSTRAINT fk_document_chunks_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_document_chunks_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE CASCADE, 
    CONSTRAINT fk_document_chunks_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE SET NULL
);

CREATE INDEX ix_document_chunks_building_id ON document_chunks (building_id);

CREATE INDEX ix_document_chunks_building_kind ON document_chunks (building_id, doc_kind);

CREATE INDEX ix_document_chunks_document ON document_chunks (document_id, ordinal);

CREATE TABLE document_tables (
    building_id UUID NOT NULL, 
    document_id UUID NOT NULL, 
    ordinal INTEGER NOT NULL, 
    page INTEGER, 
    sheet VARCHAR(120), 
    cell_range VARCHAR(40), 
    n_rows INTEGER NOT NULL, 
    n_cols INTEGER NOT NULL, 
    rows JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_document_tables PRIMARY KEY (id), 
    CONSTRAINT fk_document_tables_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_document_tables_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE CASCADE
);

CREATE INDEX ix_document_tables_building_id ON document_tables (building_id);

CREATE INDEX ix_document_tables_document ON document_tables (document_id, ordinal);

CREATE TABLE ai_tasks (
    building_id UUID, 
    run_id UUID, 
    document_id UUID, 
    task VARCHAR(40) NOT NULL, 
    prompt_version VARCHAR(20) NOT NULL, 
    model VARCHAR(120), 
    outcome VARCHAR(12) NOT NULL, 
    attempts INTEGER NOT NULL, 
    prompt_tokens INTEGER, 
    completion_tokens INTEGER, 
    duration_ms FLOAT, 
    error TEXT, 
    meta JSONB NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_ai_tasks PRIMARY KEY (id), 
    CONSTRAINT ck_ai_tasks_outcome CHECK (outcome IN ('ok', 'invalid', 'rejected', 'error', 'unavailable')), 
    CONSTRAINT fk_ai_tasks_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_ai_tasks_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE CASCADE, 
    CONSTRAINT fk_ai_tasks_run_id_analysis_runs FOREIGN KEY(run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_ai_tasks_building_created ON ai_tasks (building_id, created_at);

CREATE TABLE equipment_point_links (
    building_id UUID NOT NULL, 
    equipment_id UUID NOT NULL, 
    tag VARCHAR(80) NOT NULL, 
    source VARCHAR(10) NOT NULL, 
    id UUID NOT NULL, 
    CONSTRAINT pk_equipment_point_links PRIMARY KEY (id), 
    CONSTRAINT fk_equipment_point_links_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_equipment_point_links_equipment_id_equipment_inventory FOREIGN KEY(equipment_id) REFERENCES equipment_inventory (id) ON DELETE CASCADE, 
    CONSTRAINT uq_equipment_point_links_equipment_id_tag UNIQUE (equipment_id, tag)
);

CREATE INDEX ix_equipment_point_links_building_id ON equipment_point_links (building_id);

CREATE TABLE equipment_strategy_links (
    building_id UUID NOT NULL, 
    equipment_id UUID NOT NULL, 
    strategy_n INTEGER NOT NULL, 
    source VARCHAR(10) NOT NULL, 
    id UUID NOT NULL, 
    CONSTRAINT pk_equipment_strategy_links PRIMARY KEY (id), 
    CONSTRAINT ck_equipment_strategy_links_strategy_n CHECK (strategy_n >= 1 AND strategy_n <= 20), 
    CONSTRAINT fk_equipment_strategy_links_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_equipment_strategy_links_equipment_id_equipment_inventory FOREIGN KEY(equipment_id) REFERENCES equipment_inventory (id) ON DELETE CASCADE, 
    CONSTRAINT uq_equipment_strategy_links_equipment_id_strategy_n UNIQUE (equipment_id, strategy_n)
);

CREATE INDEX ix_equipment_strategy_links_building_id ON equipment_strategy_links (building_id);

ALTER TABLE building_documents DROP CONSTRAINT ck_building_documents_kind;

ALTER TABLE building_documents DROP CONSTRAINT ck_building_documents_status;

ALTER TABLE building_documents ALTER COLUMN kind TYPE VARCHAR(30);

ALTER TABLE building_documents ALTER COLUMN status TYPE VARCHAR(16);

UPDATE building_documents SET status = 'extracted' WHERE status = 'processed';

ALTER TABLE building_documents ADD CONSTRAINT ck_building_documents_kind CHECK (kind IN ('electricity_bill', 'gas_bill', 'water_bill', 'manual', 'matrix_airah', 'matrix_g36', 'pointlist', 'functional_description', 'reference_standard', 'energy_audit', 'equipment_schedule', 'bms_export', 'trend_log', 'other'));

ALTER TABLE building_documents ADD CONSTRAINT ck_building_documents_status CHECK (status IN ('uploaded', 'processing', 'extracted', 'indexed', 'partial', 'failed', 'requires_review'));

ALTER TABLE building_profiles ADD COLUMN address VARCHAR(300);

ALTER TABLE building_profiles ADD COLUMN building_type VARCHAR(80);

ALTER TABLE building_profiles ADD COLUMN floors INTEGER;

ALTER TABLE building_profiles ADD COLUMN occupancy VARCHAR(200);

ALTER TABLE building_profiles ADD COLUMN energy_sources JSONB DEFAULT '[]' NOT NULL;

ALTER TABLE building_profiles ADD COLUMN hvac_system_types JSONB DEFAULT '[]' NOT NULL;

ALTER TABLE building_profiles ADD COLUMN bms_platform VARCHAR(120);

ALTER TABLE building_profiles ADD COLUMN control_systems VARCHAR(300);

ALTER TABLE building_profiles ADD CONSTRAINT ck_building_profiles_floors CHECK (floors IS NULL OR (floors >= 0 AND floors <= 500));

ALTER TABLE equipment_inventory ADD COLUMN equipment_code VARCHAR(60);

ALTER TABLE equipment_inventory ADD COLUMN location VARCHAR(200);

ALTER TABLE equipment_inventory ADD COLUMN manufacturer VARCHAR(120);

ALTER TABLE equipment_inventory ADD COLUMN sheet VARCHAR(120);

UPDATE alembic_version SET version_num='0003' WHERE alembic_version.version_num = '0002';

-- Running upgrade 0003 -> 0004

CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE document_chunks ADD COLUMN embedding VECTOR(1024);

CREATE INDEX ix_document_chunks_embedding_hnsw ON document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE requirement_sets (
    building_id UUID NOT NULL, 
    project_id UUID NOT NULL, 
    document_id UUID, 
    framework VARCHAR(8) NOT NULL, 
    version INTEGER NOT NULL, 
    name VARCHAR(300) NOT NULL, 
    sheet VARCHAR(120), 
    active BOOLEAN NOT NULL, 
    n_items INTEGER NOT NULL, 
    items JSONB NOT NULL, 
    actor VARCHAR(120) NOT NULL, 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_requirement_sets PRIMARY KEY (id), 
    CONSTRAINT ck_requirement_sets_framework CHECK (framework IN ('AIRAH', 'G36')), 
    CONSTRAINT fk_requirement_sets_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_requirement_sets_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE SET NULL, 
    CONSTRAINT fk_requirement_sets_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE CASCADE, 
    CONSTRAINT uq_requirement_sets_project_id_framework_version UNIQUE (project_id, framework, version)
);

CREATE INDEX ix_requirement_sets_building_id ON requirement_sets (building_id);

CREATE TABLE ai_findings (
    run_id UUID NOT NULL, 
    building_id UUID NOT NULL, 
    ai_task_id UUID, 
    seq INTEGER NOT NULL, 
    finding_id VARCHAR(40) NOT NULL, 
    framework VARCHAR(8) NOT NULL, 
    scope VARCHAR(40) NOT NULL, 
    requirement_reference VARCHAR(120) NOT NULL, 
    equipment VARCHAR(200), 
    finding_title VARCHAR(200) NOT NULL, 
    expected_condition TEXT NOT NULL, 
    actual_condition TEXT NOT NULL, 
    gap_description TEXT NOT NULL, 
    ai_severity VARCHAR(14) NOT NULL, 
    rule_severity VARCHAR(14) NOT NULL, 
    rule VARCHAR(80) NOT NULL, 
    priority VARCHAR(14) NOT NULL, 
    confidence FLOAT NOT NULL, 
    verification_status VARCHAR(20) NOT NULL, 
    recommended_action TEXT NOT NULL, 
    verification_method TEXT NOT NULL, 
    points_referenced JSONB NOT NULL, 
    validation_status VARCHAR(12) NOT NULL, 
    validation_notes JSONB NOT NULL, 
    model VARCHAR(120), 
    prompt_version VARCHAR(20), 
    id UUID NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    CONSTRAINT pk_ai_findings PRIMARY KEY (id), 
    CONSTRAINT ck_ai_findings_framework CHECK (framework IN ('AIRAH', 'G36')), 
    CONSTRAINT ck_ai_findings_rule_severity CHECK (rule_severity IN ('Critical', 'High', 'Medium', 'Low', 'Informational')), 
    CONSTRAINT ck_ai_findings_validation_status CHECK (validation_status IN ('accepted', 'downgraded', 'rejected')), 
    CONSTRAINT ck_ai_findings_verification_status CHECK (verification_status IN ('VERIFIED', 'MAPPED_UNVERIFIED', 'INFERRED', 'MISSING', 'CONFLICTING', 'NOT_APPLICABLE')), 
    CONSTRAINT ck_ai_findings_confidence CHECK (confidence >= 0 AND confidence <= 1), 
    CONSTRAINT fk_ai_findings_ai_task_id_ai_tasks FOREIGN KEY(ai_task_id) REFERENCES ai_tasks (id) ON DELETE SET NULL, 
    CONSTRAINT fk_ai_findings_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_ai_findings_run_id_analysis_runs FOREIGN KEY(run_id) REFERENCES analysis_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_ai_findings_building_id ON ai_findings (building_id);

CREATE INDEX ix_ai_findings_run_seq ON ai_findings (run_id, seq);

CREATE TABLE report_evidence (
    report_id UUID NOT NULL, 
    building_id UUID NOT NULL, 
    ordinal INTEGER NOT NULL, 
    role VARCHAR(20) NOT NULL, 
    document_id UUID, 
    chunk_id UUID, 
    document_name VARCHAR(300) NOT NULL, 
    document_sha256 VARCHAR(64), 
    page INTEGER, 
    sheet VARCHAR(120), 
    cell_range VARCHAR(40), 
    label TEXT, 
    id UUID NOT NULL, 
    CONSTRAINT pk_report_evidence PRIMARY KEY (id), 
    CONSTRAINT fk_report_evidence_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_report_evidence_chunk_id_document_chunks FOREIGN KEY(chunk_id) REFERENCES document_chunks (id) ON DELETE SET NULL, 
    CONSTRAINT fk_report_evidence_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE SET NULL, 
    CONSTRAINT fk_report_evidence_report_id_generated_reports FOREIGN KEY(report_id) REFERENCES generated_reports (id) ON DELETE CASCADE
);

CREATE INDEX ix_report_evidence_building_id ON report_evidence (building_id);

CREATE INDEX ix_report_evidence_report ON report_evidence (report_id, ordinal);

CREATE TABLE finding_evidence (
    finding_id UUID NOT NULL, 
    building_id UUID NOT NULL, 
    ordinal INTEGER NOT NULL, 
    chunk_id UUID, 
    document_id UUID, 
    document_name VARCHAR(300) NOT NULL, 
    page INTEGER, 
    sheet VARCHAR(120), 
    cell_range VARCHAR(40), 
    section VARCHAR(300), 
    quote TEXT NOT NULL, 
    id UUID NOT NULL, 
    CONSTRAINT pk_finding_evidence PRIMARY KEY (id), 
    CONSTRAINT fk_finding_evidence_building_id_buildings FOREIGN KEY(building_id) REFERENCES buildings (id) ON DELETE CASCADE, 
    CONSTRAINT fk_finding_evidence_chunk_id_document_chunks FOREIGN KEY(chunk_id) REFERENCES document_chunks (id) ON DELETE SET NULL, 
    CONSTRAINT fk_finding_evidence_document_id_building_documents FOREIGN KEY(document_id) REFERENCES building_documents (id) ON DELETE SET NULL, 
    CONSTRAINT fk_finding_evidence_finding_id_ai_findings FOREIGN KEY(finding_id) REFERENCES ai_findings (id) ON DELETE CASCADE
);

CREATE INDEX ix_finding_evidence_finding_id ON finding_evidence (finding_id);

ALTER TABLE analysis_runs ADD COLUMN evidence JSONB DEFAULT '{}' NOT NULL;

ALTER TABLE analysis_runs ADD COLUMN ai_status VARCHAR(12) DEFAULT 'pending' NOT NULL;

ALTER TABLE analysis_runs ADD COLUMN ai_summary JSONB DEFAULT '{}' NOT NULL;

ALTER TABLE analysis_runs ADD CONSTRAINT ck_analysis_runs_ai_status CHECK (ai_status IN ('pending', 'running', 'done', 'partial', 'unavailable', 'failed'));

ALTER TABLE generated_reports DROP CONSTRAINT ck_generated_reports_framework;

ALTER TABLE generated_reports DROP CONSTRAINT ck_generated_reports_kind;

ALTER TABLE generated_reports ADD COLUMN run_ids JSONB DEFAULT '[]' NOT NULL;

ALTER TABLE generated_reports ADD COLUMN data_version VARCHAR(64);

ALTER TABLE generated_reports ADD COLUMN validation_status VARCHAR(10) DEFAULT 'pending' NOT NULL;

ALTER TABLE generated_reports ADD COLUMN validation JSONB DEFAULT '{}' NOT NULL;

ALTER TABLE generated_reports ADD COLUMN approved_by VARCHAR(120);

ALTER TABLE generated_reports ADD COLUMN approved_at TIMESTAMP WITH TIME ZONE;

ALTER TABLE generated_reports ADD COLUMN narratives JSONB DEFAULT '{}' NOT NULL;

ALTER TABLE generated_reports ADD CONSTRAINT ck_generated_reports_framework CHECK (framework IN ('AIRAH', 'G36', 'BOTH'));

ALTER TABLE generated_reports ADD CONSTRAINT ck_generated_reports_kind CHECK (kind IN ('executive', 'detailed_gap', 'overview'));

ALTER TABLE generated_reports ADD CONSTRAINT ck_generated_reports_validation_status CHECK (validation_status IN ('pending', 'passed', 'warnings', 'failed'));

ALTER TABLE identified_gaps ADD COLUMN category VARCHAR(14);

ALTER TABLE identified_gaps ADD COLUMN category_rule VARCHAR(80);

ALTER TABLE identified_gaps ADD COLUMN evidence_status VARCHAR(20);

UPDATE alembic_version SET version_num='0004' WHERE alembic_version.version_num = '0003';

-- Running upgrade 0004 -> 0005

UPDATE alembic_version SET version_num='0005' WHERE alembic_version.version_num = '0004';

COMMIT;

