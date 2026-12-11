# JARVIS v7 — Intelligent AI Platform

A JARVIS-style AI assistant with tool use, persistent memory, streaming responses, and optional voice control.

## Features
- OpenAI function calling and local tools.
- SQLite conversation memory, isolated per account.
- Streaming responses using Server-Sent Events.
- Browser UI served at /ui.
- Email/password accounts, Argon2 password hashes, signed JWT access tokens, and protected API routes.

## Setup
1. Install dependencies:
   \`\`\`bash
   install.bat
   \`\`\`
2. Copy \`.env.example\` to \`.env\`. Set your own OpenAI key and generate a unique JWT secret:
   \`\`\`bash
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   \`\`\`
   Put the generated value in \`JWT_SECRET_KEY\`. Never commit \`.env\`.
3. Start the backend:
   \`\`\`bash
   run_backend.bat
   \`\`\`
4. Open http://localhost:8000/ui, create an account, then sign in.

## Authentication API
- \`POST /auth/register\` — JSON: \`{"email":"you@example.com","password":"at-least-12-characters"}\`
- \`POST /auth/login\` — same JSON shape; returns a bearer access token.
- \`GET /auth/me\` — returns the signed-in account.
- All assistant endpoints (\`/chat\`, \`/chat/stream\`, \`/history\`, \`/stats\`, \`/tools\`, \`/clear\`) require \`Authorization: Bearer <access_token>\`.
- \`GET /health\` remains public for health checks.

Passwords are hashed with Argon2 using pwdlib. The server signs short-lived JWT access tokens with HS256. Tokens are held in browser sessionStorage and are cleared when signing out or when the browser session ends. Conversation history is filtered by the authenticated user ID. Existing pre-authentication history is left unassigned and is not exposed to registered accounts.

## Security notes
- Use HTTPS whenever deployed outside localhost.
- Set a long, unique JWT_SECRET_KEY and rotate it if compromised (rotation invalidates existing tokens).
- Restrict CORS_ORIGINS to your actual frontend origins.
- Add rate limiting at the reverse proxy or application layer before exposing registration/login publicly.
- This implementation uses short-lived access tokens and does not issue refresh tokens; users sign in again after expiry.
- Do not expose the backend directly to the public internet without HTTPS, rate limiting, monitoring, and a deployment-specific security review.

## Optional voice client
The voice/text client requires an account token. Sign in through the web UI first and set \`JARVIS_ACCESS_TOKEN\` in the environment before launching the client.

---
Built by [@191Avi](https://github.com/191Avi)
