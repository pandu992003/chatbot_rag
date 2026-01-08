# 🐳 Docker Deployment Guide

## Quick Start

### 1. Build and Run with Docker Compose (Recommended)

```bash
# Build and start both services
docker-compose up --build

# Run in detached mode (background)
docker-compose up -d
```

Access the application:
- **Frontend UI**: http://localhost:8501
- **Backend API**: http://localhost:8000

### 2. Stop the Services

```bash
# Stop and remove containers
docker-compose down

# Stop, remove containers, and clean up volumes
docker-compose down -v
```

---

## Environment Variables

Make sure your `.env` file contains:

```env
OPENWEATHER_API_KEY=your_openweather_key
OPENWEATHER_BASE_URL=http://api.openweathermap.org/data/2.5
FIRECRAWL_API_KEY=your_firecrawl_key
RAGIE_API_KEY=your_ragie_key
OPENROUTER_API_KEY=your_openrouter_key
```

---

## Individual Container Commands

### Build Individual Services

```bash
# Backend server
docker build -f Dockerfile.server -t weather-bot-server .

# Frontend client
docker build -f Dockerfile.client -t weather-bot-client .
```

### Run Individual Containers

```bash
# Run server
docker run -d -p 8000:8000 --env-file .env --name server weather-bot-server

# Run client (must connect to server)
docker run -d -p 8501:8501 --env-file .env \
  -e SERVER_URL=http://server:8000/mcp/sse \
  --link server:server \
  --name client weather-bot-client
```

---

## Useful Commands

```bash
# View logs
docker-compose logs -f           # All services
docker-compose logs -f server    # Server only
docker-compose logs -f client    # Client only

# Restart a service
docker-compose restart server
docker-compose restart client

# Rebuild after code changes
docker-compose up --build

# Check service health
docker-compose ps
```

---

## Production Considerations

### 1. Use Production Web Server for Streamlit

Modify `Dockerfile.client` CMD:
```dockerfile
CMD ["streamlit", "run", "agent_client.py", \
     "--server.port=8501", \
     "--server.address=0.0.0.0", \
     "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
```

### 2. Add Nginx Reverse Proxy

Create `nginx.conf` and add to docker-compose.yml:
```yaml
nginx:
  image: nginx:alpine
  ports:
    - "80:80"
  volumes:
    - ./nginx.conf:/etc/nginx/nginx.conf:ro
  depends_on:
    - server
    - client
```

### 3. Use Docker Secrets for API Keys

Instead of `.env`, use Docker secrets:
```bash
echo "your_api_key" | docker secret create openweather_key -
```

---

## Troubleshooting

### Container won't start
```bash
# Check logs
docker-compose logs

# Rebuild from scratch
docker-compose down
docker-compose build --no-cache
docker-compose up
```

### Client can't connect to server
- Ensure server is healthy: `docker-compose ps`
- Check network: `docker network ls`
- Verify SERVER_URL in client uses container name: `http://server:8000/mcp/sse`

### Permission errors
```bash
# Fix .env file permissions
chmod 600 .env
```

---

## Architecture

```
┌─────────────────────────────────────┐
│     Docker Network (Bridge)         │
│                                     │
│  ┌──────────────┐  ┌─────────────┐ │
│  │   Server     │  │   Client    │ │
│  │ Port: 8000   │◄─┤ Port: 8501  │ │
│  │              │  │             │ │
│  └──────┬───────┘  └─────────────┘ │
│         │                           │
└─────────┼───────────────────────────┘
          │
          ▼
   External APIs
   (OpenWeather, etc.)
```
