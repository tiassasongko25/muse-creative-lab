-- Optional migration untuk menyimpan metadata JSON pesan & status tabel tasks
-- Jalankan di Supabase Dashboard -> SQL Editor jika ingin kolom metadata & tabel tasks aktif

alter table public.messages
  add column if not exists metadata jsonb;

create table if not exists public.tasks (
  task_id text primary key,
  status text not null default 'open',
  last_event text,
  metadata jsonb,
  updated_at timestamptz not null default now()
);

alter table public.tasks enable row level security;

do $$
begin
  if not exists (
    select 1 from pg_policies
    where schemaname = 'public'
      and tablename = 'tasks'
      and policyname = 'Allow anon read tasks'
  ) then
    create policy "Allow anon read tasks"
      on public.tasks
      for select
      to anon
      using (true);
  end if;
end $$;
