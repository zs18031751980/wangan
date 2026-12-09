"""服务治理：限流、检测缓存、有界任务队列、健康检查与日志。

定位：把 `Predictor` 包装成可对外提供服务的组件，供 FastAPI（api.py）与 Streamlit 复用。
所有组件都是线程安全的，便于在多线程服务器（uvicorn / gunicorn）中使用。
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import OrderedDict, deque
from logging.handlers import RotatingFileHandler

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")


# --------------------------------------------------------------------------- #
# 日志
# --------------------------------------------------------------------------- #
_LOGGER_READY = False


def setup_logging(log_file=None, level=logging.INFO):
    """初始化日志（幂等）：控制台 + 轮转文件。"""
    global _LOGGER_READY
    if _LOGGER_READY:
        return logging.getLogger("phish")
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = log_file or os.path.join(LOG_DIR, "service.log")

    logger = logging.getLogger("phish")
    logger.setLevel(level)
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s')

    fh = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3,
                             encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    _LOGGER_READY = True
    return logger


log = setup_logging()


# --------------------------------------------------------------------------- #
# 限流：令牌桶（按 key 独立）
# --------------------------------------------------------------------------- #
class TokenBucket:
    def __init__(self, rate_per_sec=20.0, burst=40):
        self.rate = float(rate_per_sec)
        self.burst = float(burst)
        self._buckets = {}
        self._lock = threading.Lock()

    def allow(self, key="global", cost=1.0):
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(key, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= cost:
                self._buckets[key] = (tokens - cost, now)
                return True
            self._buckets[key] = (tokens, now)
            return False

    def retry_after(self, key="global", cost=1.0):
        with self._lock:
            tokens, _ = self._buckets.get(key, (self.burst, time.monotonic()))
        missing = max(cost - tokens, 0)
        return missing / self.rate if self.rate > 0 else 0.0


# --------------------------------------------------------------------------- #
# 缓存：TTL + LRU
# --------------------------------------------------------------------------- #
class TTLCache:
    def __init__(self, ttl=300, maxsize=1024):
        self.ttl = ttl
        self.maxsize = maxsize
        self._data = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        now = time.time()
        with self._lock:
            item = self._data.get(key)
            if not item:
                return None
            value, expires = item
            if expires < now:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key, value):
        with self._lock:
            self._data[key] = (value, time.time() + self.ttl)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def stats(self):
        with self._lock:
            return {"size": len(self._data), "ttl": self.ttl, "maxsize": self.maxsize}


# --------------------------------------------------------------------------- #
# 有界任务队列
# --------------------------------------------------------------------------- #
class QueueFull(Exception):
    pass


class TaskQueue:
    """固定线程数 + 有界队列；任务状态可查询。"""

    def __init__(self, workers=2, max_queue=64, task_ttl=600):
        self.workers = workers
        self.max_queue = max_queue
        self.task_ttl = task_ttl
        self._queue = deque()
        self._tasks = OrderedDict()
        self._lock = threading.Condition()
        self._threads = [
            threading.Thread(target=self._worker, name=f"task-{i}", daemon=True)
            for i in range(workers)
        ]
        for t in self._threads:
            t.start()
        self._running = 0

    def submit(self, func, *args, **kwargs):
        with self._lock:
            if len(self._queue) >= self.max_queue:
                raise QueueFull(f"队列已满（{self.max_queue}）")
            task_id = uuid.uuid4().hex
            self._tasks[task_id] = {
                "id": task_id, "status": "queued", "created": time.time(),
                "started": None, "finished": None, "result": None, "error": None,
            }
            self._queue.append((task_id, func, args, kwargs))
            self._prune()
            self._lock.notify()
        return task_id

    def get(self, task_id):
        with self._lock:
            return dict(self._tasks[task_id]) if task_id in self._tasks else None

    def _prune(self):
        now = time.time()
        for tid in list(self._tasks):
            t = self._tasks[tid]
            if t["finished"] and now - t["finished"] > self.task_ttl:
                self._tasks.pop(tid, None)

    def _worker(self):
        while True:
            with self._lock:
                while not self._queue:
                    self._lock.wait()
                task_id, func, args, kwargs = self._queue.popleft()
                task = self._tasks[task_id]
                task["status"] = "running"
                task["started"] = time.time()
            try:
                result = func(*args, **kwargs)
                with self._lock:
                    self._tasks[task_id].update(status="done", result=result,
                                                finished=time.time())
            except Exception as exc:
                log.exception("task failed %s", task_id)
                with self._lock:
                    self._tasks[task_id].update(status="error", error=str(exc),
                                                finished=time.time())

    def stats(self):
        with self._lock:
            states = {}
            for t in self._tasks.values():
                states[t["status"]] = states.get(t["status"], 0) + 1
            return {"workers": self.workers, "queued": len(self._queue),
                    "max_queue": self.max_queue, "tasks": states}


# --------------------------------------------------------------------------- #
# 检测服务
# --------------------------------------------------------------------------- #
class DetectionService:
    def __init__(self, predictor=None, *, cache_ttl=300, maxsize=1024,
                 rate_per_sec=20.0, burst=40, workers=2, max_queue=64,
                 allow_render=True):
        self._predictor = predictor
        self.cache = TTLCache(ttl=cache_ttl, maxsize=maxsize)
        self.limiter = TokenBucket(rate_per_sec=rate_per_sec, burst=burst)
        self.queue = TaskQueue(workers=workers, max_queue=max_queue)
        self.allow_render = allow_render
        self.started_at = time.time()
        self.counters = {"requests": 0, "cache_hits": 0, "rate_limited": 0,
                         "errors": 0, "predictions": 0}
        self._counter_lock = threading.Lock()

    # -- 内部 -----------------------------------------------------------
    def _count(self, key):
        with self._counter_lock:
            self.counters[key] = self.counters.get(key, 0) + 1

    @property
    def predictor(self):
        if self._predictor is None:
            from predictor import Predictor
            self._predictor = Predictor()
        return self._predictor

    @staticmethod
    def normalize(url: str) -> str:
        url = (url or "").strip()
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        return url

    def _serialize(self, pred):
        return {
            "url": pred.url,
            "final_url": pred.final_url,
            "probability": None if pred.probability != pred.probability else round(pred.probability, 4),
            "url_probability": None if pred.url_probability != pred.url_probability
            else round(pred.url_probability, 4),
            "risk_level": pred.risk_level,
            "basis": pred.basis,
            "used_renderer": pred.used_renderer,
            "redirects": pred.redirects,
            "rule_reasons": pred.rule_reasons,
            "cert_age_days": pred.cert_age_days,
            "explanations": [
                {"feature": n, "contribution": round(c, 4), "value": round(v, 4)}
                for n, c, v in pred.explanations
            ],
            "advice": pred.advice,
            "error": pred.error,
            "elapsed_ms": pred.elapsed_ms,
        }

    # -- 对外 -----------------------------------------------------------
    def analyze(self, url, client_id="anonymous"):
        """同步检测：限流 → 缓存 → 推理。返回 (http_status, payload)。"""
        self._count("requests")
        if not self.limiter.allow(client_id):
            self._count("rate_limited")
            return 429, {"error": "请求过于频繁，请稍后再试",
                         "retry_after": round(self.limiter.retry_after(client_id), 2)}

        target = self.normalize(url)
        if not target:
            return 400, {"error": "URL 为空"}

        cached = self.cache.get(target)
        if cached is not None:
            self._count("cache_hits")
            payload = dict(cached)
            payload["cached"] = True
            return 200, payload

        try:
            pred = self.predictor.predict(target, allow_render=self.allow_render)
        except Exception as exc:
            self._count("errors")
            log.exception("predict failed: %s", target)
            return 500, {"error": f"检测失败：{exc}"}

        if pred.error:
            return 400, {"error": pred.error, "url": target}

        self._count("predictions")
        payload = self._serialize(pred)
        self.cache.set(target, payload)
        payload["cached"] = False
        return 200, payload

    def _analyze_payload(self, url, client_id):
        status, body = self.analyze(url, client_id)
        payload = dict(body)
        payload["_status"] = status
        return payload

    def submit(self, url, client_id="anonymous"):
        if not self.limiter.allow(client_id):
            self._count("rate_limited")
            return None
        target = self.normalize(url)
        if not target:
            return None
        return self.queue.submit(self._analyze_payload, target, client_id)

    def task(self, task_id):
        return self.queue.get(task_id)

    def health(self):
        model_version = None
        if self._predictor is not None:
            model_version = (self._predictor.meta or {}).get("model_version")
        else:
            # 未加载模型时也不阻塞健康检查：直接读元数据文件
            try:
                import json as _json
                import config as _config
                with open(_config.META_FILE, encoding="utf-8") as f:
                    model_version = _json.load(f).get("model_version")
            except Exception:
                model_version = None
        return {
            "status": "ok",
            "uptime_seconds": round(time.time() - self.started_at, 1),
            "model_version": model_version,
            "counters": dict(self.counters),
            "cache": self.cache.stats(),
            "queue": self.queue.stats(),
        }

    def dump_metrics(self):
        return json.dumps(self.health(), ensure_ascii=False)
