"""A copy with very many shops, goods and orders, to measure how MarkX is at that size (D-193).

    uv run python -m play.many                   about 1,000 shops, 100,000 products, 200,000 orders
    uv run python -m play.many --tenth           a tenth of it

It is started by hand and by no check. It makes the database `markx_many` anew, from nothing, on the
PostgreSQL that the tests use (`MARKX_TEST_PGHOST` and the others), and fills it with statements that
write many rows at once: everything is made up. Then MarkX itself writes the search entry of each
product, by as many processes as there are processors, and that is measured too. To look at it, start
the API with `MARKX_DATABASE_URL` as it is printed at the end; `play.many_times` measures pages there.

The rows are whole: each sum adds up, each completed sale has its fee, its two lines in the ledger and
its place on a bill. What nobody can tell from the rows is not made up: no sessions, no messages.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

NAME = os.environ.get("MARKX_MANY", "markx_many")
API = Path(__file__).resolve().parents[1]


def _connection() -> dict[str, str]:
    return {
        "PGHOST": os.environ.get("MARKX_TEST_PGHOST", "127.0.0.1"),
        "PGPORT": os.environ.get("MARKX_TEST_PGPORT", "5432"),
        "PGUSER": os.environ.get("MARKX_TEST_PGUSER", "postgres"),
        "PGPASSWORD": os.environ.get("MARKX_TEST_PGPASSWORD", "postgres_dev_only"),
    }


def url(role: str) -> str:
    there = _connection()
    return f"postgresql+psycopg://{role}:{role}_dev-only@{there['PGHOST']}:{there['PGPORT']}/{NAME}"


# Before MarkX is imported anywhere: it reads this once. Never another database than this one.
os.environ["MARKX_ENV"] = "test"
os.environ["MARKX_DATABASE_URL"] = url("markx_app")
os.environ["MARKX_MIGRATION_DATABASE_URL"] = url("markx_migrator")
os.environ.setdefault("MARKX_LOG_LEVEL", "WARNING")

# Ids as MarkX makes them (UUIDv7): their order is the order of time.
HELPERS = """
create or replace function pg_temp.id(moment timestamptz) returns uuid language sql volatile as $$
  select (lpad(to_hex((extract(epoch from moment) * 1000)::bigint), 12, '0') || '7'
    || substr(md5(random()::text || clock_timestamp()::text), 1, 3) || 'a'
    || substr(md5(random()::text), 1, 15))::uuid $$;
create or replace function pg_temp.code(n bigint) returns text language sql immutable as $$
  select 'MX-' || string_agg(substr('34679ACDEFGHJKMNPQRTUVWXY',
    ((n * 7919 + 1234567) % 244140625 / power(25, i)::bigint % 25)::int + 1, 1), '')
  from generate_series(0, 5) i $$;
-- The rules of the database hold for what people do, one row at a time: here whole years are written
-- at once, in the state in which they ended.
set session_replication_role = replica;
"""

PEOPLE = """
create temp table t_users as
  select n, pg_temp.id(now() - interval '400 days' + n * interval '1 minute') id,
         now() - interval '400 days' + n * interval '1 minute' made
  from generate_series(1::bigint, %(users)s) n;
create unique index on t_users (n);
insert into users (id, phone, name, language, created_at)
  select id, '+2519' || lpad((20000000 + n)::text, 8, '0'), 'Person ' || n,
         case when n %% 3 = 0 then 'en' else 'am' end, made from t_users;

create temp table t_shops as
  select n, pg_temp.id(now() - interval '399 days' + n * interval '3 hours') id,
         now() - interval '399 days' + n * interval '3 hours' made,
         (select id from t_users u where u.n = s.n) owner
  from generate_series(1::bigint, %(shops)s) s(n);
create unique index on t_shops (n);
insert into sellers (id, kind, legal_name, trade_name, tin, contact_phone, shop_address,
    verification_level, status, review_state, reviewed_at, verified_at, submitted_at,
    shop_visited_at, seen_how, recheck_due_on, created_at)
  select id, 'business', 'Made up shop ' || n || ' PLC', 'Made up shop ' || n,
         lpad((9000000000 + n)::text, 10, '0'), '+2519' || lpad((10000000 + n)::text, 8, '0'),
         'A street that is made up, shop ' || n, 2,
         case when n %% 100 = 0 then 'suspended' else 'active' end, 'approved',
         made, made, made, made, 'visit', (made + interval '1 year' + interval '60 days')::date, made
  from t_shops;
insert into stores (id, seller_id, slug, name, created_at)
  select pg_temp.id(made), id, 'made-up-shop-' || n, 'Made up shop ' || n, made from t_shops;
insert into seller_members (id, seller_id, user_id, role, created_at)
  select pg_temp.id(made), id, owner, 'owner', made from t_shops;
"""

# Shops are of very different size: the first has some thousand products, most have fewer than fifty.
GOODS = """
create temp table t_goods as
  select row_number() over () g, * from (values {goods}) as v(category, en, am, brand, price);
create temp table t_brands as
  select brand, pg_temp.id(now() - interval '400 days') id from t_goods where brand <> '' group by brand;
insert into brands (id, slug, name)
  select id, 'b-' || substr(md5(brand), 1, 12), brand from t_brands;
create temp table t_products as
  select n, pg_temp.id(made) id, made, own, g.*, c.id category_id, b.id brand_id,
         (select id from t_shops s where s.n = p.shop) shop_id, shop
  from (select n, now() - interval '390 days' + n * (interval '380 days' / %(products)s) made,
               n %% 10 < 7 own, 1 + floor(power(random(), 3) * %(shops)s)::int shop,
               1 + (n * 7919) %% (select count(*) from t_goods) g
        from generate_series(1::bigint, %(products)s) n) p
  join t_goods g using (g)
  join categories c on c.slug = g.category
  left join t_brands b on b.brand = g.brand;
insert into products (id, category_id, brand_id, slug, status, owner_seller_id, created_at)
  select id, category_id, brand_id, 'made-up-' || n,
         case when n %% 200 = 0 then 'pending_review' else 'approved' end,
         case when own then shop_id end, made from t_products;
insert into product_translations (product_id, language, name)
  select id, 'en', en || ' ' || n from t_products where en <> '' union all
  select id, 'am', am || ' ' || n from t_products where am <> '';
create unique index on t_products (id);
create temp table t_versions as
  select pg_temp.id(p.made) id, p.id product_id, p.n, v, p.made from t_products p,
    generate_series(0, case when n %% 5 = 0 then 1 else 0 end) v;
insert into product_variants (id, product_id, attribute_key, position, created_at)
  select id, product_id, case when v = 0 then '' else 'v' || v end, v, made from t_versions;
insert into product_images (id, product_id, file_key, width, height, status, thumb_bytes, main_bytes,
    processed_at, created_at)
  select pg_temp.id(made), id, 'products/' || id || '/1', 800, 800, 'ready', 4000, 40000, made, made
  from t_products;
create temp table t_offers as
  select pg_temp.id(p.made) id, v.id variant_id, p.id product_id, p.en, p.am, p.made, one.shop_id,
         greatest(p.price * 100 + ((p.n * 31 + one.k * 17) %% 40 - 20) * 100, 100)::bigint price,
         row_number() over () o
  from t_products p join t_versions v on v.product_id = p.id
  join lateral (
    select 0 k, p.shop_id union all
    select k, (select id from t_shops s where s.n = 1 + (p.n * k * 13 + v.v) %% %(shops)s)
    from generate_series(1, case when p.own then 0 else p.n %% 4 end) k) one on true
  where p.shop_id is not null;
create unique index on t_offers (id);
create index on t_offers (variant_id);
delete from t_offers a using t_offers b where a.variant_id = b.variant_id and a.shop_id = b.shop_id
  and a.o > b.o;
create index on t_offers (shop_id, id);
analyze t_offers; analyze t_products;
insert into offers (id, seller_id, variant_id, condition, price_santim, delivers_by_seller_rider,
    offers_shop_collection, status, price_confirmed_at, stock_confirmed_at, created_at)
  select id, shop_id, variant_id, case when o %% 12 = 0 then 'used' else 'new' end, price, true, true,
         case when o %% 25 = 0 then 'stale' when o %% 40 = 0 then 'paused' else 'active' end,
         now() - (o %% 13) * interval '1 day' - case when o %% 25 = 0 then interval '20 days'
           else interval '0' end, now() - (o %% 13) * interval '1 day', made
  from t_offers;
insert into inventory (offer_id, on_hand, reserved)
  select id, case when o %% 15 = 0 then 0 else 5 + o %% 40 end, 0 from t_offers;
insert into offer_price_history (id, offer_id, old_price_santim, new_price_santim, changed_at)
  select pg_temp.id(made + k * interval '20 days'), id, case when k > 0 then price + 500 end, price,
         made + k * interval '20 days' from t_offers, generate_series(0, 1) k;
"""

# Thirteen months of orders, more of them lately; one in six goes to two shops.
ORDERS = """
create temp table t_pick as select row_number() over (order by random()) r, * from t_offers;
create unique index on t_pick (r);
create temp table t_orders as
  select o.n, pg_temp.id(o.made) id, o.made, u.id buyer, 1 + (o.n %% 6 = 0)::int parts, 1 + o.n %% 2 lines
  from (select n, now() - interval '395 days' * power(1 - n::float8 / %(orders)s, 1.3)
               - interval '1 minute' made, 1 + (n * 7919) %% %(users)s who
        from generate_series(1::bigint, %(orders)s) n) o
  join t_users u on u.n = o.who;
create temp table t_parts as
  select row_number() over () s, pg_temp.id(o.made) id, o.id order_id, o.n, o.made, o.buyer, o.lines, part,
         f.shop_id, f.id first_offer, f.r first_r,
         case when o.made > now() - interval '20 minutes' then 'placed'
              when o.made > now() - interval '1 day' then (array['confirmed','ready','out_for_delivery'])[1 + o.n %% 3]
              when o.made > now() - interval '3 days' then (array['delivered','out_for_delivery','delivered','confirmed'])[1 + o.n %% 4]
              when o.n %% 100 < 4 then 'cancelled' when o.n %% 100 < 6 then 'declined'
              when o.n %% 100 = 6 then 'expired' when o.n %% 100 = 7 then 'returned'
              when o.n %% 100 = 8 then 'refunded'
              when o.n %% 1000 = 9 and o.made > now() - interval '120 days' then 'disputed'
              else 'completed' end status
  from t_orders o join generate_series(1, 2) part on part <= o.parts
  join t_pick f on f.r = 1 + (o.n * 104729 + part * 31) %% (select count(*) from t_pick);
create index on t_parts (order_id);
delete from t_parts a using t_parts b where a.order_id = b.order_id and a.shop_id = b.shop_id
  and a.part > b.part;
create unique index on t_parts (id);
analyze t_parts;
create temp table t_items as
  select pg_temp.id(p.made) id, p.id part_id, p.n, 1 + (p.n + k) %% 2 quantity, f.*
  from t_parts p join generate_series(1, 2) k on k <= p.lines
  join lateral (select o.* from t_offers o where o.id = case when k = 1 then p.first_offer
     else (select x.id from t_offers x where x.shop_id = p.shop_id and x.id > p.first_offer
           order by x.id limit 1) end) f(offer_id, variant_id, product_id, en, am, offer_made, shop_id, price, o) on true;
create index on t_items (part_id);
analyze t_items;
create temp table t_sums as
  select part_id, sum(price * quantity)::bigint goods from t_items group by part_id;
create unique index on t_sums (part_id);
insert into seller_orders (id, order_id, seller_id, status, items_total_santim, delivery_fee_santim,
    total_santim, commission_santim, response_deadline, confirmed_at, ready_at, delivered_at,
    completed_at, problem_window_ends_at, paid_method, paid_at, closed_reason, answer_minutes,
    given_back_santim, created_at)
  select p.id, p.order_id, p.shop_id, p.status, goods, 15000, goods + 15000,
         case when p.status = 'completed' then least((goods * 3 + 50) / 100, 150000) else 0 end,
         p.made + interval '30 minutes',
         case when p.status not in ('placed', 'declined', 'expired') then p.made + interval '10 minutes' end,
         case when p.status in ('ready','out_for_delivery','delivered','completed','disputed','refunded','returned') then p.made + interval '3 hours' end,
         case when p.status in ('delivered','completed','disputed','refunded') then p.made + interval '1 day' end,
         case when p.status = 'completed' then p.made + interval '4 days' end,
         case when p.status in ('delivered','completed','disputed','refunded') then p.made + interval '4 days' end,
         case when p.status in ('completed','disputed','refunded') then 'cash' end,
         case when p.status in ('completed','disputed','refunded') then p.made + interval '1 day' end,
         case when p.status in ('cancelled','declined','expired','returned') then 'Made up' end,
         case when p.status not in ('placed','expired') then 10 end,
         case when p.status = 'refunded' then goods else 0 end, p.made
  from t_parts p join t_sums on part_id = p.id;
insert into orders (id, code, buyer_user_id, payment_mode, items_total_santim, delivery_total_santim,
    grand_total_santim, address_snapshot, delivery_zone_id, language, idempotency_key, created_at)
  select o.id, pg_temp.code(o.n), o.buyer, 'direct', s.goods, s.brought, s.goods + s.brought,
         jsonb_build_object('phone', (select phone from users where id = o.buyer), 'recipient_name', 'Person',
           'city', 'Addis Ababa', 'landmark', 'A gate', 'zone_code', z.code, 'area_name_en', 'Area', 'area_name_am', 'አካባቢ',
           'town_name_en', 'Addis Ababa', 'town_name_am', 'አዲስ አበባ', 'zone_name_en', z.name_en, 'zone_name_am', z.name_am,
           'region_name_en', 'Addis Ababa', 'region_name_am', 'አዲስ አበባ', 'town_has_areas', true),
         z.id, 'am', 'made-up-' || o.n, o.made
  from t_orders o
  join (select order_id, sum(items_total_santim) goods, sum(delivery_fee_santim) brought
        from seller_orders group by order_id) s on s.order_id = o.id
  cross join (select * from delivery_zones order by id limit 1) z;
insert into order_items (id, seller_order_id, offer_id, product_id, variant_id, title_am, title_en,
    condition, warranty_months, unit_price_santim, quantity, line_total_santim, commission_bps,
    commission_rule_id, commission_cap_santim)
  select i.id, part_id, offer_id, product_id, variant_id, coalesce(nullif(am, ''), en), coalesce(nullif(en, ''), am),
         'new', 0, price, quantity, price * quantity, 300, r.id, 150000
  from t_items i, (select id from commission_rules order by created_at limit 1) r;
insert into shipments (id, seller_order_id, mode, status, fee_santim, promised_hours, dispatched_at,
    delivered_at, created_at)
  select pg_temp.id(created_at), id, 'seller_rider',
         case status when 'placed' then 'pending' when 'confirmed' then 'pending' when 'ready' then 'ready'
           when 'out_for_delivery' then 'out_for_delivery' when 'returned' then 'returned'
           when 'declined' then 'cancelled' when 'expired' then 'cancelled' when 'cancelled' then 'cancelled'
           else 'delivered' end, 15000, 24,
         case when status in ('out_for_delivery','delivered','completed','disputed','refunded','returned') then created_at + interval '5 hours' end,
         delivered_at, created_at from seller_orders;
insert into order_status_events (id, seller_order_id, from_status, to_status, actor_type, occurred_at)
  select pg_temp.id(o.created_at), o.id, e.f, e.t, e.who, o.created_at + e.after from seller_orders o
  join (values (null, 'placed', 'buyer', interval '0', 0), ('placed', 'confirmed', 'seller', interval '10 minutes', 1),
    ('confirmed', 'ready', 'seller', interval '3 hours', 2), ('ready', 'out_for_delivery', 'seller', interval '5 hours', 3),
    ('out_for_delivery', 'delivered', 'seller', interval '1 day', 4), ('delivered', 'completed', 'system', interval '4 days', 5)
  ) e(f, t, who, after, at) on e.at <= case o.status when 'placed' then 0 when 'confirmed' then 1 when 'ready' then 2
     when 'out_for_delivery' then 3 when 'delivered' then 4 when 'completed' then 5 when 'disputed' then 4
     when 'refunded' then 4 when 'returned' then 3 when 'cancelled' then 1 else 0 end;
insert into order_status_events (id, seller_order_id, from_status, to_status, actor_type, reason, occurred_at)
  select pg_temp.id(created_at), id, case status when 'disputed' then 'delivered' when 'refunded' then 'disputed'
     when 'returned' then 'delivery_failed' when 'cancelled' then 'confirmed' else 'placed' end, status, 'system', 'Made up',
     created_at + interval '2 days' from seller_orders where status in ('disputed','refunded','returned','cancelled','declined','expired');
insert into payment_intents (id, order_id, seller_order_id, reference, amount_santim, status, method, settled_at, created_at)
  select pg_temp.id(created_at), order_id, id, 'made-up-' || id, total_santim,
         case when paid_at is not null then 'succeeded' when status in ('cancelled','declined','expired','returned') then 'cancelled' else 'pending' end,
         paid_method, paid_at, created_at from seller_orders;
insert into inventory_reservations (id, offer_id, order_item_id, quantity, status, expires_at, created_at)
  select pg_temp.id(o.created_at), i.offer_id, i.id, i.quantity, 'held', now() + interval '10 days', o.created_at
  from seller_orders o join order_items i on i.seller_order_id = o.id
  where o.status in ('placed','confirmed','ready','out_for_delivery');
update inventory v set reserved = r.many, on_hand = on_hand + r.many
  from (select offer_id, sum(quantity) many from inventory_reservations group by offer_id) r where r.offer_id = v.offer_id;
insert into dispute_cases (id, seller_order_id, opened_by_user_id, problem_type, description, status, decision, decision_reason,
    decision_due_at, resolved_at, stage, wish, way, amount_santim, settled_by, settled_at, done_by, staff_why, staff_since, created_at)
  select pg_temp.id(p.made), p.id, p.buyer, 'damaged', 'Made up', case when p.status = 'disputed' then 'open' else 'resolved' end,
         case when p.status = 'refunded' then 'seller_refunded' end, case when p.status = 'refunded' then 'Made up' end,
         p.made + interval '4 days', case when p.status = 'refunded' then p.made + interval '3 days' end,
         case when p.status = 'disputed' then 'staff' else 'done' end, 'all_back', case when p.status = 'refunded' then 'all_back' end, null,
         case when p.status = 'refunded' then 'staff' end, case when p.status = 'refunded' then p.made + interval '2 days' end,
         case when p.status = 'refunded' then 'staff' end, 'disagrees', p.made + interval '2 days', p.made + interval '1 day'
  from t_parts p where p.status in ('disputed', 'refunded');
insert into dispute_items (case_id, order_item_id, quantity)
  select distinct on (c.id) c.id, i.id, 1 from dispute_cases c join order_items i on i.seller_order_id = c.seller_order_id;
insert into reviews (id, order_item_id, buyer_user_id, product_id, seller_id, product_rating, seller_rating, body, created_at)
  select pg_temp.id(p.made), i.id, p.buyer, i.product_id, p.shop_id, 3 + p.n %% 3, 3 + p.n %% 3, 'Made up', p.made + interval '5 days'
  from t_parts p join lateral (select * from t_items t where t.part_id = p.id limit 1) i on true
  where p.status = 'completed' and p.n %% 7 = 0;
insert into rating_summaries (subject_type, subject_id, review_count, rating_sum, count_3, count_4, count_5)
  select kind, id, count(*), sum(r), count(*) filter (where r = 3), count(*) filter (where r = 4), count(*) filter (where r = 5)
  from (select 'product' kind, product_id id, product_rating r from reviews union all select 'seller', seller_id, seller_rating from reviews) x
  group by kind, id;
"""

# Each completed sale owes its fee; the bills of all months but the last one are there, those of the
# month before the last are sent and mostly unpaid.
MONEY = """
create temp table t_accounts as select id seller_id, pg_temp.id(made) id, made from t_shops;
insert into ledger_accounts (id, code, kind, name, seller_id, created_at)
  select id, 'seller_receivable:' || seller_id, 'asset', 'Fees receivable from seller', seller_id, made from t_accounts;
insert into ledger_accounts (id, code, kind, name) values
  (pg_temp.id(now()), 'commission_income', 'income', 'Commission income'),
  (pg_temp.id(now()), 'markx_own_account', 'asset', 'MarkX own account') on conflict do nothing;
create temp table t_fees as
  select o.id part_id, o.seller_id, o.completed_at, o.items_total_santim goods, o.commission_santim fee,
         pg_temp.id(o.completed_at) id, pg_temp.id(o.completed_at) txn, c.code,
         date_trunc('month', o.completed_at at time zone 'Africa/Addis_Ababa')::date as of_month
  from seller_orders o join orders c on c.id = o.order_id where o.status = 'completed';
analyze t_fees;
insert into ledger_transactions (id, idempotency_key, kind, reference_type, reference_id, description, created_at)
  select txn, 'fee:' || part_id, 'fee_charge', 'seller_order', part_id, 'Fee on ' || code, completed_at from t_fees;
insert into ledger_entries (id, transaction_id, account_id, direction, amount_santim, created_at)
  select pg_temp.id(completed_at), txn, a.id, 'debit', fee, completed_at from t_fees join t_accounts a using (seller_id) union all
  select pg_temp.id(completed_at), txn, (select id from ledger_accounts where code = 'commission_income'), 'credit', fee, completed_at from t_fees;
insert into fee_charges (id, seller_order_id, item_value_santim, amount_santim, cap_applied, ledger_transaction_id, created_at)
  select id, part_id, goods, fee, goods * 3 / 100 > 150000, txn, completed_at from t_fees;
create temp table t_bills as
  select seller_id, of_month, sum(goods)::bigint sales, sum(fee)::bigint fees, row_number() over (order by of_month, seller_id) b,
         (of_month + interval '1 month 2 days')::timestamptz sent
  from t_fees where of_month < date_trunc('month', now() at time zone 'Africa/Addis_Ababa') - interval '1 month' group by seller_id, of_month;
alter table t_bills add id uuid, add paid boolean, add txn uuid;
update t_bills set id = pg_temp.id(sent), txn = pg_temp.id(sent + interval '9 days'),
  paid = of_month < (select max(of_month) from t_bills) or b %% 3 = 0;
insert into seller_bills (id, seller_id, month, status, sales_santim, fees_santim, reversals_santim, credit_santim, total_santim,
    came_santim, sent_at, due_at, paid_at, paid_method, paid_reference, payment_ledger_transaction_id, number, created_at)
  select id, seller_id, of_month, case when paid then 'paid' else 'sent' end, sales, fees, 0, 0, fees, case when paid then fees else 0 end,
         sent, sent + interval '14 days', case when paid then sent + interval '9 days' end, case when paid then 'telebirr' end,
         case when paid then 'made-up-' || b end, case when paid then txn end, (200000 + b)::text, sent from t_bills;
insert into seller_bill_lines (id, bill_id, kind, fee_charge_id, seller_order_id, happened_at, item_value_santim, amount_santim, created_at)
  select pg_temp.id(b.sent), b.id, 'fee', f.id, f.part_id, f.completed_at, f.goods, f.fee, b.sent
  from t_fees f join t_bills b using (seller_id, of_month);
insert into ledger_transactions (id, idempotency_key, kind, reference_type, reference_id, description, created_at)
  select txn, 'bill_payment:' || id, 'bill_payment', 'seller_bill', id, 'Bill paid', sent + interval '9 days' from t_bills where paid;
insert into ledger_entries (id, transaction_id, account_id, direction, amount_santim, created_at)
  select pg_temp.id(sent), txn, (select id from ledger_accounts where code = 'markx_own_account'), 'debit', fees, sent + interval '9 days' from t_bills where paid union all
  select pg_temp.id(sent), txn, a.id, 'credit', fees, sent + interval '9 days' from t_bills b join t_accounts a using (seller_id) where paid;
insert into seller_bill_payments (id, bill_id, method, reference, paid_on, amount_santim, for_bill_santim, ledger_transaction_id, created_at)
  select pg_temp.id(sent), id, 'telebirr', 'made-up-' || b, (sent + interval '8 days')::date, fees, fees, txn, sent + interval '9 days' from t_bills where paid;
"""

BESIDE = """
insert into data_requests (id, user_id, kind, note, status, resolved_at, created_at)
  select pg_temp.id(now() - n * interval '1 hour'), id, 'export', 'Made up', case when n %% 2 = 0 then 'open' else 'done' end,
         case when n %% 2 = 1 then now() end, now() - n * interval '1 hour' from t_users where n <= 600;
insert into reports (id, target_type, target_id, reporter_user_id, reason, status, resolved_at, resolution_note, created_at)
  select pg_temp.id(now() - n * interval '1 hour'), 'product', id, (select id from t_users where n = 1), 'other',
         case when n %% 3 = 0 then 'open' else 'dismissed' end, case when n %% 3 <> 0 then now() end, case when n %% 3 <> 0 then 'Made up' end,
         now() - n * interval '1 hour' from t_products where n <= 900;
insert into product_questions (id, product_id, seller_id, asker_user_id, body, idempotency_key, answer, answered_at, created_at)
  select pg_temp.id(made), id, shop_id, (select id from t_users where n = 2), 'Is it there?', 'made-up-' || n, case when n %% 4 > 0 then 'Yes' end,
         case when n %% 4 > 0 then made + interval '1 hour' end, made from t_products where n %% 40 = 0 and shop_id is not null;
insert into search_queries (id, query, normalized, script, result_count, created_at)
  select pg_temp.id(now() - n * interval '1 minute'), 'phone ' || n %% 500, 'phone ' || n %% 500, 'latin', case when n %% 9 = 0 then 0 else 12 end,
         now() - n * interval '1 minute' from generate_series(1::bigint, %(orders)s) n;
insert into audit_log (id, occurred_at, actor_type, action, target_type, target_id, after)
  select pg_temp.id(created_at), created_at, 'user', 'order.place', 'order', id::text, '{{}}' from orders;
insert into notifications (id, user_id, channel, template, params, created_at)
  select pg_temp.id(p.made), p.buyer, 'in_app', 'order.confirmed', jsonb_build_object('order_id', p.order_id, 'order_code', 'MX-346799'), p.made from t_parts p;
set session_replication_role = origin;
"""


def _psql(statements: str) -> None:
    done = subprocess.run(  # noqa: S603
        ["psql", "-v", "ON_ERROR_STOP=1", "-q", "-d", NAME, "-f", "-"],  # noqa: S607
        input=statements, text=True, capture_output=True, check=False,
        env={**os.environ, **_connection()},
    )  # fmt: skip
    if done.returncode:
        raise SystemExit(done.stderr[-3000:])


def _empty_database() -> None:
    env = {**os.environ, **_connection()}
    subprocess.run(  # noqa: S603
        ["psql", "-q", "-d", "postgres", "-c", f"drop database if exists {NAME} with (force)"],  # noqa: S607
        env=env, check=True,
    )  # fmt: skip
    subprocess.run(  # noqa: S603
        [str(API.parents[1] / "infra/postgres/bootstrap.sh"), NAME],
        env=env, check=True, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    from alembic import command
    from alembic.config import Config

    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "migrations"))
    command.upgrade(config, "head")


def _quoted(value: object) -> str:
    return str(value) if isinstance(value, int) else "'" + str(value).replace("'", "''") + "'"


def _rows(shops: int, products: int, orders: int) -> str:
    from tests import market

    goods = ", ".join(
        "("
        + ", ".join(map(_quoted, (g.category, g.name_en, g.name_am, g.brand, g.price_birr)))
        + ")"
        for g in market.goods()
    )
    sizes = {
        "shops": shops,
        "products": products,
        "orders": orders,
        "users": max(orders // 7, shops),
    }
    # `%%` and `%(…)s` as where a driver fills them in; the goods come last, as they are.
    filled = "\n".join((PEOPLE, GOODS, ORDERS, MONEY, BESIDE)) % sizes
    return HELPERS + filled.replace("{goods}", goods).replace("'{{}}'", "'{}'")


def _entries(part: tuple[int, int]) -> int:
    """One process's share of the search entries."""
    from sqlalchemy import text

    from markx import registry  # noqa: F401
    from markx.core.db import session_scope
    from markx.search import service as search

    number, of = part
    with session_scope() as db:
        ids = list(
            db.scalars(
                text("select id from products where status = 'approved' order by id")
            )
        )[number::of]  # fmt: skip
    for at in range(0, len(ids), 200):
        with session_scope() as db:
            for one in ids[at : at + 200]:
                search.rebuild_document(db, one)
    return len(ids)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m play.many", description=__doc__)
    parser.add_argument("--tenth", action="store_true", help="a tenth of everything")
    small = parser.parse_args().tenth
    sizes = (100, 10_000, 20_000) if small else (1_000, 100_000, 200_000)

    def say(what: str, since: float) -> float:
        now = time.monotonic()
        sys.stdout.write(f"{now - since:7.1f} s  {what}\n")
        sys.stdout.flush()
        return now

    at = time.monotonic()
    _empty_database()
    at = say("the empty database", at)
    _psql(_rows(*sizes))
    at = say("{:,} shops, {:,} products, {:,} orders and their bills".format(*sizes), at)
    _psql("vacuum analyze")
    at = say("looked over once by the database", at)
    workers = os.cpu_count() or 1
    with ProcessPoolExecutor(workers) as pool:
        many = sum(pool.map(_entries, [(n, workers) for n in range(workers)]))
    at = say(f"{many:,} search entries, by {workers} processes", at)
    _psql("vacuum analyze")
    say("looked over again", at)
    sys.stdout.write(f"MARKX_DATABASE_URL={url('markx_app')}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
