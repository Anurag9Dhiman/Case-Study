"""FastAPI backend for the AI telecalling console."""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
load_dotenv(ROOT / ".env")

from marico_agent import business_logic as BL          # noqa: E402
from marico_agent.agent import CallSession              # noqa: E402
from marico_agent.config import LANG_CODES              # noqa: E402
from marico_agent.data_layer import load_repo           # noqa: E402

app = FastAPI(title="Marico AI Telecalling Agent")
REPO = load_repo()
SESSIONS: dict[str, CallSession] = {}


@app.get("/")
def index():
    return FileResponse(ROOT / "app" / "static" / "index.html")


@app.get("/api/call-list")
def call_list(limit: int = 25):
    """Prioritised outbound calling list (DNC-filtered) + the blocked retailers."""
    blocked = []
    for rid in REPO.retailers.Retailer_ID:
        p = BL.call_priority(REPO, rid)
        if not p["callable"]:
            r = REPO.retailer(rid)
            blocked.append({"retailer_id": rid, "name": r["Retailer_Name"],
                            "city": r["City"], "language": r["Preferred_Language"],
                            "reason": p["reason"], "explain": p.get("explain", "")})
    return {"callable": BL.call_list(REPO, limit), "blocked": blocked,
            "lang_codes": LANG_CODES}


@app.get("/api/retailer/{rid}")
def retailer(rid: str):
    r = REPO.retailer(rid)
    if not r:
        return {"error": "not_found"}
    return {"profile": r, "priority": BL.call_priority(REPO, rid),
            "basket": BL.recommend_basket(REPO, rid),
            "cross_sell": BL.cross_sell(REPO, rid),
            "lang_code": LANG_CODES.get(r["Preferred_Language"], "en-IN")}


@app.websocket("/ws/call/{rid}")
async def call_ws(ws: WebSocket, rid: str):
    await ws.accept()
    try:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            await ws.send_json({"type": "error", "message":
                                "ANTHROPIC_API_KEY is not set. Copy .env.example to .env "
                                "and add your Anthropic API key."})
            await ws.close()
            return

        session = CallSession(rid, repo=REPO)
        SESSIONS[rid] = session
        r = session.retailer

        if session.blocked:
            await ws.send_json({"type": "blocked", "message": session.block_reason,
                                "retailer": r["Retailer_Name"]})
            await ws.close()
            return

        await ws.send_json({
            "type": "connected", "retailer": r["Retailer_Name"],
            "language": r["Preferred_Language"],
            "lang_code": LANG_CODES.get(r["Preferred_Language"], "en-IN"),
            "snapshot": session.snapshot(),
        })

        pending: list[dict] = []

        def on_tool(name, args, out):
            pending.append({"tool": name, "input": args, "output": out})

        async def respond(reply: str):
            for t in pending:
                await ws.send_json({"type": "tool", **t})
            pending.clear()
            await ws.send_json({"type": "agent", "text": reply,
                                "snapshot": session.snapshot()})

        await respond(session.open_call(on_tool=on_tool))

        while True:
            data = await ws.receive_json()
            if data.get("type") == "retailer":
                text = (data.get("text") or "").strip()
                if not text:
                    continue
                await ws.send_json({"type": "retailer_echo", "text": text})
                await respond(session.say(text, on_tool=on_tool))
                if session.ended:
                    await ws.send_json({"type": "call_ended",
                                        "outcome": session.tools.call_ended,
                                        "snapshot": session.snapshot()})
            elif data.get("type") == "hangup":
                await ws.send_json({"type": "call_ended", "outcome": "hangup",
                                    "snapshot": session.snapshot()})
                break
    except WebSocketDisconnect:
        pass
    except Exception as e:
        traceback.print_exc()
        try:
            await ws.send_json({"type": "error", "message": f"{type(e).__name__}: {e}"})
        except Exception:
            pass


app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")
