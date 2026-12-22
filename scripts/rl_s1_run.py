#!/usr/bin/env python3
"""M5 S1 预注册实验执行编排器(锁定于 docs/arch/rl-m5-s1-prereg.md 后运行)。

阶段(bc → train → select → heldout → verdict):
- 支持 --stage 单跑某阶段或 all 串跑;断点续跑(已验证产物自动跳过;不完整训练目录
  移档为 *_incomplete_<ts> 保留证据而非删除)。
- 训练按 (seed, arm) 排序,使同 seed 的 B0/B1 两臂在 2 个并发槽中相邻/同批运行,减少
  机器负载时段偏差;每 run --envs 4,槽端口基准 11000/11100。
- 所有并发子任务从 queue.Queue 领取独立端口基准(评测每个 sim 只占 port 与 port+1,
  槽基准间隔 100),归还后才可被下一个任务复用——结构性杜绝端口互撞。
- 子进程输出全部落文件句柄(stdout=log_fh, stderr=STDOUT),不用未消费的 PIPE,杜绝
  管道缓冲满导致死锁;sim 清理由各 rl_train/rl_eval 脚本内部按精确子进程 Popen 完成。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(_SCRIPTS_DIR)
sys.path.insert(0, REPO_ROOT)

from donkeydrifter.rl.contract import PolicyContract  # noqa: E402
from donkeydrifter.rl.s1_protocol import (  # noqa: E402
    ABS_OFFTRACK_MEAN_MAX, ARMS, BATCH_SIZE, BUDGET_STEPS, CTEB_DEADBAND_M,
    CTEB_HUBER_M, CTE_LIMIT_M, CURR_HEADING_DEG, CURR_LATERAL_M, DELAYS,
    ENV_PER_RUN, HELDOUT_EP_PER_INST, HELDOUT_INSTANCES, HELDOUT_SEED_BASE, LR,
    MAX_CTE_W, MAX_EPISODE_STEPS, PPO_N_STEPS, SEEDS, SIM_MAX_FPS, VAL_EPISODES,
    VAL_SEED_BASE, compute_verdict, select_validation_candidate, summarize_episodes,
)

PY = sys.executable
DEFAULT_SIM_APP = "/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app"
DRIVELINE = "docs/arch/rl-m4-driveline.json"
LOOKAHEAD_JSON = "docs/arch/rl-m4-centerline.json"
DATA_BY_ARM = {"B0": "outputs/bc_data_s1_16_v2", "B1": "outputs/bc_data_s1_20_v1"}
BC_ROOT_NAME = "bc"
SELECTED_NAME = "selected_model.zip"


def _now() -> str:
    return time.strftime("%F %T")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_logged(cmd: List[str], log_path: str, dry_run: bool = False) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    print(f"[{_now()}] RUN (log={log_path}): " + " ".join(cmd[:8]) + " ...", flush=True)
    if dry_run:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write("DRY_RUN " + json.dumps(cmd, ensure_ascii=False) + "\n")
        return
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(f"\n===== [{_now()}] CMD: {json.dumps(cmd, ensure_ascii=False)} =====\n")
        fh.flush()
        t0 = time.time()
        proc = subprocess.run(cmd, cwd=REPO_ROOT, stdout=fh, stderr=subprocess.STDOUT)
        fh.write(f"===== EXIT {proc.returncode} in {time.time() - t0:.1f}s [{_now()}] =====\n")
    if proc.returncode != 0:
        raise RuntimeError(f"子进程失败(exit={proc.returncode}),日志: {log_path}")


def build_bc_cmd(arm: str, out_prefix: str) -> List[str]:
    return [
        PY, "scripts/bc_train.py", "--data", DATA_BY_ARM[arm], "--mode", "state",
        "--epochs", "25", "--lr", "3e-4", "--batch", "256", "--hard-oversample", "0.3",
        "--seed", "0", "--time-step", "0.05", "--obs-layout", ARMS[arm],
        "--out", out_prefix,
    ]


def build_train_cmd(arm: str, seed: int, port_base: int) -> List[str]:
    bc_zip = f"outputs/s1_runs/bc_{arm}/bc.zip"
    return [
        PY, "scripts/rl_train.py",
        "--sim-app", DEFAULT_SIM_APP,
        "--port", str(port_base),
        "--run-name", f"s1_{arm}_s{seed}",
        "--obs-layout", ARMS[arm],
        "--resume", bc_zip,
        "--steps", str(BUDGET_STEPS),
        "--envs", str(ENV_PER_RUN),
        "--lr", str(LR),
        "--seed", str(seed),
        "--time-step", "0.05",
        "--ppo-n-steps", str(PPO_N_STEPS),
        "--batch-size", str(BATCH_SIZE),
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
        "--cte-anchor", DRIVELINE,
        "--lookahead-polyline", LOOKAHEAD_JSON,
    ]


def build_eval_cmd(model_path: str, tag: str, out_dir: str, port: int,
                   seed_base: int, episodes: int, delay: int) -> List[str]:
    return [
        PY, "scripts/rl_eval.py",
        "--model", model_path, "--tag", tag, "--out-dir", out_dir,
        "--port", str(port), "--sim-app", DEFAULT_SIM_APP,
        "--episodes", str(episodes), "--spawn-seed-base", str(seed_base),
        "--max-steps", str(MAX_EPISODE_STEPS), "--time-step", "0.05",
        "--cte-limit", str(CTE_LIMIT_M), "--max-cte-w", str(MAX_CTE_W),
        "--curriculum-lateral", str(CURR_LATERAL_M),
        "--curriculum-heading", str(CURR_HEADING_DEG),
        "--cte-anchor", DRIVELINE, "--action-delay-steps", str(delay),
        "--sim-max-fps", str(SIM_MAX_FPS),
    ]


# ---------------------------------------------------------------------------
# 阶段 1:BC 热启动模型(每臂一份)
# ---------------------------------------------------------------------------

def stage_bc(root: str, dry_run: bool = False) -> Dict[str, Any]:
    os.makedirs(root, exist_ok=True)
    summary = {}
    for arm in ("B0", "B1"):
        out_prefix = os.path.join(root, f"bc_{arm}", BC_ROOT_NAME)
        zip_path = out_prefix + ".zip"
        sum_path = os.path.join(os.path.dirname(out_prefix), "bc_train_summary.json")
        need = True
        if os.path.exists(zip_path) and os.path.exists(sum_path) and not dry_run:
            doc = json.load(open(sum_path, encoding="utf-8"))
            c = PolicyContract.read_from_model(zip_path)
            if (doc.get("self_check", {}).get("pass") and doc.get("self_check", {}).get("contract_match")
                    and c is not None and c.obs_layout == ARMS[arm]):
                need = False
        if need:
            log = os.path.join(root, "logs", f"bc_{arm}.log")
            run_logged(build_bc_cmd(arm, out_prefix), log, dry_run=dry_run)
        if not dry_run:
            doc = json.load(open(sum_path, encoding="utf-8"))
            c = PolicyContract.read_from_model(zip_path)
            assert doc["self_check"]["pass"] and doc["self_check"]["contract_match"], f"{arm} BC 自检未过"
            assert c is not None and c.obs_layout == ARMS[arm]
            summary[arm] = {"zip": os.path.abspath(zip_path), "obs_layout": c.obs_layout,
                            "final_val": doc["final_val"], "self_check": doc["self_check"]}
    if not dry_run:
        with open(os.path.join(root, "bc_summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
    return summary


# ---------------------------------------------------------------------------
# 阶段 2:PPO 训练(2 并发,同 seed 两臂配对调度)
# ---------------------------------------------------------------------------

def _train_run_done(arm: str, seed: int) -> bool:
    run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1_{arm}_s{seed}")
    final_zip = os.path.join(run_dir, "final_model.zip")
    meta_p = os.path.join(run_dir, "train_meta.json")
    if not (os.path.exists(final_zip) and os.path.exists(meta_p)):
        return False
    try:
        meta = json.load(open(meta_p, encoding="utf-8"))
        c = PolicyContract.read_from_model(final_zip)
        return (meta.get("new_steps") == BUDGET_STEPS
                and meta.get("finished_at") and c is not None
                and c.obs_layout == ARMS[arm] and c.control_dt_s == 0.05)
    except Exception:
        return False


def _train_with_retry(arm: str, seed: int, root: str, log_dir: str,
                      run_cmd_fn, is_done_fn, move_fn=None, sleep_fn=None,
                      max_attempts: int = 3, max_log_keep: int = 3) -> None:
    """单 run 最多 max_attempts 次同参重试(应对外部 Dock/人工误关 sim 等非模型故障)。

    - 失败尝试目录移档为 *_failed_a<attempt>_<ts>(移档不删除,保留 crash 档与证据);
    - 每次尝试之间 sleep 退避(sleep_fn 可注入便于单测);
    - 审计逐条写 root/train_attempts.jsonl;超过 max_attempts 仍失败则 loud 抛错。
    只重跑「未产出合格完整产物」的 run,绝不覆盖已完成合格的同 seed 模型;
    重跑参数完全由 build_train_cmd 决定(seed/预算/课程/奖励与预注册逐字一致)。
    """
    import time as _time
    move_fn = move_fn or shutil.move
    sleep_fn = sleep_fn or _time.sleep
    audit_path = os.path.join(root, "train_attempts.jsonl")
    os.makedirs(os.path.dirname(os.path.abspath(audit_path)), exist_ok=True)
    run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1_{arm}_s{seed}")
    last_err: Optional[Exception] = None

    for attempt in range(1, max_attempts + 1):
        t0 = _time.time()
        rec: Dict[str, Any] = {"arm": arm, "seed": seed, "attempt": attempt,
                               "started_at": _now(), "run_dir": run_dir}
        if os.path.exists(run_dir):
            backup = run_dir + f"_failed_a{attempt - 1}_{time.strftime('%Y%m%d_%H%M%S')}" \
                if attempt > 1 else run_dir + f"_prev_failed_{time.strftime('%Y%m%d_%H%M%S')}"
            shutil.move(run_dir, backup)
            rec["moved_prev_dir_to"] = backup
        log = os.path.join(log_dir, f"train_{arm}_s{seed}_a{attempt}.log")
        rec["log"] = log
        port_base = 11000  # 串行执行:每次固定使用 11000 基准端口块(内部步长 3/+50/+60 互不重叠)
        try:
            run_cmd_fn(build_train_cmd(arm, seed, port_base), log)
            if not is_done_fn(arm, seed):
                raise RuntimeError(f"训练子进程退出但产物未达 300k 契约验收: {run_dir}")
            rec["status"] = "success"
            rec["wall_s"] = round(_time.time() - t0, 1)
            with open(audit_path, "a", encoding="utf-8") as af:
                af.write(json.dumps(rec, ensure_ascii=False) + "\n")
            return
        except Exception as e:
            last_err = e
            rec["status"] = "failed"
            rec["error"] = f"{type(e).__name__}: {e}"
            rec["wall_s"] = round(_time.time() - t0, 1)
            with open(audit_path, "a", encoding="utf-8") as af:
                af.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"[{_now()}] train {arm} s{seed} attempt {attempt} 失败: {e}", flush=True)
            if attempt < max_attempts:
                sleep_fn(15.0)
    raise RuntimeError(f"train {arm} s{seed} 连续 {max_attempts} 次失败: {last_err}")


def stage_train(root: str, dry_run: bool = False) -> None:
    """串行相邻执行(符合预注册「全局最多 2 个并发」即 ≤2):减小 Dock 上同时存在的 sim 图标数
    与机器峰值负载;sync 物理轨迹与墙钟速度无关,串行不影响同 seed 确定性训练语义。"""
    log_dir = os.path.join(root, "logs")
    os.makedirs(log_dir, exist_ok=True)
    tasks = [(arm, s) for s in SEEDS for arm in ("B0", "B1")]  # 同 seed 两臂相邻调度
    for arm, seed in tasks:
        if not dry_run and _train_run_done(arm, seed):
            print(f"[{_now()}] SKIP train s1_{arm}_s{seed}(已完成 300k 且契约匹配)", flush=True)
            continue
        if dry_run:
            run_logged(build_train_cmd(arm, seed, 11000),
                       os.path.join(log_dir, f"train_{arm}_s{seed}.log"), dry_run=True)
            continue
        _train_with_retry(
            arm, seed, root, log_dir,
            run_cmd_fn=lambda cmd, log: run_logged(cmd, log),
            is_done_fn=_train_run_done)
        print(f"[{_now()}] DONE train s1_{arm}_s{seed}", flush=True)


# ---------------------------------------------------------------------------
# 阶段 3:验证集选模(seed 30000+,与 held-out 50000+ 严格分离)
# ---------------------------------------------------------------------------

def find_candidates(run_dir: str) -> List[Dict[str, Any]]:
    cands: List[Dict[str, Any]] = []
    seen = set()

    def _add(path: str, source: str, ckpt_step: int):
        if not os.path.exists(path):
            return
        rp = os.path.realpath(path)
        if rp in seen:
            return
        seen.add(rp)
        cands.append({"path": os.path.abspath(path), "source": source, "ckpt_step": int(ckpt_step)})

    meta_p = os.path.join(run_dir, "train_meta.json")
    final_steps = 300000
    if os.path.exists(meta_p):
        final_steps = int(json.load(open(meta_p, encoding="utf-8")).get("new_steps", 300000))
    _add(os.path.join(run_dir, "final_model.zip"), "final_model", final_steps)

    ckpt_dir = os.path.join(run_dir, "ckpt")
    ckpts = []
    if os.path.isdir(ckpt_dir):
        for fn in os.listdir(ckpt_dir):
            m = re.fullmatch(r"ppo_(\d+)_steps\.zip", fn)
            if m:
                ckpts.append((int(m.group(1)), os.path.join(ckpt_dir, fn)))
    for target in (150_000, 250_000):
        if ckpts:
            best_n, best_p = min(ckpts, key=lambda item: abs(item[0] - target))
            _add(best_p, f"ckpt_near_{target}", best_n)

    gate_p = os.path.join(run_dir, "eval_gate.json")
    if os.path.exists(gate_p):
        hist = json.load(open(gate_p, encoding="utf-8"))
        snaps = [h for h in hist if h.get("snapshot")]
        if snaps:
            snap_dir = str(snaps[-1]["snapshot"])
            m = re.search(r"(\d+)", snap_dir)
            st = int(m.group(1)) if m else 0
            _add(os.path.join(run_dir, snap_dir, "model.zip"), "eval_gate_last_best", st)
    return cands


def stage_select(root: str, dry_run: bool = False) -> None:
    val_out = os.path.join(root, "val_eval")
    os.makedirs(val_out, exist_ok=True)
    port_pool: queue.Queue = queue.Queue()
    for p in (12000, 12100, 12200, 12300):
        port_pool.put(p)

    run_cands: Dict[str, List[Dict[str, Any]]] = {}
    jobs = []
    for arm in ("B0", "B1"):
        for s in SEEDS:
            rname = f"s1_{arm}_s{s}"
            run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", rname)
            if dry_run and not os.path.exists(run_dir):
                run_cands[rname] = [{"path": os.path.join(run_dir, "final_model.zip"),
                                     "source": "final_model(dry)", "ckpt_step": 300000}]
            else:
                run_cands[rname] = find_candidates(run_dir)
            cands = run_cands[rname]
            if not cands:
                raise RuntimeError(f"run 无候选模型: {run_dir}")
            for idx, cand in enumerate(cands):
                tag = f"val_{arm}_s{s}_c{idx}"
                out_json = os.path.join(val_out, f"eval_{tag}.json")
                jobs.append((arm, s, run_dir, idx, cand, tag, out_json))

    def _job(j):
        arm, s, run_dir, idx, cand, tag, out_json = j
        need = True
        if os.path.exists(out_json) and not dry_run:
            try:
                doc = json.load(open(out_json, encoding="utf-8"))
                if os.path.abspath(doc.get("model", "")) == os.path.abspath(cand["path"]):
                    need = False
            except Exception:
                need = True
        if need:
            port = port_pool.get()
            try:
                cmd = build_eval_cmd(cand["path"], tag, val_out, port,
                                     VAL_SEED_BASE, VAL_EPISODES, 0)
                log = os.path.join(root, "logs", f"eval_{tag}.log")
                run_logged(cmd, log, dry_run=dry_run)
            finally:
                port_pool.put(port)

    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_job, j) for j in jobs]
        for f in futs:
            f.result()

    if not dry_run:
        # 按 run 精确分组汇总(避免跨 run 候选索引覆盖问题):
        sel_report = {}
        for arm in ("B0", "B1"):
            for s in SEEDS:
                run_dir = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1_{arm}_s{s}")
                cands = find_candidates(run_dir)
                scored = []
                for idx, cand in enumerate(cands):
                    tag = f"val_{arm}_s{s}_c{idx}"
                    out_json = os.path.join(val_out, f"eval_{tag}.json")
                    doc = json.load(open(out_json, encoding="utf-8"))
                    s_sum = summarize_episodes(doc["episodes_detail"])
                    scored.append({**cand, **s_sum, "val_json": out_json})
                best = select_validation_candidate(scored)
                dst = os.path.join(run_dir, SELECTED_NAME)
                shutil.copy2(best["path"], dst)
                c = PolicyContract.read_from_model(dst)
                if c is not None:
                    c.attach_to_sb3_zip(dst)
                rep = {"run_name": f"s1_{arm}_s{s}", "candidates": scored, "selected": best,
                       "selected_zip": dst, "selected_sha256": _sha256(dst)}
                with open(os.path.join(run_dir, "selection.json"), "w", encoding="utf-8") as f:
                    json.dump(rep, f, ensure_ascii=False, indent=2)
                sel_report[rep["run_name"]] = {"selected_source": best["source"],
                                              "mean_ep_rew_val": best["mean_ep_rew"],
                                              "sha256": rep["selected_sha256"]}
        with open(os.path.join(root, "selection_summary.json"), "w", encoding="utf-8") as f:
            json.dump(sel_report, f, ensure_ascii=False, indent=2)
        print(f"[{_now()}] 选模完成: {json.dumps(sel_report, ensure_ascii=False)}", flush=True)


# ---------------------------------------------------------------------------
# 阶段 4:held-out(d=0,1,2 × 2 重拉实例 × 12 局,seed 50000+)
# ---------------------------------------------------------------------------

def stage_heldout(root: str, dry_run: bool = False) -> None:
    ho_out = os.path.join(root, "heldout_eval")
    os.makedirs(ho_out, exist_ok=True)
    port_pool: queue.Queue = queue.Queue()
    for p in (13000, 13100, 13200, 13300):
        port_pool.put(p)

    jobs = []
    for arm in ("B0", "B1"):
        for s in SEEDS:
            model_zip = os.path.join(REPO_ROOT, "outputs", "rl_runs", f"s1_{arm}_s{s}", SELECTED_NAME)
            if not dry_run and not os.path.exists(model_zip):
                raise RuntimeError(f"缺 selected_model.zip(先跑 select): {model_zip}")
            for d in DELAYS:
                for inst in range(1, HELDOUT_INSTANCES + 1):
                    tag = f"ho_{arm}_s{s}_d{d}_i{inst}"
                    out_json = os.path.join(ho_out, f"eval_{tag}.json")
                    jobs.append((arm, s, d, inst, model_zip, tag, out_json))

    def _job(j):
        arm, s, d, inst, model_zip, tag, out_json = j
        need = True
        if os.path.exists(out_json) and not dry_run:
            try:
                doc = json.load(open(out_json, encoding="utf-8"))
                if (os.path.abspath(doc.get("model", "")) == os.path.abspath(model_zip)
                        and doc.get("eval_perturbation", {}).get("action_delay_steps") == d
                        and doc.get("eval_setup", {}).get("spawn_seed_base") == HELDOUT_SEED_BASE
                        and len(doc.get("episodes_detail", [])) == HELDOUT_EP_PER_INST):
                    need = False
            except Exception:
                need = True
        if need:
            port = port_pool.get()
            try:
                cmd = build_eval_cmd(model_zip, tag, ho_out, port,
                                     HELDOUT_SEED_BASE, HELDOUT_EP_PER_INST, d)
                log = os.path.join(root, "logs", f"eval_{tag}.log")
                run_logged(cmd, log, dry_run=dry_run)
            finally:
                port_pool.put(port)
        print(f"[{_now()}] heldout done {tag}", flush=True)

    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_job, j) for j in jobs]
        for f in futs:
            f.result()

    if not dry_run:
        agg: Dict[str, Any] = {"B0": {}, "B1": {}}
        per_inst_detail = {}
        for arm in ("B0", "B1"):
            for s in SEEDS:
                agg[arm][str(s)] = {}
                per_inst_detail[f"{arm}_s{s}"] = {}
                for d in DELAYS:
                    eps_all = []
                    inst_means = []
                    for inst in range(1, HELDOUT_INSTANCES + 1):
                        tag = f"ho_{arm}_s{s}_d{d}_i{inst}"
                        doc = json.load(open(os.path.join(ho_out, f"eval_{tag}.json"), encoding="utf-8"))
                        eps_all.extend(doc["episodes_detail"])
                        inst_means.append(doc["summary"]["mean_ep_rew"])
                    s_sum = summarize_episodes(eps_all)
                    s_sum["instance_mean_ep_rews"] = inst_means
                    agg[arm][str(s)][str(d)] = s_sum
                    per_inst_detail[f"{arm}_s{s}"][f"d{d}"] = inst_means
        with open(os.path.join(root, "heldout_summary.json"), "w", encoding="utf-8") as f:
            json.dump(agg, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 阶段 5:三态判定与门判定
# ---------------------------------------------------------------------------

def stage_verdict(root: str) -> Dict[str, Any]:
    raw = json.load(open(os.path.join(root, "heldout_summary.json"), encoding="utf-8"))
    ho: Dict[str, Dict[int, Dict[int, Dict[str, Any]]]] = {"B0": {}, "B1": {}}
    for arm in ("B0", "B1"):
        for s_str, dmap in raw[arm].items():
            ho[arm][int(s_str)] = {int(d_str): v for d_str, v in dmap.items()}
    verdict = compute_verdict(ho)
    verdict["abs_offtrack_max"] = ABS_OFFTRACK_MEAN_MAX
    with open(os.path.join(root, "s1_verdict.json"), "w", encoding="utf-8") as f:
        json.dump(verdict, f, ensure_ascii=False, indent=2)
    print(json.dumps(verdict, ensure_ascii=False, indent=2), flush=True)
    return verdict


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stage", choices=["all", "bc", "train", "select", "heldout", "verdict"], default="all")
    ap.add_argument("--root", default="outputs/s1_runs")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    root = args.root
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)

    stages = (["bc", "train", "select", "heldout", "verdict"] if args.stage == "all" else [args.stage])
    for st in stages:
        print(f"\n========== [{_now()}] STAGE {st} BEGIN ==========", flush=True)
        if st == "bc":
            stage_bc(root, args.dry_run)
        elif st == "train":
            stage_train(root, args.dry_run)
        elif st == "select":
            stage_select(root, args.dry_run)
        elif st == "heldout":
            stage_heldout(root, args.dry_run)
        elif st == "verdict":
            if args.dry_run:
                print("[dry-run] verdict 需真实 heldout_summary.json,跳过计算")
            else:
                stage_verdict(root)
        print(f"========== [{_now()}] STAGE {st} END ==========\n", flush=True)


if __name__ == "__main__":
    main()
