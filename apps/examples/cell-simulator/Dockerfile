# Cell simulator (demo): Python standard library only, non-root.
FROM python:3.12-slim AS build
WORKDIR /build
COPY src/ ./src/
RUN python -m compileall -q src

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src PORT=8080
WORKDIR /app
COPY --from=build /build/src ./src
USER 10001
EXPOSE 8080
CMD ["python", "-m", "cell_simulator"]
