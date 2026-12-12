create table demo_handoffs (
  token_hash text primary key,
  demo_session_id uuid not null references demo_sessions(id) on delete cascade,
  appointment_id uuid not null references appointments(id) on delete cascade,
  expires_at timestamptz not null,
  used_at timestamptz,
  capture_text text
);

create index demo_handoffs_appointment_idx
  on demo_handoffs (demo_session_id, appointment_id);
