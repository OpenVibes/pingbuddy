FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PINGBUDDY_DATA=/data
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY pingbuddy_server ./pingbuddy_server
COPY tests ./tests
RUN pip install --no-cache-dir '.[test]' && useradd --uid 1000 --create-home pingbuddy && mkdir -p /data && chown pingbuddy /data
USER pingbuddy
EXPOSE 8750
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health'%os.environ.get('PINGBUDDY_PORT','8750'))"
CMD ["pingbuddy","serve"]
