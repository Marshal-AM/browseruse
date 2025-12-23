# Browser Use FastAPI Service

A separate FastAPI service that manages browser instances and provides screenshot streaming capabilities.

## Setup

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Install Playwright browsers:
```bash
playwright install chromium
```

## Running the Service

```bash
python fastapi_service.py
```

Or with uvicorn:
```bash
uvicorn fastapi_service:app --host 0.0.0.0 --port 8080
```

The service will run on `http://localhost:8080`

## API Endpoints

### Start Browser Session
**POST** `/browser/start`

First request (creates new session):
```json
{
  "url": "https://www.apple.com",
  "action": "Click on the iPhone 17 Pro and do NOTHING ELSE",
  "max_steps": 20
}
```

Response:
```json
{
  "session_id": "uuid-here",
  "status": "created",
  "message": "Browser session created for https://www.apple.com"
}
```

Subsequent requests (use existing session):
```json
{
  "session_id": "uuid-here",
  "action": "Click on the iPhone 17 Pro",
  "max_steps": 20
}
```

### Get Screenshot
**GET** `/streaming/get-screenshot/{session_id}`

Returns:
```json
{
  "screenshot": "base64-encoded-jpeg",
  "session_id": "uuid-here",
  "format": "jpeg"
}
```

### Execute Action
**POST** `/browser/action`

```json
{
  "session_id": "uuid-here",
  "action": "Click on the iPhone 17 Pro"
}
```

### Close Session
**DELETE** `/browser/session/{session_id}`

### List Sessions
**GET** `/browser/sessions`

## Environment Variables

- `FASTAPI_URL`: URL of the FastAPI service (default: `http://localhost:8080`)

## Integration

This service is designed to be used by multiple frontend instances. Each frontend connects via HTTP/WebSocket and can create/manage browser sessions independently.
