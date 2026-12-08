@echo off
setlocal
cd /d "%~dp0"
where git >nul 2>nul || (echo Instale Git para Windows: https://git-scm.com/download/win & pause & exit /b 1)
where gh >nul 2>nul || (echo Instale GitHub CLI: https://cli.github.com/ & pause & exit /b 1)
where node >nul 2>nul || (echo Instale Node.js LTS: https://nodejs.org/ & pause & exit /b 1)
gh auth status --hostname github.com >nul 2>nul
if errorlevel 1 gh auth login --hostname github.com --git-protocol https --web
if errorlevel 1 goto falha
set "GHUSER="
for /f "delims=" %%U in ('gh api user --jq .login') do set "GHUSER=%%U"
if /i not "%GHUSER%"=="leleca7" (
 echo Conta GitHub incorreta. Entre em leleca7 antes de continuar.
 pause
 exit /b 1
)
gh auth setup-git
if errorlevel 1 goto falha
if exist .git goto validar
rem Nao sobrescreve um repositorio preexistente.
gh repo view leleca7/cantina-das-tias >nul 2>nul
if not errorlevel 1 (
 echo O repositorio cantina-das-tias ja existe. Nao vou sobrescrever arquivos.
 echo Utilize uma copia local desse repositorio ou PUBLICAR_WINDOWS.bat.
 pause
 exit /b 1
)
git init -b main
if errorlevel 1 goto falha
git add .gitignore api public requirements.txt vercel.json NEON_SETUP.sql LEIA-ME.txt PUBLICAR_WINDOWS.bat PUBLICAR_GITHUB_VERCEL.bat
if errorlevel 1 goto falha
git -c user.name=leleca7 -c user.email=238570169+leleca7@users.noreply.github.com commit -m "Prototipo academico Cantina das Tias"
if errorlevel 1 goto falha
gh repo create leleca7/cantina-das-tias --private --source=. --remote=origin --push
if errorlevel 1 goto falha
goto publicar
:validar
set "REMOTE="
for /f "delims=" %%R in ('git remote get-url origin') do set "REMOTE=%%R"
if /i not "%REMOTE%"=="https://github.com/leleca7/cantina-das-tias.git" (
 if /i not "%REMOTE%"=="https://github.com/leleca7/cantina-das-tias" (
  echo Repositorio local nao corresponde ao projeto. Operacao interrompida.
  pause
  exit /b 1
 )
)
git push -u origin main
if errorlevel 1 goto falha
:publicar
call npx --yes vercel link --yes --scope blinkojobs --project cantina-das-tias
if errorlevel 1 goto falha
call npx --yes vercel git connect --scope blinkojobs
if errorlevel 1 (
 echo Vinculo Git nao concluido. Confira a permissao do repositorio no painel da Vercel.
 echo O codigo foi enviado ao GitHub. Tentando publicar a copia local...
)
call npx --yes vercel deploy --prod --yes --scope blinkojobs
if errorlevel 1 goto falha
echo Confira a URL e o status READY no painel Vercel. Teste antes de divulgar.
pause
exit /b 0
:falha
echo Operacao interrompida. Confira a mensagem acima. Nenhum repositorio foi excluido.
pause
exit /b 1
