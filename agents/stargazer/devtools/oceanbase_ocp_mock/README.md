# OceanBase OCP mock

Local HTTP stand-in for OCP `/api/v2` monitor endpoints.

```bash
cd agents/stargazer
uv run python -m devtools.oceanbase_ocp_mock --host 0.0.0.0 --port 18080
```

Default credentials: `admin` / `Admin@ocp`.
The collector talks to `http://<host>:18080`.
