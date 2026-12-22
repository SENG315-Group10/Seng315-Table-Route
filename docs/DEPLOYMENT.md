# Deployment runbook

## Current status

- Local Python and browser verification: run the checks in [TESTING.md](TESTING.md) to generate results in artifacts/.
- See [verification](TESTING.md) for the Docker checks. Running the container workflow writes `artifacts/docker-results.json` and temporarily restarts services.
- GitHub repository: https://github.com/SENG315-Group10/Seng315-Table-Route
- Public application URL: https://table-route-group10-web.onrender.com
- Readiness check: https://table-route-group10-web.onrender.com/health/ready

## Data storage: PostgreSQL, one schema per service

All three data-owning services use PostgreSQL through `DATABASE_URL`. Each service creates and uses only its own schema: `restaurant_service`, `order_service` and `delivery_service`. A service's connections set `search_path` to its schema, so unqualified table names resolve inside that schema. The shared database role does not enforce isolation between schemas. Services exchange data only through HTTP. The gateway has no database.

Tables are created automatically on first start. Locally and in Docker, PostgreSQL runs as the `postgres` service in compose.yaml.

## Render: free plan

The supplied render.yaml uses only Render's **free** plan: four web services, one for the gateway and one for each backend. The Blueprint does not create a database. The three backends connect to an existing PostgreSQL database through `DATABASE_URL`, because a workspace can hold only one free Render Postgres database. Each service still has its own start command, build filter and deployment, so a single service can be redeployed without touching the others.

Free-plan limits from [Render's documentation](https://render.com/docs/free):

- A free web service sleeps after 15 minutes without inbound traffic. Waking takes about a minute.
- Free web services cannot receive private network traffic, so the services call each other over HTTPS at their `onrender.com` addresses. The backend APIs reject every request without the generated `SERVICE_TOKEN`, except `/health`.
- Free web services can reach the free database over the private network (`DATABASE_URL` is the internal connection string).
- A free Render Postgres database expires 30 days after creation, then is deleted after a 14-day grace period. One free database is allowed per workspace, with 1 GB of storage.
- The workspace gets 750 free instance hours per month. Sleeping services do not use hours. Four continuously running web services would need 960 hours for ten days. Allow idle sleep and check the workspace's remaining hours before the demo.
- Free services have no shell. The administrator accounts are therefore created at startup from environment variables (see below).

The gateway sets `KEEP_WARM_SECONDS=600`: while the gateway is awake, it calls each backend's `/health` every 10 minutes, so all three wake together with the gateway and stay awake. When nobody uses the site, the gateway sleeps and the backends follow 15 minutes later.

Steps:

1. Check that main contains every service contribution and render.yaml.
2. Connect that repository to the intended Render workspace.
3. Choose **New → Blueprint** and select the repository and main branch.
4. Render asks for `DATABASE_URL` on each of the three backends. Enter the connection string of the same existing PostgreSQL database for all three. It also asks for `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `PLATFORM_USERNAME` and `PLATFORM_PASSWORD` for the Order service. Enter your own values; do not commit them. The restaurant owner account is assigned to `ADMIN_RESTAURANT` (r1).
5. Apply. Wait for all four services to finish deploying.
6. In Render, copy the public HTTPS origin of each backend directly from its dashboard. In the shared environment group `table-route-group10-shared`, add `RESTAURANT_URL`, `ORDER_URL` and `DELIVERY_URL` using the matching origins. Omit paths and trailing slashes. Verify all three belong to your workspace before saving. Redeploy all four services with the updated group. During initial setup, /health can succeed while /health/ready is still unavailable.
7. Open the public URL of table-route-group10-web. If a page reports a service as unavailable right after waking, wait a minute and reload.
8. Run `python tools/smoke_live.py https://ACTUAL-GATEWAY-URL`.
9. Sign in with the configured owner account, and verify checkout in a separate customer session.
10. Record the public URL under Current status.

Before a live demonstration, open the site a few minutes early so every service is awake.

### Optional demo accounts

For eight owners, set ADMIN_USERNAME to `ember` for r1 and choose a private ADMIN_PASSWORD. Set separate platform credentials. In the **Order service only**, add `DEMO_ACCOUNTS_JSON` as a private environment variable for the other seven owners and a sample customer. Use a JSON object mapping each restaurant ID (r2 to r8) and `customer` to a two-element array of username and password. Set it before opening the public site to visitors. A platform administrator can also assign owners through the UI.

Startup creates missing accounts in one transaction and leaves existing passwords intact. A username assigned to another role or restaurant stops startup. After verifying the accounts, remove the optional seed variable. Never paste account credentials into the shared environment group, repository or logs.

An administrator can also be created from a computer with access to the database: set `DATABASE_URL` to the database's external connection string and run `python -m services.order.accounts USERNAME --restaurant r1`.

## Existing Docker host

The same compose.yaml can run on a Docker-capable server. Its gateway binds to 127.0.0.1:8080. Place a TLS reverse proxy on that host in front of this address and point a domain at the host. Keep the three backend ports private. Keep the `postgres-data` volume across updates; set `POSTGRES_PASSWORD` in .env to replace the default local password.

Create secrets with `python tools/configure.py` on the host. Do not commit or distribute .env. Updating a single service:

```sh
docker compose up -d --build --no-deps restaurant
```

Inspect health with `docker compose ps`, the System screen, and the read-only smoke script.

## Configuration

| Variable | Meaning |
|---|---|
| SERVICE_TOKEN | Required internal credential; at least 24 characters |
| HOST | 127.0.0.1 locally; 0.0.0.0 in a container/hosting environment |
| PORT | Port of the current service |
| DATABASE_URL | Required PostgreSQL connection string; each service uses its own schema |
| DB_POOL_SIZE | Maximum database connections per service; default 5 |
| RESTAURANT_URL | Restaurant HTTP origin or host:port |
| ORDER_URL | Order HTTP origin or host:port |
| DELIVERY_URL | Delivery HTTP origin or host:port |
| HTTP_TIMEOUT | Downstream timeout in seconds; default 3 |
| ADMIN_USERNAME, ADMIN_PASSWORD, ADMIN_RESTAURANT | Order service: restaurant owner account created at startup if missing |
| PLATFORM_USERNAME, PLATFORM_PASSWORD | Order service: platform administrator created at startup if missing |
| DEMO_ACCOUNTS_JSON | Order only, optional private JSON mapping for extra demo accounts |
| KEEP_WARM_SECONDS | Gateway: interval for waking the backends on hosts that sleep idle services; 0 disables it |

The gateway uses a 15-second budget for proxied business calls and 1.5 seconds per health request. The browser timeout is 25 seconds. Cold-starting sleeping services is not part of this budget; wake the site before a demonstration.

## Access model

Registration grants customer access only. The Order database owns accounts, revocable sessions and order ownership. Use HTTPS and set COOKIE_SECURE=1 on the gateway when deploying behind a TLS proxy. The gateway also enables secure cookies on Render. Each installation has its own administrators. Do not upload local credentials or data directories. Use sample addresses until real fulfilment is connected.

## References

- [Blueprint YAML reference](https://render.com/docs/blueprint-spec)
- [Web service hosting](https://render.com/docs/web-services)
- [Render free instances](https://render.com/docs/free)
- [Render private network](https://render.com/docs/private-network)
- [PostgreSQL](https://www.postgresql.org/docs/16/)
- [Psycopg 3](https://www.psycopg.org/psycopg3/docs/)
- [Docker Compose](https://docs.docker.com/compose/)
