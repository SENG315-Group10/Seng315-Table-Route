# Table & Route

SENG315 Group 10 • Online food delivery platform

**Live application:** https://table-route-group10-web.onrender.com

| Member | Main responsibility |
| --- | --- |
| Mert Samet Kurtuluş | API Gateway and Order |
| Metin Mert Öztoprak | Restaurant and storefront |
| Kağan Karkı | Delivery and deployment |

Customers browse eight restaurants, place single-restaurant orders and track delivery. Owners manage menus and kitchen tickets. The platform administrator manages restaurants and owner access.

| Process | Responsibilities | PostgreSQL schema |
| --- | --- | --- |
| API Gateway | Browser UI, session cookies and HTTP routing | None |
| Order | Accounts, checkout, order history and retry coordination | `order_service` |
| Restaurant | Menus, pricing, stock and kitchen workflow | `restaurant_service` |
| Delivery | Courier assignment, pickup and delivery state | `delivery_service` |

The services exchange JSON over HTTP. The three backends use separate schemas on one PostgreSQL server with a shared database role. Schema ownership is an application convention. The gateway uses only the backend APIs.

## Run locally

Install Python 3.11+ and Docker with Compose v2. Run from the project root.

```sh
python tools/configure.py
docker compose up -d --build --wait
python tools/smoke_live.py http://127.0.0.1:8080
```

Open [the local gateway](http://127.0.0.1:8080). Register a customer in the UI. To create administrators, use the interactive commands below. Use fictional data.

```sh
docker compose exec order python -m services.order.accounts ember --restaurant r1
docker compose exec order python -m services.order.accounts platform --platform
```

Run `docker compose down` to stop the services and retain the database volume.

For local Python processes, run `python tools/configure.py`, then `docker compose up -d --wait postgres` and `python -m pip install -r requirements.txt`. Run `python run_local.py` or use `START.cmd` on Windows. Start only one gateway on port 8080. Set DATABASE_URL in the shell if you use a different database or password.

## Deployment and verification

Follow [Deployment](docs/DEPLOYMENT.md) to configure the three actual HTTPS service addresses after Render provisioning. Keep secrets out of Git. See [HTTP API](docs/API.md) and [Tests](docs/TESTING.md).
