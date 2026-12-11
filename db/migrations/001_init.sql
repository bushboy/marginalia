create extension if not exists pgcrypto;

create table demo_sessions (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  model_calls int not null default 0
);

create table clients (
  id uuid primary key default gen_random_uuid(),
  demo_session_id uuid not null references demo_sessions(id) on delete cascade,
  alias text not null,
  presenting_problem text not null,
  goals jsonb not null default '[]',
  created_at timestamptz not null default now()
);

create table appointments (
  id uuid primary key default gen_random_uuid(),
  demo_session_id uuid not null references demo_sessions(id) on delete cascade,
  client_id uuid not null references clients(id) on delete cascade,
  starts_at timestamptz not null,
  duration_min int not null default 50,
  session_number int not null,
  status text not null default 'scheduled' check (status in ('scheduled','completed','cancelled'))
);

create table notes (
  id uuid primary key default gen_random_uuid(),
  demo_session_id uuid not null references demo_sessions(id) on delete cascade,
  client_id uuid not null references clients(id) on delete cascade,
  appointment_id uuid references appointments(id) on delete set null,
  session_number int not null,
  session_date date not null,
  format text not null check (format in ('SOAP','DAP')),
  body jsonb not null,
  homework jsonb not null default '[]',
  goals_touched jsonb not null default '[]',
  practitioner_flags jsonb not null default '[]',
  open_questions jsonb not null default '[]',
  decisions jsonb not null default '[]',
  written_text text,
  dictation_transcript text,
  status text not null default 'draft' check (status in ('draft','signed')),
  signed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table amendments (
  id uuid primary key default gen_random_uuid(),
  note_id uuid not null references notes(id) on delete cascade,
  body text not null,
  reason text not null,
  created_at timestamptz not null default now()
);

create table prep_briefs (
  id uuid primary key default gen_random_uuid(),
  demo_session_id uuid not null references demo_sessions(id) on delete cascade,
  appointment_id uuid not null references appointments(id) on delete cascade,
  body jsonb not null,
  dropped_items int not null default 0,
  model text not null,
  from_fallback boolean not null default false,
  created_at timestamptz not null default now()
);

create table agent_runs (
  id uuid primary key default gen_random_uuid(),
  demo_session_id uuid not null references demo_sessions(id) on delete cascade,
  kind text not null,
  status text not null,
  steps jsonb not null default '[]',
  dropped_items int not null default 0,
  error text,
  duration_ms int,
  created_at timestamptz not null default now()
);

create index on clients(demo_session_id);
create index on appointments(demo_session_id, starts_at);
create index on notes(client_id, session_number);
create index on agent_runs(demo_session_id, created_at desc);

create or replace function enforce_append_only() returns trigger as $$
begin
  if current_setting('app.allow_purge', true) = 'on' then
    return coalesce(new, old);
  end if;
  if tg_table_name = 'notes' then
    if old.status = 'signed' then
      raise exception 'Signed notes are append-only. Add an amendment instead.';
    end if;
    return coalesce(new, old);
  end if;
  if tg_table_name = 'amendments' then
    raise exception 'Amendments cannot be changed or removed.';
  end if;
  return coalesce(new, old);
end $$ language plpgsql;

create trigger notes_append_only before update or delete on notes
  for each row execute function enforce_append_only();
create trigger amendments_append_only before update or delete on amendments
  for each row execute function enforce_append_only();
