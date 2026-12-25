PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS repositories (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL,
    git_root TEXT,
    commit_sha TEXT,
    index_status TEXT NOT NULL DEFAULT 'PENDING',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    active_snapshot_id TEXT
);

CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    commit_sha TEXT,
    graph_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (repository_id, graph_version),
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    language TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    processable INTEGER NOT NULL DEFAULT 1,
    parse_status TEXT NOT NULL DEFAULT 'PENDING',
    updated_at TEXT NOT NULL,
    UNIQUE (repository_id, path),
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS symbols (
    id TEXT PRIMARY KEY,
    file_id TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    name TEXT NOT NULL,
    symbol_type TEXT NOT NULL,
    signature TEXT,
    parent_qualified_name TEXT,
    parent_class TEXT,
    bases_json TEXT NOT NULL DEFAULT '[]',
    decorators_json TEXT NOT NULL DEFAULT '[]',
    is_async INTEGER NOT NULL DEFAULT 0,
    is_test INTEGER NOT NULL DEFAULT 0,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    FOREIGN KEY (file_id) REFERENCES files(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS graph_nodes (
    snapshot_id TEXT NOT NULL,
    id TEXT NOT NULL,
    node_kind TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    name TEXT NOT NULL,
    symbol_type TEXT,
    file_path TEXT,
    start_line INTEGER,
    end_line INTEGER,
    signature TEXT,
    parent_class TEXT,
    is_test INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS edges (
    snapshot_id TEXT NOT NULL,
    id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    relationship TEXT NOT NULL,
    resolution TEXT NOT NULL,
    evidence_file_id TEXT,
    evidence_file_path TEXT,
    evidence_line INTEGER,
    confidence REAL,
    expression TEXT,
    resolution_category TEXT,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE,
    FOREIGN KEY (evidence_file_id) REFERENCES files(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS code_chunks (
    snapshot_id TEXT NOT NULL,
    id TEXT NOT NULL,
    symbol_id TEXT,
    file_id TEXT NOT NULL,
    qualified_name TEXT NOT NULL DEFAULT '',
    file_path TEXT NOT NULL DEFAULT '',
    start_line INTEGER NOT NULL DEFAULT 1,
    end_line INTEGER NOT NULL DEFAULT 1,
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE,
    FOREIGN KEY (symbol_id) REFERENCES symbols(id) ON DELETE SET NULL,
    FOREIGN KEY (file_id) REFERENCES files(id) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE IF NOT EXISTS code_chunks_fts USING fts5(
    chunk_id UNINDEXED,
    snapshot_id UNINDEXED,
    symbol_id UNINDEXED,
    qualified_name,
    file_path,
    content
);

CREATE TABLE IF NOT EXISTS change_events (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    snapshot_id TEXT,
    change_type TEXT NOT NULL,
    file_path TEXT NOT NULL,
    summary TEXT,
    detected_at TEXT NOT NULL,
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS index_jobs (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    snapshot_id TEXT,
    status TEXT NOT NULL,
    error_message TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS evaluation_cases (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    dataset_type TEXT NOT NULL,
    question TEXT NOT NULL,
    expected_payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evaluation_runs (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    snapshot_id TEXT,
    metrics_payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE,
    FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_files_repo_path ON files(repository_id, path);
CREATE INDEX IF NOT EXISTS idx_files_repo_hash ON files(repository_id, content_hash);
CREATE INDEX IF NOT EXISTS idx_symbols_file_id ON symbols(file_id);
CREATE INDEX IF NOT EXISTS idx_symbols_qualified_name ON symbols(qualified_name);
CREATE INDEX IF NOT EXISTS idx_graph_nodes_snapshot_qname ON graph_nodes(snapshot_id, qualified_name);
CREATE INDEX IF NOT EXISTS idx_graph_nodes_snapshot_kind ON graph_nodes(snapshot_id, node_kind);
CREATE INDEX IF NOT EXISTS idx_edges_snapshot_source ON edges(snapshot_id, source_id);
CREATE INDEX IF NOT EXISTS idx_edges_snapshot_target ON edges(snapshot_id, target_id);
CREATE INDEX IF NOT EXISTS idx_edges_snapshot_rel_res ON edges(snapshot_id, relationship, resolution);
CREATE INDEX IF NOT EXISTS idx_snapshots_repo_version ON snapshots(repository_id, graph_version);
CREATE INDEX IF NOT EXISTS idx_code_chunks_snapshot ON code_chunks(snapshot_id, symbol_id);
CREATE INDEX IF NOT EXISTS idx_change_events_repo ON change_events(repository_id, detected_at);
CREATE INDEX IF NOT EXISTS idx_index_jobs_repo ON index_jobs(repository_id, started_at);


CREATE TABLE IF NOT EXISTS assistant_conversations (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    snapshot_id TEXT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS assistant_messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    repository_id TEXT NOT NULL,
    snapshot_id TEXT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    intent TEXT,
    workflow TEXT,
    mode TEXT,
    model TEXT,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    citations_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES assistant_conversations(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_assistant_conv_repo
    ON assistant_conversations(repository_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_assistant_msg_conv
    ON assistant_messages(conversation_id, created_at ASC);


CREATE TABLE IF NOT EXISTS impact_analyses (
    id TEXT PRIMARY KEY,
    repository_id TEXT NOT NULL,
    base_snapshot_id TEXT,
    target_snapshot_id TEXT,
    input_mode TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    risk_score INTEGER NOT NULL,
    affected_count INTEGER NOT NULL DEFAULT 0,
    report_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (repository_id) REFERENCES repositories(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_impact_analyses_repo
    ON impact_analyses(repository_id, created_at DESC);
