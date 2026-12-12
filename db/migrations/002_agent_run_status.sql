alter table agent_runs
  add constraint agent_runs_status_check
  check (status in ('running', 'ok', 'error', 'fallback', 'rate_limited'));
