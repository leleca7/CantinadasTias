@echo off
cd /d "%~dp0"
where node >nul 2>nul
if errorlevel 1 (
 echo Instale Node.js LTS em https://nodejs.org e tente novamente.
 pause
 exit /b 1
)
echo Vinculando ao projeto Cantina das Tias na Vercel...
call npx --yes vercel link --yes --scope blinkojobs --project cantina-das-tias
if errorlevel 1 goto falha
echo Publicando a demonstracao academica...
call npx --yes vercel deploy --prod --yes --scope blinkojobs
if errorlevel 1 goto falha
echo Publicacao enviada. Confira a URL e o status READY na Vercel.
pause
exit /b 0
:falha
echo Nao foi possivel publicar. Confira o erro acima.
pause
exit /b 1
