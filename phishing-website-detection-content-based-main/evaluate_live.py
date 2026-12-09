"""在线评估：用新推理链路（安全采集 + 校准概率 + 风险分级）跑实时样本。

用法
----
    .venv/bin/python evaluate_live.py                       # 静态抓取
    .venv/bin/python evaluate_live.py --render-sample 20     # 额外对比动态渲染
    .venv/bin/python evaluate_live.py --limit 200 --legit 200

输出
----
    results/live_eval.csv            逐条明细
    results/live_eval_summary.json   汇总指标
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import os
from urllib.parse import urlsplit

import pandas as pd

import config

OPENPHISH_FEED = "feed_cache.txt"


def load_feed(limit):
    with open(OPENPHISH_FEED, encoding="utf-8", errors="ignore") as f:
        urls = [ln.strip() for ln in f if ln.strip().startswith(("http://", "https://"))]
    urls = sorted(set(urls))
    if len(urls) > limit:
        step = len(urls) / limit
        urls = [urls[int(i * step)] for i in range(limit)]
    return urls


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--legit", type=int, default=120)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--render-sample", type=int, default=0,
                    help="额外用动态渲染跑多少条钓鱼样本做对比")
    args = ap.parse_args()

    from predictor import Predictor
    predictor = Predictor()

    phish_urls = load_feed(args.limit)
    legit_df = pd.read_csv(config.DATA_AUGMENT).sample(
        n=min(args.legit, len(pd.read_csv(config.DATA_AUGMENT))), random_state=7)
    legit_urls = legit_df["URL"].astype(str).tolist()

    def run(url, allow_render=False):
        res = predictor.predict(url, allow_render=allow_render)
        return {
            "url": url,
            "error": res.error or "",
            "final_url": res.final_url,
            "probability": res.probability,
            "risk_level": res.risk_level,
            "content_ok": int(res.content_ok),
            "renderer": int(res.used_renderer),
            "redirects": res.redirects,
            "rules": "；".join(res.rule_reasons),
            "cert_age_days": res.cert_age_days,
            "elapsed_ms": res.elapsed_ms,
        }

    rows = []
    with futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(run, u): ("phishing", u) for u in phish_urls}
        futs.update({pool.submit(run, u): ("legit", u) for u in legit_urls})
        done = 0
        for fut in futures.as_completed(futs):
            label, url = futs[fut]
            try:
                r = fut.result()
            except Exception as exc:
                r = {"url": url, "error": str(exc), "probability": None,
                     "risk_level": "error", "content_ok": 0, "renderer": 0,
                     "redirects": 0, "rules": "", "cert_age_days": None,
                     "final_url": "", "elapsed_ms": 0}
            r["label"] = label
            rows.append(r)
            done += 1
            if done % 50 == 0:
                print(f"  已处理 {done}/{len(futs)}", flush=True)

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join("results", "live_eval.csv"), index=False, encoding="utf-8-sig")

    ok = df[df["probability"].notna()].copy()
    ph = ok[ok.label == "phishing"]
    lg = ok[ok.label == "legit"]

    summary = {
        "model_version": predictor.meta.get("model_version"),
        "phishing_total": int(len(ph)),
        "phishing_fetched": int((ph["error"] == "").sum()),
        "legit_total": int(len(lg)),
        "legit_fetched": int((lg["error"] == "").sum()),
        "detection_rate@0.5": float((ph["probability"] >= 0.5).mean()) if len(ph) else None,
        "detection_rate_high(策略阈值)": float((ph["risk_level"] == "high").mean()) if len(ph) else None,
        "detection_rate_uncertain": float((ph["risk_level"] == "uncertain").mean()) if len(ph) else None,
        "false_positive_rate@0.5": float((lg["probability"] >= 0.5).mean()) if len(lg) else None,
        "false_positive_rate_high(策略阈值)": float((lg["risk_level"] == "high").mean()) if len(lg) else None,
        "avg_elapsed_ms": float(df["elapsed_ms"].mean()),
    }

    # 动态渲染对比（可选）
    if args.render_sample > 0:
        sub = phish_urls[:args.render_sample]
        with futures.ThreadPoolExecutor(max_workers=4) as pool:
            rrows = [pool.submit(run, u, True) for u in sub]
            rr = pd.DataFrame([f.result() for f in futures.as_completed(rrows)])
        summary["render_sample"] = {
            "n": int(len(rr)),
            "renderer_used": int((rr["renderer"] == 1).sum()),
            "detection_rate@0.5": float((rr["probability"] >= 0.5).mean()),
            "avg_elapsed_ms": float(rr["elapsed_ms"].mean()),
        }
        rr.to_csv(os.path.join("results", "live_eval_render.csv"), index=False,
                  encoding="utf-8-sig")

    with open(os.path.join("results", "live_eval_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
