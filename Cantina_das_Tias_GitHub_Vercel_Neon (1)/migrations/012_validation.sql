-- Executar SOMENTE no banco de preview antes da validação. Não executar automaticamente na produção.
BEGIN;
ALTER TABLE cantina_app.orders ADD COLUMN IF NOT EXISTS payment_confirmed boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS cantina_app.reviews(id text PRIMARY KEY,order_id text UNIQUE REFERENCES cantina_app.orders(id),source text NOT NULL CHECK(source IN ('espontanea','pos-pedido')),rating integer NOT NULL CHECK(rating BETWEEN 1 AND 5),comment text NOT NULL CHECK(char_length(comment)<=500),created text NOT NULL,is_test boolean NOT NULL DEFAULT true);
CREATE TABLE IF NOT EXISTS cantina_app.login_attempts(id text PRIMARY KEY,attempted_at bigint NOT NULL);
REVOKE ALL ON cantina_app.reviews,cantina_app.login_attempts FROM PUBLIC;
COMMIT;
