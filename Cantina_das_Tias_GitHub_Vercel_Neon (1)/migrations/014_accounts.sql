-- Novas contas e sessões; pedidos antigos ficam sem associação automática.
BEGIN;
CREATE TABLE IF NOT EXISTS cantina_app.accounts(id text PRIMARY KEY,email text UNIQUE NOT NULL,name text NOT NULL,password_hash text NOT NULL,role text NOT NULL CHECK(role IN ('student','staff')),active boolean NOT NULL DEFAULT true,created text NOT NULL);
CREATE TABLE IF NOT EXISTS cantina_app.account_sessions(digest text PRIMARY KEY,account_id text NOT NULL REFERENCES cantina_app.accounts(id),expires bigint NOT NULL);
CREATE INDEX IF NOT EXISTS account_sessions_account_idx ON cantina_app.account_sessions(account_id);
CREATE INDEX IF NOT EXISTS account_sessions_expiry_idx ON cantina_app.account_sessions(expires);
CREATE TABLE IF NOT EXISTS cantina_app.account_resets(digest text PRIMARY KEY,account_id text NOT NULL REFERENCES cantina_app.accounts(id),expires bigint NOT NULL,used boolean NOT NULL DEFAULT false);
CREATE INDEX IF NOT EXISTS account_resets_account_idx ON cantina_app.account_resets(account_id);
ALTER TABLE cantina_app.orders ADD COLUMN IF NOT EXISTS account_id text REFERENCES cantina_app.accounts(id);
CREATE INDEX IF NOT EXISTS orders_account_idx ON cantina_app.orders(account_id,number);
CREATE TABLE IF NOT EXISTS cantina_app.security_config(id integer PRIMARY KEY CHECK(id=1),secret text NOT NULL);
INSERT INTO cantina_app.security_config(id,secret) VALUES(1,gen_random_uuid()::text||gen_random_uuid()::text) ON CONFLICT(id) DO NOTHING;
CREATE TABLE IF NOT EXISTS cantina_app.abuse_events(id text PRIMARY KEY,scope text NOT NULL,subject text NOT NULL,attempted_at bigint NOT NULL);
CREATE INDEX IF NOT EXISTS abuse_events_lookup_idx ON cantina_app.abuse_events(scope,subject,attempted_at);
CREATE INDEX IF NOT EXISTS abuse_events_expiry_idx ON cantina_app.abuse_events(attempted_at);
REVOKE ALL ON cantina_app.accounts,cantina_app.account_sessions,cantina_app.account_resets,cantina_app.security_config,cantina_app.abuse_events FROM PUBLIC;
COMMIT;
