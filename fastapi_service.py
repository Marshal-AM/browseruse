"""
FastAPI Browser Service

A separate FastAPI service that manages browser instances and provides
screenshot streaming capabilities. Can be connected to multiple frontend instances.
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import uuid
import asyncio
import logging
from playwright.async_api import async_playwright, Browser, Page, BrowserContext
import base64
from io import BytesIO
import re

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Browser Use Service")

# Enable CORS for all origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global browser instance
_playwright = None
_browser: Optional[Browser] = None

# Session management
_sessions: dict[str, dict] = {}


async def execute_natural_language_action(page: Page, action: str):
    """
    Execute a natural language action on a page.
    
    Supported actions:
    - "Click on [text]" - clicks an element containing the text
    - "Click the [text] button" - clicks a button containing the text
    - "Type [text] in [field]" - types text into a field
    - "Navigate to [url]" - navigates to a URL
    """
    action_lower = action.lower().strip()
    
    # Handle URL navigation
    if action.startswith("http://") or action.startswith("https://"):
        await page.goto(action, wait_until="networkidle")
        return
    
    # Handle "Click on [text]" or "Click the [text] button"
    # Pattern: "Click on X", "Click the X button", "Click X and do NOTHING ELSE"
    click_match = re.search(r'click\s+(?:on\s+)?(?:the\s+)?(.+?)(?:\s+button|\s+link)?(?:\s+and\s+do\s+nothing\s+else)?$', action_lower, re.IGNORECASE)
    if click_match:
        target_text = click_match.group(1).strip()
        # Remove common trailing phrases
        target_text = re.sub(r'\s+and\s+do\s+nothing\s+else$', '', target_text, flags=re.IGNORECASE)
        target_text = re.sub(r'\s+button$', '', target_text, flags=re.IGNORECASE)
        target_text = re.sub(r'\s+link$', '', target_text, flags=re.IGNORECASE)
        target_text = target_text.strip()
        
        logger.info(f"Looking for element with text: '{target_text}'")
        
        # Try multiple strategies to find and click the element
        try:
            # Strategy 1: Try exact text match in button
            try:
                await page.click(f'button:has-text("{target_text}")', timeout=2000)
                logger.info(f"✅ Clicked button with text: '{target_text}'")
                return
            except:
                pass
            
            # Strategy 2: Try partial text match in button
            try:
                await page.click(f'button:has-text("{target_text}")', timeout=2000)
                logger.info(f"✅ Clicked button with partial text: '{target_text}'")
                return
            except:
                pass
            
            # Strategy 3: Try link with text
            try:
                await page.click(f'a:has-text("{target_text}")', timeout=2000)
                logger.info(f"✅ Clicked link with text: '{target_text}'")
                return
            except:
                pass
            
            # Strategy 4: Try any clickable element with text (using locator)
            try:
                # Use locator API for more flexible matching - try exact match first
                locator = page.get_by_text(target_text, exact=False).first
                await locator.click(timeout=3000)
                logger.info(f"✅ Clicked element with text: '{target_text}'")
                return
            except:
                pass
            
            # Strategy 4b: Try with role-based locator
            try:
                locator = page.locator(f'[role="button"]:has-text("{target_text}")').first
                await locator.click(timeout=2000)
                logger.info(f"✅ Clicked button role element with text: '{target_text}'")
                return
            except:
                pass
            
            # Strategy 5: Try case-insensitive partial match on all clickable elements
            try:
                # Get all clickable elements and find by text content
                selectors = [
                    'button',
                    'a',
                    '[role="button"]',
                    '[onclick]',
                    'input[type="button"]',
                    'input[type="submit"]'
                ]
                
                for selector in selectors:
                    try:
                        elements = await page.query_selector_all(selector)
                        for element in elements:
                            text = await element.text_content()
                            if text:
                                text_clean = text.strip()
                                # Check if target text is contained in element text
                                if target_text.lower() in text_clean.lower():
                                    # Scroll element into view first
                                    await element.scroll_into_view_if_needed()
                                    await element.click(timeout=2000)
                                    logger.info(f"✅ Clicked {selector} element with text: '{text_clean}'")
                                    return
                    except:
                        continue
            except Exception as e:
                logger.error(f"Error in element search: {e}")
            
            raise Exception(f"Could not find element with text containing '{target_text}'")
            
        except Exception as e:
            logger.error(f"Failed to click element: {e}")
            raise Exception(f"Failed to execute click action: {str(e)}")
    
    # Handle "Type [text] in [field]"
    type_match = re.search(r'type\s+(.+?)\s+in\s+(.+?)$', action_lower)
    if type_match:
        text_to_type = type_match.group(1).strip()
        field_name = type_match.group(2).strip()
        try:
            await page.fill(f'input[placeholder*="{field_name}"], input[name*="{field_name}"]', text_to_type)
            logger.info(f"✅ Typed '{text_to_type}' in field '{field_name}'")
            return
        except Exception as e:
            raise Exception(f"Failed to type in field: {str(e)}")
    
    # If no pattern matches, raise an error
    raise Exception(f"Could not parse action: '{action}'. Supported formats: 'Click on [text]', 'Type [text] in [field]'")


class BrowserRequest(BaseModel):
    url: str
    action: Optional[str] = None
    max_steps: Optional[int] = 20
    session_id: Optional[str] = None


class BrowserResponse(BaseModel):
    session_id: str
    status: str
    message: str


@app.on_event("startup")
async def startup_event():
    """Initialize Playwright browser on startup."""
    global _playwright, _browser
    try:
        _playwright = await async_playwright().start()
        _browser = await _playwright.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-setuid-sandbox"]
        )
        logger.info("✅ Playwright browser initialized")
    except Exception as e:
        logger.error(f"Failed to initialize browser: {e}")
        raise


@app.on_event("shutdown")
async def shutdown_event():
    """Clean up browser on shutdown."""
    global _browser, _playwright
    if _browser:
        await _browser.close()
    if _playwright:
        await _playwright.stop()
    logger.info("🛑 Browser service shut down")


@app.post("/browser/start", response_model=BrowserResponse)
async def start_browser(request: BrowserRequest):
    """
    Start a new browser session or use existing one.
    
    First request: {url, action, max_steps}
    Subsequent requests: {session_id, action, max_steps}
    """
    global _browser
    
    if not _browser:
        raise HTTPException(status_code=500, detail="Browser not initialized")
    
    # Check if using existing session
    if request.session_id and request.session_id in _sessions:
        session = _sessions[request.session_id]
        page = session["page"]
        
        # Execute action if provided
        if request.action:
            try:
                await execute_natural_language_action(page, request.action)
            except Exception as e:
                logger.error(f"Error executing action: {e}")
                raise HTTPException(status_code=400, detail=f"Action execution failed: {str(e)}")
        
        return BrowserResponse(
            session_id=request.session_id,
            status="active",
            message=f"Using existing session {request.session_id[:8]}"
        )
    
    # Create new session
    session_id = str(uuid.uuid4())
    
    try:
        context = await _browser.new_context(
            viewport={"width": 1280, "height": 720}
        )
        page = await context.new_page()
        
        # Navigate to URL
        await page.goto(request.url, wait_until="networkidle")
        
        # Execute action if provided
        if request.action:
            try:
                await execute_natural_language_action(page, request.action)
            except Exception as e:
                logger.error(f"Error executing action: {e}")
                raise HTTPException(status_code=400, detail=f"Action execution failed: {str(e)}")
        
        # Store session
        _sessions[session_id] = {
            "page": page,
            "context": context,
            "url": request.url,
            "created_at": asyncio.get_event_loop().time()
        }
        
        logger.info(f"✅ Created browser session: {session_id[:8]}")
        
        return BrowserResponse(
            session_id=session_id,
            status="created",
            message=f"Browser session created for {request.url}"
        )
        
    except Exception as e:
        logger.error(f"Error creating browser session: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/streaming/get-screenshot/{session_id}")
async def get_screenshot(session_id: str):
    """
    Get a screenshot from a browser session.
    Used for streaming frames to the frontend.
    """
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    
    try:
        session = _sessions[session_id]
        page = session["page"]
        
        # Capture screenshot
        screenshot_bytes = await page.screenshot(
            type="jpeg",
            quality=70,
            full_page=False
        )
        
        # Convert to base64
        screenshot_b64 = base64.b64encode(screenshot_bytes).decode('utf-8')
        
        return {
            "screenshot": screenshot_b64,
            "session_id": session_id,
            "format": "jpeg"
        }
        
    except Exception as e:
        logger.error(f"Error capturing screenshot: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/browser/action")
async def execute_action(request: BrowserRequest):
    """
    Execute an action on an existing browser session.
    """
    if not request.session_id or request.session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    
    if not request.action:
        raise HTTPException(status_code=400, detail="Action is required")
    
    try:
        session = _sessions[request.session_id]
        page = session["page"]
        
        # Execute action using natural language parser
        await execute_natural_language_action(page, request.action)
        
        return {
            "status": "success",
            "session_id": request.session_id,
            "message": "Action executed successfully"
        }
        
    except Exception as e:
        logger.error(f"Error executing action: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/browser/session/{session_id}")
async def close_session(session_id: str):
    """Close a browser session."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    
    try:
        session = _sessions[session_id]
        await session["context"].close()
        del _sessions[session_id]
        
        logger.info(f"✅ Closed session: {session_id[:8]}")
        
        return {
            "status": "closed",
            "session_id": session_id
        }
        
    except Exception as e:
        logger.error(f"Error closing session: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/browser/sessions")
async def list_sessions():
    """List all active browser sessions."""
    return {
        "sessions": [
            {
                "session_id": sid,
                "url": session["url"],
                "created_at": session["created_at"]
            }
            for sid, session in _sessions.items()
        ]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
