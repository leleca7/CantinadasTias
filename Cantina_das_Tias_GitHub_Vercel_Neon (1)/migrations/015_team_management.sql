-- Acesso gerencial explícito. Usuários comuns não podem promovê-lo.
BEGIN;
ALTER TABLE cantina_app.accounts ADD COLUMN IF NOT EXISTS can_manage_staff boolean NOT NULL DEFAULT false;
ALTER TABLE cantina_app.accounts DROP CONSTRAINT IF EXISTS accounts_manager_staff_check;
ALTER TABLE cantina_app.accounts ADD CONSTRAINT accounts_manager_staff_check CHECK (NOT can_manage_staff OR role='staff');
COMMIT;
