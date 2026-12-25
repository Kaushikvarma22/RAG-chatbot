@echo off
rem Starts the app. Press Ctrl+C to stop it.
cd /d "%~dp0"
"%USERPROFILE%\.venvs\rag-chatbot\Scripts\python.exe" -m uvicorn app.main:app --reload
