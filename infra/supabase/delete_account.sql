-- Lets signed-in people delete their own sign-in (name and email) at Supabase. Run once in the project's
-- SQL Editor. The app calls it as delete_account(); this way Tangent never holds Supabase's secret key.
create or replace function public.delete_account() returns void
language sql security definer set search_path = '' as $$
  delete from auth.users where id = (select auth.uid());
$$;
revoke execute on function public.delete_account() from public, anon;
grant execute on function public.delete_account() to authenticated;
