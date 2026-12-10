@echo off
rem Launch the Chaco web server detached from the agent shell so it survives
rem tool-session restarts.
cd /d "%~dp0\..\.."
set "CHACO_FRONTEND_DIST=%CD%\chat\dist"
set "CHACO_SERVER_PORT=7000"
python -m server.desktop_entry >> server\scripts\generated\master_web.log 2>&1
