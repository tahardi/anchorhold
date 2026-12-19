# Nginx Reverse Proxy

How the little home server sends traffic to the apps that run behind it.

## Layout

Nginx listens on 80 and 443. Each app runs in its own container on a private port, and nginx forwards by host name. The wiki is on 8081, the photo gallery on 8082, the recipe app on 8083. Nothing but nginx is reachable from outside.

## Certificates

Certificates come from Let's Encrypt with certbot in webroot mode. Renewal runs from a systemd timer twice a day and reloads nginx after a successful renew. Port 80 only serves the ACME challenge folder and redirects everything else to HTTPS.

## Server Block

```
server {
    listen 443 ssl http2;
    server_name wiki.home.example;
    location / {
        proxy_pass http://127.0.0.1:8081;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## Gotchas

- Websockets need `proxy_http_version 1.1` plus the Upgrade and Connection headers, or the gallery's live upload progress hangs.
- Uploads over 1 MB fail with 413 until `client_max_body_size` is raised. Set it to 200m for the gallery only.
- After editing, run `nginx -t` before reloading. A typo in one file takes every site down.
