import os
import httpx
from typing import Any, Dict, List
from neo4j import GraphDatabase
from fastapi import FastAPI
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

# Load environment variables
load_dotenv()

OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")
OPENWEATHER_BASE_URL = os.getenv("OPENWEATHER_BASE_URL", "http://api.openweathermap.org/data/2.5")

# Neo4j Configuration
NEO4J_URI = os.getenv("NEO4J_URI")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")

# Initialize MCP Server
# FastMCP is an ASGI application that can be run directly or mounted
mcp = FastMCP("weather-assistant")

async def _get_weather_data(endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """Helper to make requests to OpenWeatherMap API."""
    if not OPENWEATHER_API_KEY:
        raise ValueError("OPENWEATHER_API_KEY is not set in environment variables.")
    
    params["appid"] = OPENWEATHER_API_KEY
    params["units"] = "metric"
    
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{OPENWEATHER_BASE_URL}/{endpoint}", params=params)
        response.raise_for_status()
        return response.json()

@mcp.tool()
async def get_current_weather(city: str) -> str:
    """Get the current weather for a specific city.
    
    Args:
        city: The name of the city (e.g., 'London', 'New York').
    """
    try:
        data = await _get_weather_data("weather", {"q": city})
        weather_desc = data["weather"][0]["description"]
        temp = data["main"]["temp"]
        humidity = data["main"]["humidity"]
        return f"Current weather in {city}: {weather_desc}, Temperature: {temp}°C, Humidity: {humidity}%"
    except httpx.HTTPStatusError as e:
        return f"Error fetching weather: {e.response.text}"
    except Exception as e:
        return f"An error occurred: {str(e)}"

@mcp.tool()
async def get_forecast(city: str, days: int = 3) -> str:
    """Get the weather forecast for a specific city.
    
    Args:
        city: The name of the city.
        days: Number of days to forecast (default 3, max 5 for free tier usually).
    """
    try:
        # Note: Standard free API is 5 day / 3 hour forecast
        data = await _get_weather_data("forecast", {"q": city})
        
        forecasts = []
        seen_dates = set()
        for item in data["list"]:
            date = item["dt_txt"].split(" ")[0]
            if date not in seen_dates:
                seen_dates.add(date)
                desc = item["weather"][0]["description"]
                temp = item["main"]["temp"]
                forecasts.append(f"{date}: {desc}, {temp}°C")
                if len(forecasts) >= days:
                    break
        
        return f"Forecast for {city}:\n" + "\n".join(forecasts)
    except httpx.HTTPStatusError as e:
        return f"Error fetching forecast: {e.response.text}"
    except Exception as e:
        return f"An error occurred: {str(e)}"

from fastapi.middleware.trustedhost import TrustedHostMiddleware

# Create main FastAPI app and mount MCP
app = FastAPI(title="Weather Assistant API")

# Allow all hosts (specifically 'server' in Docker)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["*"])


# Mount the MCP app
# Note: FastMCP is an ASGI app. We mount it at /mcp
app.mount("/mcp", mcp.sse_app())

# Health check endpoint for Docker
@app.get("/health")
async def health_check():
    """Health check endpoint for monitoring."""
    return {"status": "healthy", "service": "weather-assistant"}

# --- Firecrawl & Ragie Integration ---

FIRECRAWL_API_KEY = os.getenv("FIRECRAWL_API_KEY")
RAGIE_API_KEY = os.getenv("RAGIE_API_KEY")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

import asyncio
import json

async def _firecrawl_search(query: str) -> str:
    """Search and scrape using Firecrawl."""
    if not FIRECRAWL_API_KEY:
        raise ValueError("FIRECRAWL_API_KEY not set")
    
    url = "https://api.firecrawl.dev/v1/search"
    headers = {
        "Authorization": f"Bearer {FIRECRAWL_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "query": query,
        "scrapeOptions": {
            "formats": ["markdown"]
        },
        "limit": 3 # Limit to top 3 results for speed
    }
    
    async with httpx.AsyncClient() as client:
        response = await client.post(url, json=payload, headers=headers, timeout=30.0)
        response.raise_for_status()
        data = response.json()
        
        # Combine content
        combined_content = ""
        if "data" in data:
            for item in data["data"]:
                title = item.get("title", "No Title")
                url = item.get("url", "No URL")
                markdown = item.get("markdown", "")
                combined_content += f"# {title}\nSource: {url}\n\n{markdown}\n\n---\n\n"
        
        return combined_content

async def _ragie_upload_and_retrieve(content: str, query: str) -> str:
    """Upload content to Ragie and retrieve relevant chunks."""
    if not RAGIE_API_KEY:
        raise ValueError("RAGIE_API_KEY not set")
    
    headers = {
        "Authorization": f"Bearer {RAGIE_API_KEY}",
        "Content-Type": "application/json"
    }
    
    async with httpx.AsyncClient() as client:
        # Create a temporary document
        doc_payload = {
            "mode": "fast",
            "name": f"search_results_{hash(query)}.md",
            "content": content
        }
        
        # Multipart upload
        files = {"file": ("search_results.md", content, "text/markdown")}
        headers_upload = {"Authorization": f"Bearer {RAGIE_API_KEY}"}
        
        upload_resp = await client.post("https://api.ragie.ai/documents", files=files, headers=headers_upload)
        upload_resp.raise_for_status()
        doc_id = upload_resp.json()["id"]
        
        # Poll status
        for _ in range(10): # Wait up to 10 seconds
            status_resp = await client.get(f"https://api.ragie.ai/documents/{doc_id}", headers=headers)
            status = status_resp.json()["status"]
            if status == "ready":
                break
            await asyncio.sleep(1)
        
        # Retrieve
        retrieve_payload = {
            "query": query,
            "filters": {"document_id": doc_id},
            "top_k": 5
        }
        retrieve_resp = await client.post("https://api.ragie.ai/retrievals", json=retrieve_payload, headers=headers)
        retrieve_resp.raise_for_status()
        chunks = retrieve_resp.json()["scored_chunks"]
        
        result_text = ""
        for chunk in chunks:
            result_text += chunk["text"] + "\n\n"
            
        return result_text

async def _generate_answer(context: str, query: str) -> str:
    """Generate answer using OpenAI."""
    if not OPENROUTER_API_KEY:
        return "Error: OPENROUTER_API_KEY not set for generation."
        
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost:8001",
        "X-Title": "Weather Bot"
    }
    payload = {
        "model": os.getenv("MODEL_NAME", "openai/gpt-3.5-turbo"),
        "messages": [
            {"role": "system", "content": "You are a helpful assistant. Answer the user's question based ONLY on the provided context."},
            {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {query}"}
        ]
    }
    
    async with httpx.AsyncClient() as client:
        resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

@mcp.tool()
async def research_topic(query: str) -> str:
    """Search the web and generate a grounded answer.
    
    Args:
        query: The research topic or question.
    """
    try:
        # 1. Firecrawl Search
        print(f"Searching Firecrawl for: {query}")
        try:
            raw_content = await _firecrawl_search(query)
            if not raw_content:
                return "No results found from web search."
        except Exception as e:
            print(f"Firecrawl error: {e}")
            return f"Error searching the web: {type(e).__name__}: {str(e)}"
            
        # 2. Ragie Analysis (Upload -> Retrieve)
        print("Uploading to Ragie...")
        try:
            relevant_content = await _ragie_upload_and_retrieve(raw_content, query)
        except Exception as e:
            print(f"Ragie error: {e}")
            # Fallback: use raw content if Ragie fails
            relevant_content = raw_content[:4000]  # Truncate to fit in context
        
        # 3. Generate Answer
        print("Generating answer...")
        answer = await _generate_answer(relevant_content, query)
        
        return answer
    except Exception as e:
        import traceback
        traceback.print_exc()
        return f"Error during research: {type(e).__name__}: {str(e)}"

@mcp.tool()
async def run_cypher_query(query: str) -> str:
    """Execute a Cypher query on the Neo4j database.
    
    Args:
        query: The Cypher query to execute.
    """
    if not NEO4J_URI or not NEO4J_PASSWORD:
        return "Error: Neo4j credentials are not fully configured in .env."
    
    try:
        # We use a synchronous driver within a thread for simplicity in this example
        # In a real high-load app, you might use the async driver
        def _execute(tx):
            result = tx.run(query)
            return [record.data() for record in result]

        with GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD)) as driver:
            with driver.session() as session:
                records = session.execute_write(_execute)
                return json.dumps(records, indent=2)
    except Exception as e:
        return f"Neo4j Error: {type(e).__name__}: {str(e)}"

if __name__ == "__main__":
    import uvicorn
    # Print routes for debugging
    for route in app.routes:
        print(f"Route: {route.path} -> {route.name}")
    
    uvicorn.run(app, host="0.0.0.0", port=8001)
