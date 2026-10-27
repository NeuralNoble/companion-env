# companion-env for a training or eval cluster: the env server with headless Chromium for the web apps.
# Not built or tested yet (no Docker on the development machine).
#
#   docker build -t companion-env .
#   docker run --rm -p 8100:8100 -e COMPANION_CHROME_WORKERS=8 companion-env
#   docker run --rm companion-env python -m pytest -q        # check the image
#
# The Playwright image ships Chromium and its system libraries; chrome.py falls back to that Chromium when
# Google Chrome isn't installed. The web apps come prebuilt in companion_env/ui/web/dist, so no Node is needed.
FROM mcr.microsoft.com/playwright/python:v1.49.0-noble

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY companion_env ./companion_env
COPY companion_env_verifiers ./companion_env_verifiers
COPY tasks ./tasks
COPY tests ./tests
RUN pip install --no-cache-dir -e ".[llm,gym,dev,verifiers]"

ENV COMPANION_CHROME_WORKERS=4 PYTHONUNBUFFERED=1
EXPOSE 8100
CMD ["python", "-m", "companion_env.server", "--host", "0.0.0.0", "--port", "8100", "--tasks", "tasks"]
