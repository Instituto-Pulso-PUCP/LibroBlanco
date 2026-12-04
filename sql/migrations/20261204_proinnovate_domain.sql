-- Dominio del dataset PROINNÓVATE (scripts/datasets/proinnovate.py, lb_domains.DOMAINS).
--
-- Aplicar una vez sobre la base existente:
--     psql "$LB_DSN" -f sql/migrations/20261204_proinnovate_domain.sql
--
-- Solo agrega un valor al enum: no toca filas ni corridas existentes, y es
-- idempotente (IF NOT EXISTS). ADD VALUE no puede ir dentro de una
-- transaccion junto con un uso del valor nuevo; por eso va solo.

ALTER TYPE libroblanco.lb_domain ADD VALUE IF NOT EXISTS 'proinnovate_projects';
