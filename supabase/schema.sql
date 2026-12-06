-- Friends & family of the forecaster. No public access at all: only the bot (service key)
-- and the "web" server function touch these tables (RLS on, no policies).
-- A person can come from the site (Google sign-in, email) and/or Telegram (chat id).
create table if not exists profiles (
  id uuid primary key default gen_random_uuid(),
  chat bigint unique,                      -- Telegram chat id (if connected)
  email text unique,                       -- Google sign-in (if signed in on the site)
  rec jsonb not null default '{}'::jsonb,  -- name, status, home, alerts, chat memory...
  page text unique,                        -- random key of the person's web page
  web_hash text unique,                    -- sha256 of a personal site link token (Telegram users)
  updated_at timestamptz default now()
);
create table if not exists qa_usage (
  id bigserial primary key,
  pid uuid,
  t timestamptz default now(),
  usd numeric,
  kind text,                               -- qa (owner) / qa_friend
  via text                                 -- telegram / web
);
create table if not exists contexts (
  key text primary key,                    -- qa_system, digest, fc, tl:<page key>
  body text,
  updated_at timestamptz default now()
);
alter table profiles enable row level security;
alter table qa_usage enable row level security;
alter table contexts enable row level security;

-- atomic partial update of a profile (bot and site write without overwriting each other)
create or replace function merge_profile(p_id uuid, p_patch jsonb) returns void
language sql security definer set search_path = public as $$
  update profiles set rec = rec || p_patch, updated_at = now() where id = p_id;
$$;
revoke execute on function merge_profile(uuid, jsonb) from public, anon, authenticated;

-- new projects don't grant table access to service_role by default
grant usage on schema public to service_role;
grant select, insert, update, delete on profiles, qa_usage, contexts to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on function merge_profile(uuid, jsonb) to service_role;

-- one long-lived site login per device (after Google sign-in or a Telegram link). Google's own
-- session got lost in the browser (page reloads during its token refresh, 6/12), so the site
-- keeps this token instead: it stays valid until that device signs out.
create table if not exists web_tokens (
  hash text primary key,                   -- sha256 of the token kept in the browser
  pid uuid not null references profiles(id) on delete cascade,
  t timestamptz default now()
);
alter table web_tokens enable row level security;
grant select, insert, update, delete on web_tokens to service_role;

-- setup run 2026-12-03T23:15:09Z
