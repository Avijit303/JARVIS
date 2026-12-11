import os
import json
import re
import sqlite3
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

from fastapi import FastAPI, HTTPException, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field
from openai import OpenAI
import jwt

from auth import (
    init_auth_db, validate_auth_config, create_user, authenticate_user,
    get_user_by_id, create_access_token, decode_access_token,
    ACCESS_TOKEN_EXPIRE_MINUTES,
)
from tools import execute_tool, list_tools, TOOL_SCHEMAS
from memory import (
    save_interaction, get_history, get_conversation_context, get_stats,
    clear_history, init_db,
)

app = FastAPI(title="JARVIS v7 API", version="7.1")
origins = [item.strip() for item in os.getenv(
    "CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000"
).split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
SYSTEM_PROMPT = """You are JARVIS, an intelligent AI assistant with access to tools.
You remember previous conversations and can use tools to take real actions.
Personality: concise, helpful, confident.
When using a tool, don't explain what you're about to do; after it runs, give a short natural confirmation.
"""
CONTEXT_TURNS = 10


class ChatRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=12000)
    stream: bool = False


class ClearRequest(BaseModel):
    confirm: bool = False


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


def get_current_user(token: str = Depends(oauth2_scheme)):
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired access token.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        user_id = decode_access_token(token)
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise unauthorized
    user = get_user_by_id(user_id)
    if not user:
        raise unauthorized
    return user


def require_openai():
    if client is None:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured.")


@app.on_event("startup")
def startup():
    init_db()
    init_auth_db()
    validate_auth_config()
    frontend_path = Path(__file__).resolve().parent.parent / "frontend"
    if frontend_path.is_dir():
        app.mount("/ui", StaticFiles(directory=str(frontend_path), html=True), name="frontend")


@app.post("/auth/register", status_code=201)
def register(req: RegisterRequest):
    try:
        user = create_user(req.email, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    token = create_access_token(user["id"])
    return {
        "access_token": token, "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": user,
    }


@app.post("/auth/login")
def login(req: LoginRequest):
    user = authenticate_user(req.email, req.password)
    if not user:
        raise HTTPException(
            status_code=401, detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return {
        "access_token": create_access_token(user["id"]),
        "token_type": "bearer",
        "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "user": user,
    }


@app.get("/auth/me")
def me(user: dict = Depends(get_current_user)):
    return {"user": user}


@app.post("/chat")
def chat(req: ChatRequest, user: dict = Depends(get_current_user)):
    require_openai()
    context = get_conversation_context(user["id"], turns=CONTEXT_TURNS)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + context + [
        {"role": "user", "content": req.prompt}
    ]
    tool_used = None
    tool_args = None
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini", messages=messages,
            tools=TOOL_SCHEMAS, tool_choice="auto",
        )
        msg = response.choices[0].message
        if msg.tool_calls:
            tc = msg.tool_calls[0]
            tool_used = tc.function.name
            tool_args = json.loads(tc.function.arguments)
            tool_result = execute_tool(tool_used, tool_args)
            messages.extend([
                msg,
                {"role": "tool", "tool_call_id": tc.id, "content": tool_result},
            ])
            followup = client.chat.completions.create(
                model="gpt-4o-mini", messages=messages,
            )
            ai_reply = (followup.choices[0].message.content or "").strip()
        else:
            ai_reply = (msg.content or "").strip()
    except Exception:
        raise HTTPException(status_code=502, detail="The AI service request failed.")
    save_interaction(user["id"], req.prompt, ai_reply, tool_used, tool_args)
    return {"response": ai_reply, "tool_used": tool_used, "tool_args": tool_args}


@app.post("/chat/stream")
def chat_stream(req: ChatRequest, user: dict = Depends(get_current_user)):
    require_openai()
    context = get_conversation_context(user["id"], turns=CONTEXT_TURNS)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + context + [
        {"role": "user", "content": req.prompt}
    ]

    def generate():
        tool_used = None
        tool_args = None
        full_reply = ""
        try:
            check = client.chat.completions.create(
                model="gpt-4o-mini", messages=messages,
                tools=TOOL_SCHEMAS, tool_choice="auto",
            )
            msg = check.choices[0].message
            if msg.tool_calls:
                tc = msg.tool_calls[0]
                tool_used = tc.function.name
                tool_args = json.loads(tc.function.arguments)
                tool_result = execute_tool(tool_used, tool_args)
                yield "data: " + json.dumps({
                    "type": "tool", "tool": tool_used,
                    "args": tool_args, "result": tool_result,
                }) + "\n\n"
                messages.extend([
                    msg,
                    {"role": "tool", "tool_call_id": tc.id, "content": tool_result},
                ])
            stream = client.chat.completions.create(
                model="gpt-4o-mini", messages=messages, stream=True,
            )
            for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta:
                    full_reply += delta
                    yield "data: " + json.dumps({"type": "token", "content": delta}) + "\n\n"
            save_interaction(user["id"], req.prompt, full_reply, tool_used, tool_args)
            yield "data: " + json.dumps({"type": "done"}) + "\n\n"
        except Exception:
            yield "data: " + json.dumps({
                "type": "error", "message": "The AI service request failed."
            }) + "\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/history")
def history(limit: int = 20, user: dict = Depends(get_current_user)):
    return {"history": get_history(user["id"], limit)}


@app.get("/stats")
def stats(user: dict = Depends(get_current_user)):
    return get_stats(user["id"])


@app.get("/tools")
def tools(user: dict = Depends(get_current_user)):
    return {"tools": list_tools()}


@app.post("/clear")
def clear(req: ClearRequest, user: dict = Depends(get_current_user)):
    if not req.confirm:
        raise HTTPException(status_code=400, detail="Set confirm=true to clear your history.")
    return {"message": clear_history(user["id"])}


@app.get("/health")
def health():
    return {"status": "online", "version": "7.1"}
