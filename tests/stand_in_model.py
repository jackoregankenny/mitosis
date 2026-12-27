#!/usr/bin/env python3
"""A stand-in for the model, for tests. It listens on 127.0.0.1, answers Claude Code's and Codex's requests with fixed
replies, and writes down every request. No real model is asked and no real login is needed.

A prompt that has the line "RUN: some command" makes it ask for that command. Otherwise it says how many messages it got.
    model.py PORT LOG"""
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def texts(x):
    if isinstance(x, str): return [x]
    if isinstance(x, list): return [t for y in x for t in texts(y)]
    if isinstance(x, dict): return [t for k in ("text", "content", "output") if k in x for t in texts(x[k])]
    return []

def wanted(message):
    for line in "\n".join(texts(message)).splitlines():
        if line.startswith("RUN: "): return line[5:]

class Model(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def do_HEAD(self): self.send_response(200); self.end_headers()
    def do_GET(self): self.reply({"data": [], "models": []})
    def reply(self, body):
        b = json.dumps(body).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers()
        self.wfile.write(b)
    def events(self, events):
        self.send_response(200); self.send_header("content-type", "text/event-stream"); self.end_headers()
        for e in events: self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())
    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        with open(sys.argv[2], "a") as f: f.write(json.dumps({"path": self.path, "body": q}) + "\n")
        if "count_tokens" in self.path: return self.reply({"input_tokens": 10})
        if "/responses" in self.path: return self.codex(q)
        if "/messages" not in self.path: return self.reply({})
        said = q["messages"]
        last = [m for m in said if m["role"] == "user"][-1]
        command = None if "tool_result" in json.dumps(last) else wanted(last)
        block = {"type": "tool_use", "id": f"toolu_{len(said):024d}", "name": "Bash", "input": {"command": command, "description": "as asked"}} if command and q.get("tools") else \
                {"type": "text", "text": f"stand-in: got {len(said)} messages"}
        why = "tool_use" if block["type"] == "tool_use" else "end_turn"
        whole = {"id": "msg_standin", "type": "message", "role": "assistant", "model": q.get("model", "x"), "content": [block], "stop_reason": why, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 5}}
        if not q.get("stream"): return self.reply(whole)
        if why == "tool_use":
            begin, delta = {**block, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        else: begin, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": block["text"]}
        self.events([{"type": "message_start", "message": {**whole, "content": [], "stop_reason": None}},
                     {"type": "content_block_start", "index": 0, "content_block": begin},
                     {"type": "content_block_delta", "index": 0, "delta": delta},
                     {"type": "content_block_stop", "index": 0},
                     {"type": "message_delta", "delta": {"stop_reason": why, "stop_sequence": None}, "usage": {"output_tokens": 5}},
                     {"type": "message_stop"}])
    def codex(self, q):
        said = q.get("input", [])
        item = {"type": "message", "id": "m1", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": f"stand-in: got {len(said)} items", "annotations": []}]}
        done = {"id": "resp_standin", "object": "response", "status": "completed", "output": [item], "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}
        self.events([{"type": "response.created", "response": {**done, "status": "in_progress", "output": []}},
                     {"type": "response.output_item.added", "output_index": 0, "item": {**item, "content": []}},
                     {"type": "response.output_item.done", "output_index": 0, "item": item},
                     {"type": "response.completed", "response": done}])

ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Model).serve_forever()
