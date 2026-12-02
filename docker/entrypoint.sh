#!/bin/sh
# Start Xvfb (headless display for Wine), then the web service.
set -e

Xvfb :99 -screen 0 1024x768x16 -nolisten tcp &
sleep 1
export DISPLAY=:99

exec uvicorn app.main:app --host 0.0.0.0 --port 8000
