-- Friends & family of the forecaster. No public access at all: only the bot (service key)
-- and the "web" server function touch these tables (RLS on, no policies).
create table if not exists profiles (
  chat bigint primary key,                 -- Telegram chat id
  rec jsonb not null default '{}'::jsonb,  -- name, status, home, alerts, chat memory...
  page text unique,                        -- random key of the person's web page
  web_hash text unique,                    -- sha256 of the personal site link token
  updated_at timestamptz default now()
);
create table if not exists qa_usage (
  id bigserial primary key,
  chat bigint,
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

-- atomic partial update of a profile (bot and site can both write without overwriting each other)
create or replace function merge_profile(p_chat bigint, p_patch jsonb) returns void
language sql security definer set search_path = public as $$
  insert into profiles(chat, rec) values (p_chat, p_patch)
  on conflict (chat) do update set rec = profiles.rec || p_patch, updated_at = now();
$$;
revoke execute on function merge_profile(bigint, jsonb) from public, anon, authenticated;
