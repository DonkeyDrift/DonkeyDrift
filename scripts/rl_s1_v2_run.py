#!/usr/bin/env python3
"""M5 S1 v2 预注册实验执行编排器(锁定于 docs/arch/rl-m5-s1-prereg-v2.md 后运行)。

与 v1 产物完全隔离:
- 输出根目录 outputs/s1_v2_runs/,正式训练目录 outputs/rl_runs/s1v2_<arm>_s<seed>;
  不覆盖/不修改 v1 的 outputs/s1_runs 与 s1_* 目录,也不触碰 m5-s1-prereg-v1 / s1_protocol.py。
- BC 热启动使用预注册中已锁定 SHA256 的预训 BC zip(outputs/s1_v2_bc/<arm>/bc.zip),
  启动前强校验 sha256、obs_layout 与 extra.cte_mode='geom',绝不重训或偷换。
- 训练最多 2 个 run 并发(queue.Queue 端口基准槽池分配/归还,重试也从槽池领取端口),
  同 seed 的 B0/B1 配对提交;单 run 外部中断最多 3 次同参重试(移档保留证据 + 15s 退避 +
  train_attempts.jsonl 审计),已完成且参数严格匹配的正式 run 才跳过。
- 选模严格使用 30000 验证集;held-out 严格使用 50000(2 实例 × 12 局),两档互不混用。
- sim 清理由 rl_train/rl_eval 内部按精确子进程 Popen 完成,零 pkill。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import Any, Dict, List

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from donkeydrifter.rl.contract import PolicyContract  # noqa: E402
from donkeydrifter.rl.s1_v2_protocol import (  # noqa: E402
    ARMS, BATCH_SIZE, BUDGET_STEPS, CTEB_DEADBAND_M, CTEB_HUBER_M, CTE_LIMIT_M,
    CURR_HEADING_DEG, CURR_LATERAL_M, DELAYS, ENV_PER_RUN, GEOM_DRIVELINE,
    HELDOUT_EP_PER_INST, HELDOUT_INSTANCES, HELDOUT_SEED_BASE, LOOKAHEAD_JSON,
    LR, MAX_CTE_W, MAX_EPISODE_STEPS, PPO_N_STEPS, PRELOCKED_BC_SHA256,
    PRELOCKED_BC_ZIPS, SEEDS, SIM_MAX_FPS, TARGET_KL, VAL_EPISODES, VAL_SEED_BASE,
    W_PROGRESS, compute_v2_verdict, find_v2_candidates, select_v2_validation_candidate,
    summarize_episodes,
)

PY = sys.executable
DEFAULT_SIM_APP = "/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app"


def _now() -> str:
    return time.strftime("%F %T")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_logged(cmd: List[str], log_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(f"\n===== [{_now()}] CMD: {json.dumps(cmd, ensure_ascii=False)} =====\n")
        fh.flush()
        t0 = time.time()
        p = subprocess.run(cmd, cwd=REPO_ROOT, stdout=fh, stderr=subprocess.STDOUT)
        fh.write(f"===== EXIT {p.returncode} in {time.time() - t0:.1f}s [{_now()}] =====\n")
    if p.returncode != 0:
        raise RuntimeError(f"子进程失败(exit={p.returncode}): {log_path}")


def build_train_cmd_v2(arm: str, seed: int, port_base: int) -> List[str]:
    return [
        PY, "scripts/rl_train.py",
        "--sim-app", DEFAULT_SIM_APP,
        "--port", str(port_base),
        "--run-name", f"s1v2_{arm}_s{seed}",
        "--obs-layout", ARMS[arm],
        "--cte-mode", "geom",
        "--resume", PRELOCKED_BC_ZIPS[arm],
        "--steps", str(BUDGET_STEPS),
        "--envs", str(ENV_PER_RUN),
        "--lr", str(LR),
        "--seed", str(seed),
        "--time-step", "0.05",
        "--ppo-n-steps", str(PPO_N_STEPS),
        "--batch-size", str(BATCH_SIZE),
        "--target-kl", str(TARGET_KL),
        "--sim-max-fps", str(SIM_MAX_FPS),
        "--max-episode-steps", str(MAX_EPISODE_STEPS),
        "--eval-every", "50000",
        "--gate-episodes", "3",
        "--curriculum-lateral", str(CURR_LATERAL_M),
        "--curriculum-heading", str(CURR_HEADING_DEG),
        "--cte-limit", str(CTE_LIMIT_M),
        "--max-cte-w", str(MAX_CTE_W),
        "--cte-deadband-m", str(CTEB_DEADBAND_M),
        "--cte-huber-delta-m", str(CTEB_HUBER_M),
        "--w-progress", str(W_PROGRESS),
        "--cte-anchor", GEOM_DRIVELINE,
        "--lookahead-polyline", LOOKAHEAD_JSON,
    ]


def build_eval_cmd_v2(model_path: str, tag: str, out_dir: str, port: int,
                      seed_base: int, episodes: int, delay: int) -> List[str]:
    # 显式传 reward_cfg 三项 + w_progress,保证 BC 参考与 PPO 模型逐字同奖励配置;
    # obs_layout 与 cte_mode 不显式传,自动取模型 zip 契约(state16_v2/state20_v1 + geom)。
    return [
        PY, "scripts/rl_eval.py",
        "--model", model_path, "--tag", tag, "--out-dir", out_dir,
        "--port", str(port), "--sim-app", DEFAULT_SIM_APP,
        "--episodes", str(episodes), "--spawn-seed-base", str(seed_base),
        "--max-steps", str(MAX_EPISODE_STEPS), "--time-step", "0.05",
        "--cte-limit", str(CTE_LIMIT_M), "--max-cte-w", str(MAX_CTE_W),
        "--curriculum-lateral", str(CURR_LATERAL_M),
        "--curriculum-heading", str(CURR_HEADING_DEG),
        "--cte-anchor", GEOM_DRIVELINE, "--action-delay-steps", str(delay),
        "--sim-max-fps", str(SIM_MAX_FPS),
        "--w-progress", str(W_PROGRESS),
        "--cte-deadband-m", str(CTEB_DEADBAND_M),
        "--cte-huber-delta-m", str(CTEB_HUBER_M),
    ]


# ---------------------------------------------------------------------------
# 阶段 0:预锁定产物强校验(BC zip SHA256 与契约、geom 锚与中心线)
# ---------------------------------------------------------------------------

def stage_precheck() -> Dict[str, Any]:
    rep: Dict[str, Any] = {}
    for arm in ("B0", "B1"):
        p = os.path.join(REPO_ROOT, PRELOCKED_BC_ZIPS[arm])
        if not os.path.exists(p):
            raise FileNotFoundError(f"预锁定 BC zip 不存在: {p}")
        h = _sha256(p)
        if h != PRELOCKED_BC_SHA256[arm]:
            raise RuntimeError(f"{arm} BC zip SHA256 与预注册锁定不符: {h} != {PRELOCKED_BC_SHA256[arm]}")
        c = PolicyContract.read_from_model(p)
        if c is None or c.obs_layout != ARMS[arm] or c.extra.get("cte_mode") != "geom":
            raise RuntimeError(f"{arm} BC zip 契约异常: {c}")
        sum_p = os.path.join(REPO_ROOT, "outputs", "s1_v2_bc", arm, "bc_train_summary.json")
        bc_sum = json.load(open(sum_p, encoding="utf-8")) if os.path.exists(sum_p) else {}
        rep[arm] = {"zip": p, "sha256": h, "obs_layout": c.obs_layout,
                    "val_mse": (bc_sum.get("final_val") or {}).get("val_mse")}
    for doc_p in (os.path.join(REPO_ROOT, GEOM_DRIVELINE), os.path.join(REPO_ROOT, LOOKAHEAD_JSON)):
        if not os.path.exists(doc_p):
            raise FileNotFoundError(f"缺几何文件: {doc_p}")
    anchor_doc = json.load(open(os.path.join(REPO_ROOT, GEOM_DRIVELINE), encoding="utf-8"))
    if anchor_doc.get("format_version") != 3 or anchor_doc.get("cte_mode") != "geom":
        raise RuntimeError("geom 锚文件不是 v3 geom 格式")
    rep["geom_driveline"] = os.path.join(REPO_ROOT, GEOM_DRIVELINE)
    return rep


# ---------------------------------------------------------------------------
# 阶段 1:正式 PPO 训练(最多 2 并发,同 seed 配对;最多 3 次同参重试)
# ---------------------------------------------------------------------------

def _train_v2_done(arm: str, seed: int) -> bool:
    run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1v2_{arm}_s{seed}")
    final_zip = os.path.join(run_dir, "final_model.zip")
    meta_p = os.path.join(run_dir, "train_meta.json")
    if not (os.path.exists(final_zip) and os.path.exists(meta_p)):
        return False
    try:
        meta = json.load(open(meta_p, encoding="utf-8"))
        c = PolicyContract.read_from_model(final_zip)
        return (meta.get("new_steps") == BUDGET_STEPS and meta.get("finished_at")
                and meta.get("target_kl") == TARGET_KL and meta.get("cte_mode") == "geom"
                and meta.get("ppo_n_steps") == PPO_N_STEPS and meta.get("batch_size") == BATCH_SIZE
                and c is not None and c.obs_layout == ARMS[arm]
                and c.extra.get("cte_mode") == "geom" and c.control_dt_s == 0.05)
    except Exception:
        return False


def stage_train(root: str) -> None:
    log_dir = os.path.join(root, "logs")
    os.makedirs(log_dir, exist_ok=True)
    port_pool: queue.Queue = queue.Queue()
    for p in (11000, 11100):
        port_pool.put(p)
    audit_lock = Lock()
    audit_path = os.path.join(root, "train_attempts.jsonl")

    def _one(arm: str, seed: int):
        if _train_v2_done(arm, seed):
            print(f"[{_now()}] SKIP train s1v2_{arm}_s{seed}(完整且预注册参数全匹配)", flush=True)
            return
        run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1v2_{arm}_s{seed}")
        last_err = None
        for attempt in (1, 2, 3):
            port_base = port_pool.get()
            try:
                if os.path.exists(run_dir):
                    tag = "prev_unmatched" if attempt == 1 else f"failed_a{attempt - 1}"
                    backup = run_dir + f"_{tag}_{time.strftime('%Y%m%d_%H%M%S')}"
                    shutil.move(run_dir, backup)
                else:
                    backup = None
                log = os.path.join(log_dir, f"train_{arm}_s{seed}_a{attempt}.log")
                rec = {"arm": arm, "seed": seed, "attempt": attempt, "port_base": port_base,
                       "started_at": _now(), "log": log, "moved_prev_to": backup}
                t0 = time.time()
                try:
                    run_logged(build_train_cmd_v2(arm, seed, port_base), log)
                    if not _train_v2_done(arm, seed):
                        raise RuntimeError(f"训练结束但产物未通过 v2 预注册完整性验收: {run_dir}")
                    rec["status"] = "success"
                    rec["wall_s"] = round(time.time() - t0, 1)
                    with audit_lock:
                        with open(audit_path, "a", encoding="utf-8") as af:
                            af.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    print(f"[{_now()}] DONE train s1v2_{arm}_s{seed} (attempt {attempt})", flush=True)
                    return
                except Exception as e:
                    last_err = e
                    rec["status"] = "failed"
                    rec["error"] = f"{type(e).__name__}: {e}"
                    rec["wall_s"] = round(time.time() - t0, 1)
                    with audit_lock:
                        with open(audit_path, "a", encoding="utf-8") as af:
                            af.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    print(f"[{_now()}] train s1v2_{arm}_s{seed} attempt {attempt} 失败: {e}", flush=True)
                    if attempt < 3:
                        time.sleep(15.0)
            finally:
                port_pool.put(port_base)
        raise RuntimeError(f"train s1v2_{arm}_s{seed} 连续 3 次失败: {last_err}")

    tasks = [(arm, s) for s in SEEDS for arm in ("B0", "B1")]  # 同 seed 两臂配对
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(_one, arm, s) for arm, s in tasks]
        for f in futs:
            f.result()


# ---------------------------------------------------------------------------
# 阶段 2:验证集选模(30000 系,两档规则;最多 8 个独立 sim 并发,槽池防端口冲突)
# ---------------------------------------------------------------------------

def stage_select(root: str) -> None:
    val_out = os.path.join(root, "val_eval")
    os.makedirs(val_out, exist_ok=True)
    ports = [12000 + 100 * i for i in range(8)]
    port_pool: queue.Queue = queue.Queue()
    for p in ports:
        port_pool.put(p)

    jobs = []
    for arm in ("B0", "B1"):
        for s in SEEDS:
            run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1v2_{arm}_s{s}")
            cands = find_v2_candidates(run_dir)
            if not cands:
                raise RuntimeError(f"run 无候选模型: {run_dir}")
            for idx, cand in enumerate(cands):
                tag = f"v2val_{arm}_s{s}_c{idx}"
                out_json = os.path.join(val_out, f"eval_{tag}.json")
                jobs.append((idx, cand, tag, out_json))

    def _job(j):
        idx, cand, tag, out_json = j
        need = True
        if os.path.exists(out_json):
            try:
                doc = json.load(open(out_json, encoding="utf-8"))
                if os.path.abspath(doc.get("model", "")) == os.path.abspath(cand["path"]):
                    need = False
            except Exception:
                need = True
        if need:
            port = port_pool.get()
            try:
                cmd = build_eval_cmd_v2(cand["path"], tag, val_out, port, VAL_SEED_BASE, VAL_EPISODES, 0)
                run_logged(cmd, os.path.join(root, "logs", f"eval_{tag}.log"))
            finally:
                port_pool.put(port)
        doc = json.load(open(out_json, encoding="utf-8"))
        return idx, {**cand, **summarize_episodes(doc["episodes_detail"]), "val_json": out_json}

    with ThreadPoolExecutor(max_workers=len(ports)) as ex:
        for _ in ex.map(_job, jobs):
            pass

    summary = {}
    for arm in ("B0", "B1"):
        for s in SEEDS:
            run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1v2_{arm}_s{s}")
            cands = find_v2_candidates(run_dir)
            scored = []
            for idx, cand in enumerate(cands):
                tag = f"v2val_{arm}_s{s}_c{idx}"
                out_json = os.path.join(val_out, f"eval_{tag}.json")
                doc = json.load(open(out_json, encoding="utf-8"))
                scored.append({**cand, **summarize_episodes(doc["episodes_detail"]), "val_json": out_json})
            best = select_v2_validation_candidate(scored)
            dst = os.path.join(run_dir, "selected_model.zip")
            shutil.copy2(best["path"], dst)
            c = PolicyContract.read_from_model(dst)
            if c is not None:
                c.attach_to_sb3_zip(dst)
            rep = {"run_name": f"s1v2_{arm}_s{s}", "candidates": scored, "selected": best,
                   "selected_zip": dst, "selected_sha256": _sha256(dst)}
            with open(os.path.join(run_dir, "selection.json"), "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
            summary[rep["run_name"]] = {
                "selected_source": best["source"], "selected_ckpt_step": best["ckpt_step"],
                "val_mean_ep_rew": best["mean_ep_rew"], "val_step_budget_rate": best["step_budget_rate"],
                "val_offtrack_rate": best["offtrack_rate"], "val_terminated_rate": best["terminated_rate"],
                "sha256": rep["selected_sha256"]}
    with open(os.path.join(root, "selection_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"[{_now()}] v2 选模完成: {json.dumps(summary, ensure_ascii=False)}", flush=True)


# ---------------------------------------------------------------------------
# 阶段 3:held-out(50000 系)与延迟扫描 + 纯 BC 参考(只作参照不进判定)
# ---------------------------------------------------------------------------

def _eval_valid_cached(out_json: str, model_zip: str, d: int, seed_base: int) -> bool:
    if not os.path.exists(out_json):
        return False
    try:
        doc = json.load(open(out_json, encoding="utf-8"))
        return (os.path.abspath(doc.get("model", "")) == os.path.abspath(model_zip)
                and doc.get("eval_perturbation", {}).get("action_delay_steps") == d
                and doc.get("eval_setup", {}).get("spawn_seed_base") == seed_base
                and doc.get("reward_cfg", {}).get("w_progress") == W_PROGRESS
                and len(doc.get("episodes_detail", [])) == HELDOUT_EP_PER_INST)
    except Exception:
        return False


def stage_heldout(root: str) -> None:
    ho_out = os.path.join(root, "heldout_eval")
    os.makedirs(ho_out, exist_ok=True)
    ports = [13000 + 100 * i for i in range(6)]
    port_pool: queue.Queue = queue.Queue()
    for p in ports:
        port_pool.put(p)

    jobs = []
    for arm in ("B0", "B1"):
        for s in SEEDS:
            model_zip = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1v2_{arm}_s{s}", "selected_model.zip")
            if not os.path.exists(model_zip):
                raise RuntimeError(f"缺 selected_model.zip(先跑 select): {model_zip}")
            for d in DELAYS:
                for inst in range(1, HELDOUT_INSTANCES + 1):
                    tag = f"v2ho_{arm}_s{s}_d{d}_i{inst}"
                    out_json = os.path.join(ho_out, f"eval_{tag}.json")
                    jobs.append((model_zip, tag, out_json, d, seed := HELDOUT_SEED_BASE))
    # BC 纯基线参考(d=0,同 50000 种子/同奖励,只记录不作门)
    for arm in ("B0", "B1"):
        bc_zip = os.path.join(REPO_ROOT, PRELOCKED_BC_ZIPS[arm])
        for inst in range(1, HELDOUT_INSTANCES + 1):
            tag = f"v2ho_bcref_{arm}_i{inst}"
            out_json = os.path.join(ho_out, f"eval_{tag}.json")
            jobs.append((bc_zip, tag, out_json, 0, HELDOUT_SEED_BASE))

    def _job(j):
        model_zip, tag, out_json, d, seed_base = j
        if not _eval_valid_cached(out_json, model_zip, d, seed_base):
            port = port_pool.get()
            try:
                cmd = build_eval_cmd_v2(model_zip, tag, ho_out, port, seed_base, HELDOUT_EP_PER_INST, d)
                run_logged(cmd, os.path.join(root, "logs", f"eval_{tag}.log"))
            finally:
                port_pool.put(port)
        print(f"[{_now()}] heldout done {tag}", flush=True)

    with ThreadPoolExecutor(max_workers=len(ports)) as ex:
        futs = [ex.submit(_job, j) for j in jobs]
        for f in futs:
            f.result()

    agg: Dict[str, Any] = {"B0": {}, "B1": {}}
    for arm in ("B0", "B1"):
        for s in SEEDS:
            agg[arm][str(s)] = {}
            for d in DELAYS:
                eps = []
                inst_rews = []
                for inst in range(1, HELDOUT_INSTANCES + 1):
                    tag = f"v2ho_{arm}_s{s}_d{d}_i{inst}"
                    doc = json.load(open(os.path.join(ho_out, f"eval_{tag}.json"), encoding="utf-8"))
                    eps.extend(doc["episodes_detail"])
                    inst_rews.append(doc["summary"]["mean_ep_rew"])
                s_sum = summarize_episodes(eps)
                s_sum["instance_mean_ep_rews"] = inst_rews
                agg[arm][str(s)][str(d)] = s_sum
    bc_ref = {}
    for arm in ("B0", "B1"):
        eps = []
        for inst in range(1, HELDOUT_INSTANCES + 1):
            tag = f"v2ho_bcref_{arm}_i{inst}"
            doc = json.load(open(os.path.join(ho_out, f"eval_{tag}.json"), encoding="utf-8"))
            eps.extend(doc["episodes_detail"])
        bc_ref[arm] = summarize_episodes(eps)
    with open(os.path.join(root, "heldout_summary.json"), "w", encoding="utf-8") as f:
        json.dump(agg, f, ensure_ascii=False, indent=2)
    with open(os.path.join(root, "bc_reference.json"), "w", encoding="utf-8") as f:
        json.dump(bc_ref, f, ensure_ascii=False, indent=2)


def stage_verdict(root: str) -> Dict[str, Any]:
    raw = json.load(open(os.path.join(root, "heldout_summary.json"), encoding="utf-8"))
    ho = {"B0": {}, "B1": {}}
    for arm in ("B0", "B1"):
        for s_str, dmap in raw[arm].items():
            ho[arm][int(s_str)] = {int(d_str): v for d_str, v in dmap.items()}
    verdict = compute_v2_verdict(ho)
    bc_ref_p = os.path.join(root, "bc_reference.json")
    if os.path.exists(bc_ref_p):
        verdict["bc_reference_only_not_gate"] = json.load(open(bc_ref_p, encoding="utf-8"))
    with open(os.path.join(root, "s1_v2_verdict.json"), "w", encoding="utf-8") as f:
        json.dump(verdict, f, ensure_ascii=False, indent=2)
    print(json.dumps(verdict, ensure_ascii=False, indent=2), flush=True)
    return verdict


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stage", choices=["all", "precheck", "train", "select", "heldout", "verdict"], default="all")
    ap.add_argument("--root", default="outputs/s1_v2_runs")
    args = ap.parse_args()
    root = args.root
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)

    stages = (["precheck", "train", "select", "heldout", "verdict"] if args.stage == "all" else [args.stage])
    for st in stages:
        print(f"\n========== [{_now()}] V2 STAGE {st} BEGIN ==========", flush=True)
        if st == "precheck":
            rep = stage_precheck()
            with open(os.path.join(root, "precheck_report.json"), "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
        elif st == "train":
            stage_train(root)
        elif st == "select":
            stage_select(root)
        elif st == "heldout":
            stage_heldout(root)
        elif st == "verdict":
            stage_verdict(root)
        print(f"========== [{_now()}] V2 STAGE {st} END ==========\n", flush=True)


if __name__ == "__main__":
    main()
