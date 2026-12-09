-- Acesso gerencial explícito. Usuários comuns não podem promovê-lo.
BEGIN;
ALTER TABLE cantina_app.accounts ADD COLUMN IF NOT EXISTS can_manage_staff boolean NOT NULL DEFAULT false CHECK (NOT can_manage_staff OR role='staff');
COMMIT;
