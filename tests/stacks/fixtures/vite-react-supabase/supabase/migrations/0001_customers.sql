create table customers (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  email text not null,
  owner_id uuid references auth.users(id)
);
alter table customers enable row level security;
create policy "owner_read" on customers for select using (auth.uid() = owner_id);
create policy "owner_insert" on customers for insert with check (auth.uid() = owner_id);
