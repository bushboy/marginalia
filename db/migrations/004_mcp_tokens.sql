create table mcp_tokens (
  token_hash text primary key,
  demo_session_id uuid not null references demo_sessions(id) on delete cascade,
  created_at timestamptz not null default now(),
  revoked_at timestamptz
);

create index mcp_tokens_session_idx on mcp_tokens (demo_session_id);
