-- Executar somente em banco isolado de preview para homologação.
BEGIN;
ALTER TABLE cantina_app.reviews ADD COLUMN IF NOT EXISTS quality integer CHECK(quality BETWEEN 1 AND 5);
ALTER TABLE cantina_app.reviews ADD COLUMN IF NOT EXISTS prices integer CHECK(prices BETWEEN 1 AND 5);
ALTER TABLE cantina_app.reviews ADD COLUMN IF NOT EXISTS speed integer CHECK(speed BETWEEN 1 AND 5);
ALTER TABLE cantina_app.reviews ADD COLUMN IF NOT EXISTS hygiene integer CHECK(hygiene BETWEEN 1 AND 5);
ALTER TABLE cantina_app.reviews ADD COLUMN IF NOT EXISTS return_intent text CHECK(return_intent IN ('sim','talvez','nao'));
COMMIT;
