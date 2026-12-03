# Timings and surprises

Every timing and every surprise goes here, newest milestone last. Machine: MacBook Pro M1 Pro, 32 GB, Docker
Desktop 4.42 with 10 CPUs and 16 GB.

## M0. Repo and environment (Thursday 3 December 2026)

### Timings

| What | Time | Notes |
| --- | --- | --- |
| `scripts/bootstrap.sh`, both clones | about 5 s | home fibre |
| Forecast stack, first start | 76 s | builds two images, downloads Timestral-209M; upstream warns of up to 20 minutes |
| Agentic Data Stack, first start | 170 s | pulls 14 images |
| Langfuse answering after start | 9 s | |
| LibreChat answering after start | under 5 s | |
| `scripts/up.sh`, cold, end to end | 4 min 15 s | 20:57:28 to 21:01:43 |
| `scripts/up.sh` from a scratch clone, images cached | 84 s | the M0 done-test: empty volumes, weights downloaded again; forecast 43 s, stack 23 s, Langfuse 15 s |
| `scripts/up.sh` in this repo, images cached, empty volumes | 68 s | forecast 33 s, stack 23 s, Langfuse 11 s |

M0 done-test, 21:03 to 21:05: both stacks torn down with their volumes, the repo cloned to an empty folder,
`./scripts/up.sh` then `./scripts/check.sh` there. All seven checks passed. A restart that keeps the volumes was
not timed.

Memory in use with both stacks idle: about 6.2 GiB of 15.6 GiB. The largest are Langfuse web (1.7 GiB), the
Timestral model service (1.1 GiB), the Langfuse worker (0.9 GiB) and the forecast ClickHouse (0.7 GiB). The old
7.7 GiB limit would have left almost nothing for forecasting.

### Surprises

1. **Ports.** HANDOFF 4.2 says the two stacks do not clash with each other, which holds. But 3000, 8000 and 9090
   are common defaults: on this laptop a Grafana, an API server and a Prometheus from another project held all
   three. Check for port holders before `up.sh` on any new machine.
2. **Docker memory.** The Docker VM had 7.7 GiB. After moving the slider and pressing "Apply & restart" the engine
   still reported 7.7 GiB; the new limit applied only after Docker Desktop was quit and started again.
   `docker desktop restart` stopped Docker and then hung without starting it. `docker info` now reports 15.6 GiB.
3. **Four services publish on all interfaces, not two.** HANDOFF 4.2 names Langfuse (3000) and MinIO (9090).
   LibreChat (3080) and the admin panel (3081) do the same. `compose/stack.override.yml` rebinds all four. Compose
   appends `ports` lists when merging, so the override needs `ports: !override`.
4. **A shell `OPENAI_API_KEY` leaks into the stack.** `librechat-compose.yml` passes `${OPENAI_API_KEY:-}` to the
   `rag_api` container, and Compose prefers shell variables to the project's `.env`. With the key set in the
   shell, the real key went into a third-party `:latest` image. `scripts/lib.sh` unsets every name the stack's
   `.env` defines before calling Compose.
5. **`prepare-demo.sh` is not needed.** Its prompts cover only OpenAI, Anthropic and Google keys and the choice
   of local or remote Langfuse. `generate-env.sh` runs unattended and writes everything the stack needs,
   including `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`.
6. **Default login is `admin@admin.com` / `password`.** `up.sh` sets a random password instead; it is in
   `vendor/agentic-data-stack/.env` as `LANGFUSE_INIT_USER_PASSWORD`.
7. **The forecast repo defaults to TimesFM**, whose weights are non-commercial. A bare `docker compose up` there
   downloads and serves it. `scripts/lib.sh` always sets `TIMESERIES_MODEL` and refuses anything but Timestral.
8. **Six stack images have floating tags**: `librechat:latest`, `librechat-rag-api-dev-lite:latest`,
   `librechat-admin-panel:latest`, `mcp/clickhouse`, `cgr.dev/chainguard/minio` and `langfuse:4`. A pull on
   Saturday can bring different code from today's. Do not pull at the venue; the digests pulled today are below.
9. **Default `python3` on this Mac is 3.15.** The project is pinned to 3.12, which is also what the forecast
   repo's image uses.
10. **A regenerated `.env` breaks the stack against old volumes.** The databases keep the passwords they were
    first started with. If `vendor/` is deleted and bootstrapped again, run `./scripts/down.sh --volumes` first.
11. **The stack has a one-shot container** (`librechat-user-init`), which exits when done. `up.sh` therefore
    starts the stack without `--wait` and polls Langfuse and LibreChat over HTTP. Whether `--wait` would in fact
    fail on it was not tried.

### Image digests pulled

| Image | Digest pulled 3 December |
| --- | --- |
| `cgr.dev/chainguard/minio` | `sha256:33c0bd052ced5ed23feb802e08c43dc241129ceeccec4182be87fdfb7cccfcf7` |
| `clickhouse/clickhouse-server:26.3.62.3` | `sha256:de3e47c64078aa196dae2349e048fc98ba81947f651f5c20e06e46baea8ae40a` |
| `docker.langfuse.com/langfuse/langfuse-worker:4` | `sha256:2d591b0cc903e80f2f874f416d2b4e4829759f0dbfcd5a41a8af14f03f9eb029` |
| `docker.langfuse.com/langfuse/langfuse:4` | `sha256:2618328d9196736b8e368e9725331e26266b0c3b9582d8955b50ee6aaa5ca5a1` |
| `docker:27-cli` | `sha256:851f91d241214e7c6db86513b270d58776379aacc5eb9c4a87e5b47115e3065c` |
| `getmeili/meilisearch:v1.12.3` | `sha256:4acfcbbb9e089aa1aac838cfda3fba7f07aaaef044c23da8acbe0ab741400dac` |
| `ghcr.io/clickhouse/librechat-admin-panel:latest` | `sha256:a395465d1daa3c11495810a8c224df86675985d50de42e98e36eeedbd8aecb94` |
| `ghcr.io/danny-avila/librechat-rag-api-dev-lite:latest` | `sha256:31944d50e1e4dc5ad8ff38efcfadc022bac8e3dbd108c802db646a534f5236e9` |
| `ghcr.io/danny-avila/librechat:latest` | `sha256:c5db3331b845e1f289f8d04c0c77936c4bbe372f76730a804abc1c37e44d23a9` |
| `mcp/clickhouse` | `sha256:51bcd33e17adede7cf6de666a50e9b1275d53fbe0f4ad0cfd7bd35678a5b8c3f` |
| `mongo:8.0.17` | `sha256:9814652e33f0cf8b9fddea8b46dfc9d8e19b130dcfdd7b510ca58bb0d40c8b71` |
| `pgvector/pgvector:0.8.0-pg15-trixie` | `sha256:8809cfffff0082cf260c9ac752f1dd1afc77f6f0a55c4e6411321e78efc3d9a5` |
| `postgres:17` | `sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9` |
| `redis:7` | `sha256:6b645a37f49b0546582468706b32e71a8b7fbb5ba4583d0f9e27a8004716b738` |

The two forecast images are built locally from the pinned commit. Timestral weights are pinned by the forecast
repo to Hugging Face revision `9874d252ab0aae16f7f7c999f98f98d6ad7d8365`.
