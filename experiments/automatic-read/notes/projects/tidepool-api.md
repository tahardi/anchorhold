# Tidepool API
REST service for lab sensor readings, written in Python with FastAPI.
## Pagination
We use cursor pagination, not offsets, because readings arrive while clients page. The cursor is the base64 of timestamp and id.
## Auth
Service tokens live 15 minutes. Refresh happens in the gateway, never in the client library.
## Rate limits
Each lab gets 600 requests per minute. The limiter fails open if Redis is down.
