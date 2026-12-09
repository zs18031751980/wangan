"""HTTP API（FastAPI）：限流、缓存、异步队列、健康检查、反馈收集。

启动
----
    .venv/bin/uvicorn api:app --host 127.0.0.1 --port 8000

端点
----
* GET  /health          运行状态（模型版本、计数器、缓存、队列）
* POST /predict         同步检测（命中缓存直接返回；按客户端限流）
* POST /scan            提交异步检测，返回 202 + task_id
* GET  /scan/{task_id}  查询异步结果
* POST /feedback        提交误报 / 漏报反馈（进入人工审核队列）

安全说明
--------
* 仅接受 JSON；URL 长度限制 2048；
* 未启用 CORS；生产环境应在反向代理层再加 IP 白名单、TLS 与访问日志；
* 限流按客户端 IP（优先 X-Forwarded-For 首个地址）。
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import feedback
from service import DetectionService, setup_logging

setup_logging()
log = logging.getLogger("phish.api")

app = FastAPI(title="Phishing Detection API", version="1.0")
app.state.service = DetectionService()


class PredictRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class FeedbackRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    predicted: str | None = None
    probability: float | None = None
    user_label: int | None = Field(default=None, ge=0, le=1)
    comment: str | None = Field(default=None, max_length=1000)


def _client_id(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    response = await call_next(request)
    elapsed = (time.perf_counter() - started) * 1000
    response.headers["X-Request-ID"] = request_id
    log.info("rid=%s path=%s status=%s ms=%.1f client=%s",
             request_id, request.url.path, response.status_code, elapsed, _client_id(request))
    return response


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    log.exception("unhandled error: %s", request.url.path)
    return JSONResponse(status_code=500, content={"error": "服务内部错误"})


@app.get("/health")
def health():
    return app.state.service.health()


@app.post("/predict")
def predict(payload: PredictRequest, request: Request):
    status, body = app.state.service.analyze(payload.url, client_id=_client_id(request))
    headers = {}
    if status == 429:
        headers["Retry-After"] = str(int(body.get("retry_after", 1)) + 1)
    if status == 200:
        headers["X-Cache"] = "HIT" if body.get("cached") else "MISS"
    return JSONResponse(status_code=status, content=body, headers=headers)


@app.post("/scan", status_code=202)
def scan(payload: PredictRequest, request: Request):
    task_id = app.state.service.submit(payload.url, client_id=_client_id(request))
    if task_id is None:
        return JSONResponse(status_code=429, content={"error": "请求过于频繁或队列已满"})
    return {"task_id": task_id, "status": "queued"}


@app.get("/scan/{task_id}")
def scan_result(task_id: str):
    task = app.state.service.task(task_id)
    if not task:
        return JSONResponse(status_code=404, content={"error": "任务不存在或已过期"})
    if task["status"] in ("queued", "running"):
        return {"task_id": task_id, "status": task["status"]}
    if task["status"] == "error":
        return JSONResponse(status_code=500,
                            content={"task_id": task_id, "status": "error",
                                     "error": task["error"]})
    return {"task_id": task_id, "status": "done", "result": task["result"]}


@app.post("/feedback", status_code=201)
def submit_feedback(payload: FeedbackRequest):
    fid = feedback.add_feedback(
        url=payload.url, predicted=payload.predicted, probability=payload.probability,
        user_label=payload.user_label, comment=payload.comment)
    return {"feedback_id": fid, "status": "pending"}
