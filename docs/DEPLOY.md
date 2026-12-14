# Host Venue Ops

Use a cloud Linux VM you already have permission to operate. The VM needs Docker Engine, the Compose plugin, and a DNS name that points to it. The demo hosts fictional runbooks only.

1. Copy the project folder to the VM. Keep any optional API key in a runtime environment file outside Git. The Compose defaults are sufficient for the keyless demo.
2. Start the stack and verify it from the VM.

```bash
docker compose up --build -d
docker compose ps
curl -fsS http://127.0.0.1:8511/health
docker compose exec api python -m pytest -v
```

3. On the VM, use your HTTPS reverse proxy to forward your public DNS name to `127.0.0.1:8511`. For Caddy, put the following in your site's config with the actual hostname and reload Caddy. Allow network access to 80/443 for HTTPS and limit SSH to authorized administrators.

```caddyfile
venue-ops.example.com {
    reverse_proxy 127.0.0.1:8511
}
```

4. Keep Redis and Jaeger private. For the exact Jaeger trace from your laptop, use an SSH tunnel:

```bash
ssh -N -L 16686:127.0.0.1:16686 YOUR_USER@YOUR_VM
```

5. From your laptop, verify the public app and health URL. Make a fresh request and a paraphrase, then use **Open exact trace** to inspect it in local Jaeger through the tunnel. Capture a screenshot of the real trace waterfall for the repo if you are keeping Jaeger private. Use the URL and screenshot only after the checks pass.

The default stack runs in fixture mode and does not call a paid model. Optional provider billing needs configured rates and authorized credentials. If you expose this beyond a coursework demo, add authentication and rate limits to the ingress and protect trace access.
