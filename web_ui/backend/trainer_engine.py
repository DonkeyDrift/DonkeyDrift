"""
Training Job Engine - manages local and online training jobs with SSE streaming.
"""
import asyncio
import json
import logging
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Optional, Literal

from fastapi import HTTPException

from web_online_trainer import WebOnlineTrainer
from trainer_session import load_session


logger = logging.getLogger(__name__)


# Regex to strip ANSI escape codes (colour, cursor movement, etc.)
_ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')


def _clean_training_line(raw: str) -> str:
    """Remove ANSI escape codes and handle \\r carriage returns.

    Keras verbose=1 progress bars emit \\r to overwrite the same line.
    When captured by readline() the line may contain multiple \\r-separated
    segments; only the final segment is the visible text.
    """
    cleaned = _ANSI_RE.sub('', raw)
    if '\r' in cleaned:
        cleaned = cleaned.split('\r')[-1]
    return cleaned.strip()


@dataclass
class TrainingProgress:
    current_epoch: int = 0
    total_epochs: int = 0
    current_step: int = 0
    total_steps: int = 0
    loss: Optional[float] = None
    global_percent: float = 0.0


@dataclass
class TrainingJob:
    id: str
    # 'local' = on the machine running this backend; 'mypc' = on the user's
    # own computer (SSH callback, config train_my_pc.conf); 'mypc_install' =
    # shared uv environment setup on the user's computer; 'online' = on the
    # configured cloud server (config train_online.conf); 'aimo' = AIMO cloud
    # NPU conversion (donkeycar/tools/aimo_npu_convert.py, .aidem artifact).
    mode: Literal['local', 'mypc', 'mypc_install', 'online', 'aimo']
    status: Literal['pending', 'running', 'completed', 'failed', 'stopped'] = 'pending'
    # SSE 订阅者队列集合（#502）：多条连接同看一个 job 时各收全量副本；
    # 旧单 log_queue 会让两个页签互偷日志行（每条只被其中一个拿到）
    subscribers: list = field(default_factory=list)
    progress: TrainingProgress = field(default_factory=TrainingProgress)
    logs: list = field(default_factory=list)
    loss_history: list = field(default_factory=list)
    started_at: str = field(default_factory=lambda: datetime.now().isoformat())
    finished_at: Optional[str] = None
    process: Optional[asyncio.subprocess.Process] = None
    trainer_thread: Optional[threading.Thread] = None
    # mypc/online 模式的 WebOnlineTrainer 实例（训练线程启动后挂入），
    # stop_job 通过它杀远程训练进程（abort_remote）
    trainer: Optional[object] = None
    stop_event: Optional[threading.Event] = None
    error_message: Optional[str] = None
    # aimo 转换成功后的 .aidem 产物绝对路径（从工具输出 [5/5] 行解析）
    result_path: Optional[str] = None

    def subscribe(self) -> asyncio.Queue:
        """注册一个 SSE 订阅者，返回其专属队列（#502）。"""
        sub: asyncio.Queue = asyncio.Queue()
        self.subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: asyncio.Queue) -> None:
        try:
            self.subscribers.remove(sub)
        except ValueError:
            pass

    def publish(self, message: dict) -> None:
        """把一条事件广播到所有活跃订阅者（同步 put_nowait，队列无界）。"""
        for sub in list(self.subscribers):
            sub.put_nowait(message)

    def subscribe(self) -> asyncio.Queue:
        """注册一个 SSE 订阅者，返回其专属队列（#502）。"""
        sub: asyncio.Queue = asyncio.Queue()
        self.subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: asyncio.Queue) -> None:
        try:
            self.subscribers.remove(sub)
        except ValueError:
            pass

    def publish(self, message: dict) -> None:
        """把一条事件广播到所有活跃订阅者（同步 put_nowait，队列无界）。"""
        for sub in list(self.subscribers):
            sub.put_nowait(message)


def _training_subprocess_env() -> dict:
    """训练/转换子进程的环境：把后端代码树的 repo 根前置到 PYTHONPATH。

    后端可能经 editable install 运行（.venv 里 donkeycar 指向另一处
    checkout），子进程若不显式指定 PYTHONPATH 会 import 到 editable 指向的
    旧代码，与后端实际运行代码不一致（TONY007 实车已踩：训练子进程加载旧
    interpreter.py，Keras 3 下构造模型即崩）。与 Linux 验证门禁同款口径。
    """
    env = dict(os.environ)
    repo_root = str(Path(__file__).resolve().parents[2])
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        repo_root + (os.pathsep + existing if existing else "")
    )
    return env


class TrainingJobManager:
    """Singleton managing active training jobs."""
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.jobs: Dict[str, TrainingJob] = {}
        return cls._instance

    def create_job(self, mode: Literal['local', 'mypc', 'mypc_install', 'online', 'aimo']) -> TrainingJob:
        job_id = str(uuid.uuid4())[:8]
        job = TrainingJob(id=job_id, mode=mode)
        self.jobs[job_id] = job
        return job

    def get_job(self, job_id: str) -> Optional[TrainingJob]:
        return self.jobs.get(job_id)

    def stop_job(self, job_id: str):
        job = self.jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if job.status not in ('pending', 'running'):
            return

        job.status = 'stopped'
        # aimo 与 local 同为本地子进程：terminate 即可（AIMO 云端任务本身
        # 无法取消，但本地轮询/上传进程终止后不再消耗资源）
        if job.mode in ('local', 'aimo') and job.process:
            try:
                job.process.terminate()
            except Exception:
                pass

            async def force_kill():
                await asyncio.sleep(3)
                if job.process and job.process.returncode is None:
                    try:
                        job.process.kill()
                    except Exception:
                        pass

            asyncio.create_task(force_kill())
        elif job.mode in ('mypc', 'mypc_install', 'online') and job.stop_event:
            job.stop_event.set()
            # 同时杀掉远程训练进程：否则「停止」只是断开监听，
            # 远程 train.py 变孤儿继续占算力（再点「继续」会双训练并发）
            if job.trainer is not None:
                try:
                    job.trainer.abort_remote()
                except Exception:
                    pass

        job.finished_at = datetime.now().isoformat()

    # ------------------------------------------------------------------
    # Local training
    # ------------------------------------------------------------------
    async def run_local(self, job: TrainingJob, tub: str, model: str,
                        model_type: str, transfer: Optional[str] = None,
                        working_dir: Optional[str] = None,
                        session_ids: Optional[list] = None,
                        session_filter: Optional[dict] = None):
        if job.status == 'stopped':
            return
        job.status = 'running'
        cwd = working_dir or os.getcwd()
        # 用后端自身解释器经模块入口拉起训练（不依赖 PATH 里的 donkey 指向哪个
        # venv）：3.12 NPU 环境下无 TF 时 Train 命令自动回退 torch 训练
        cmd = [sys.executable, "-m", "donkeycar.management",
               "train", "--tub", tub, "--model", model, "--type", model_type]
        if transfer:
            cmd.extend(["--transfer", transfer])

        # 会话筛选：把选中的会话落盘为临时 JSON，经 CLI 的 --session-filter
        # 转成 cfg.TRAIN_FILTER（两者都缺省 = 不筛选）。grouped dict
        # {tub绝对路径: [session_id,...]} 原样写入（CLI 原生支持：不在映射中的
        # tub 整体排除），优先于平坦 session_ids 列表
        session_filter_path = None
        try:
            filter_payload = session_filter if session_filter else session_ids
            if filter_payload:
                session_filter_path = os.path.join(
                    cwd, f'.train_session_filter_{job.id}.json')
                with open(session_filter_path, 'w', encoding='utf-8') as f:
                    if isinstance(filter_payload, dict):
                        json.dump(
                            {str(k): [str(s) for s in v]
                             for k, v in filter_payload.items()},
                            f, ensure_ascii=False)
                    else:
                        json.dump([str(s) for s in filter_payload], f,
                                  ensure_ascii=False)
                cmd.extend(["--session-filter", session_filter_path])

            job.process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=_training_subprocess_env(),
            )

            # 训练子进程 stderr 尾部缓冲：失败时并入 error_message，
            # 避免界面只显示无信息量的 "Exit code: 1" 而看不出真实原因
            stderr_tail: list = []

            async def read_stream(stream, is_stderr=False):
                while True:
                    line = await stream.readline()
                    if not line:
                        break
                    text = line.decode('utf-8', errors='ignore').rstrip()
                    if text:
                        if is_stderr:
                            stderr_tail.append(text)
                            stderr_tail[:] = stderr_tail[-15:]
                        cleaned = _clean_training_line(text)
                        if not cleaned:
                            continue
                        payload = {
                            "type": "log",
                            "line": cleaned,
                            "is_stderr": is_stderr,
                            "timestamp": datetime.now().isoformat()
                        }
                        job.publish(payload)
                        job.logs.append(cleaned)
                        # Try to parse progress from stdout
                        if not is_stderr:
                            old_progress = (
                                job.progress.current_epoch,
                                job.progress.total_epochs,
                                job.progress.current_step,
                                job.progress.total_steps,
                                job.progress.loss,
                                job.progress.global_percent,
                            )
                            self._parse_line(job, cleaned)
                            new_progress = (
                                job.progress.current_epoch,
                                job.progress.total_epochs,
                                job.progress.current_step,
                                job.progress.total_steps,
                                job.progress.loss,
                                job.progress.global_percent,
                            )
                            if new_progress != old_progress:
                                if job.progress.loss is not None:
                                    job.loss_history.append(job.progress.loss)
                                job.publish({
                                    "type": "progress",
                                    "data": {
                                        "currentEpoch": job.progress.current_epoch,
                                        "totalEpochs": job.progress.total_epochs,
                                        "currentStep": job.progress.current_step,
                                        "totalSteps": job.progress.total_steps,
                                        "loss": job.progress.loss,
                                        "globalPercent": job.progress.global_percent,
                                    }
                                })

            await asyncio.gather(
                read_stream(job.process.stdout),
                read_stream(job.process.stderr, True)
            )

            await job.process.wait()

            if job.status == 'stopped':
                pass  # already set
            elif job.process.returncode == 0:
                job.status = 'completed'
                self._finish_progress(job)
            else:
                job.status = 'failed'
                # 并入最近日志尾部：Exit code 单独看不出真实原因
                # （如 Keras 3 兼容错误、数据不足等）
                tail = job.logs[-5:]
                job.error_message = f"Exit code: {job.process.returncode}"
                # 并入 stderr 最后几行，界面能直接看到真实报错（如 tub 不存在）
                if stderr_tail:
                    job.error_message += " | " + " / ".join(stderr_tail[-5:])
                if tail:
                    job.error_message += " | " + " / ".join(tail)
        except Exception as e:
            if job.status != 'stopped':
                job.status = 'failed'
                job.error_message = str(e)
        finally:
            # 会话筛选临时文件随 job 结束/停止/异常统一清理；清理失败不影响任务状态
            if session_filter_path and os.path.exists(session_filter_path):
                try:
                    os.remove(session_filter_path)
                except OSError as e:
                    logger.warning('清理会话筛选文件失败 %s: %s',
                                   session_filter_path, e)
            job.finished_at = datetime.now().isoformat()
            job.publish({"type": "status", "status": job.status,
                         "error": job.error_message,
                         "progress": self._progress_payload(job)})

    @staticmethod
    def _progress_payload(job: TrainingJob) -> dict:
        p = job.progress
        return {
            "currentEpoch": p.current_epoch,
            "totalEpochs": p.total_epochs,
            "currentStep": p.current_step,
            "totalSteps": p.total_steps,
            "loss": p.loss,
            "globalPercent": p.global_percent,
        }

    # ------------------------------------------------------------------
    # AIMO cloud NPU conversion (.onnx/.tflite/.pb/.pt/.pth/saved_model → .aidem)
    # ------------------------------------------------------------------
    async def run_aimo_convert(self, job: TrainingJob, model_path: str,
                               out_dir: str = "./models", precision: str = "INT8",
                               calib_tubs: Optional[str] = None,
                               calib_max: int = 100,
                               calib_mix_synth: int = 30,
                               calib_dataset: str = "imagenet",
                               timeout_s: int = 3600,
                               working_dir: Optional[str] = None):
        """Run donkeycar.tools.aimo_npu_convert as a subprocess, stream its log.

        Same subprocess pipeline as run_local: the tool prints [0/5]..[5/5]
        stage markers which are parsed into coarse progress, and the final
        "[5/5] 已下载到:" line yields the .aidem artifact path. The AIMO API
        key never passes through here — the tool reads it from the
        environment / key file on the backend machine itself.
        """
        if job.status == 'stopped':
            return
        job.status = 'running'
        cwd = working_dir or os.getcwd()
        cmd = [sys.executable, "-m", "donkeycar.tools.aimo_npu_convert",
               "--onnx", model_path, "--out", out_dir or "./models",
               "--precision", precision,
               "--calib-max", str(int(calib_max)),
               "--calib-dataset", calib_dataset or "imagenet",
               "--timeout", str(int(timeout_s))]
        if calib_tubs:
            cmd.extend(["--calib-tubs", calib_tubs])
        if calib_mix_synth:
            cmd.extend(["--calib-mix-synth", str(int(calib_mix_synth))])

        try:
            job.process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=_training_subprocess_env(),
            )

            async def read_stream(stream, is_stderr=False):
                while True:
                    line = await stream.readline()
                    if not line:
                        break
                    text = line.decode('utf-8', errors='ignore').rstrip()
                    if text:
                        cleaned = _clean_training_line(text)
                        if not cleaned:
                            continue
                        payload = {
                            "type": "log",
                            "line": cleaned,
                            "is_stderr": is_stderr,
                            "timestamp": datetime.now().isoformat()
                        }
                        job.publish(payload)
                        job.logs.append(cleaned)
                        if not is_stderr:
                            self._parse_aimo_line(job, cleaned)

            await asyncio.gather(
                read_stream(job.process.stdout),
                read_stream(job.process.stderr, True)
            )

            await job.process.wait()

            if job.status == 'stopped':
                pass  # already set
            elif job.process.returncode == 0:
                job.status = 'completed'
            else:
                job.status = 'failed'
                # 并入最近日志尾部：Exit code 单独看不出真实原因
                # （如 Keras 3 兼容错误、数据不足等）
                tail = job.logs[-5:]
                job.error_message = f"Exit code: {job.process.returncode}"
                if tail:
                    job.error_message += " | " + " / ".join(tail)
        except Exception as e:
            if job.status != 'stopped':
                job.status = 'failed'
                job.error_message = str(e)
        finally:
            job.finished_at = datetime.now().isoformat()
            job.publish({"type": "status", "status": job.status, "error": job.error_message})

    # ------------------------------------------------------------------
    # Online training
    # ------------------------------------------------------------------
    async def run_online(self, job: TrainingJob, config_file: str = "train_online.conf",
                         working_dir: Optional[str] = None,
                         ssh_credentials: Optional[dict] = None,
                         tub: Optional[str] = None):
        if job.status == 'stopped':
            return
        job.status = 'running'
        cwd = working_dir or os.getcwd()

        thread_queue: queue.Queue = queue.Queue()
        job.stop_event = threading.Event()
        if job.status == 'stopped':
            return

        def run_trainer():
            try:
                trainer = WebOnlineTrainer(
                    config_file=config_file,
                    log_queue=thread_queue,
                    working_dir=cwd,
                    ssh_credentials=ssh_credentials,
                    tub=tub,
                )
                job.trainer = trainer  # stop_job 据此杀远程进程
                if job.stop_event.is_set():
                    return
                trainer.run(no_interactive=True)
            except SystemExit as e:
                # SystemExit 不是 Exception 的子类：OnlineTrainer.run() 失败时会
                # sys.exit(1)，必须单独捕获，否则线程静默死掉、任务被误标 completed
                if e.code:
                    thread_queue.put({"type": "error", "message": f"Training flow exited abnormally (code {e.code}) — see the error line above for the reason"})
            except Exception as e:
                thread_queue.put({"type": "error", "message": str(e)})

        job.trainer_thread = threading.Thread(target=run_trainer, daemon=True)
        job.trainer_thread.start()

        await self._pump_thread_queue(job, thread_queue)

    async def _pump_thread_queue(self, job: TrainingJob, thread_queue: "queue.Queue"):
        """Bridge a worker-thread queue into the job subscriber fan-out.

        Shared by online/mypc training and mypc dependency install: relays
        log / progress / error events until the worker thread exits.
        """
        try:
            while job.trainer_thread.is_alive() or not thread_queue.empty():
                if job.stop_event.is_set():
                    break
                try:
                    msg = thread_queue.get(timeout=0.1)
                    msg_type = msg.get("type")
                    if msg_type == "error":
                        # 失败原因并入最近日志尾部：远程训练（mypc/online）的
                        # 真实报错都在日志行里，只显示「Training flow exited
                        # abnormally」用户看不出原因
                        base = msg.get("message") or ""
                        tail = job.logs[-5:]
                        job.error_message = (
                            f"{base} | " + " / ".join(tail) if tail else base
                        )
                    elif msg_type == "progress":
                        d = msg.get("data", {})
                        # loss 缺省（None）表示沿用上次的 loss：终态 100% 事件
                        # 不带 loss，不能把面板上的数字清成 --
                        job.progress = TrainingProgress(
                            current_epoch=d.get("currentEpoch", 0),
                            total_epochs=d.get("totalEpochs", 0),
                            current_step=d.get("currentStep", 0),
                            total_steps=d.get("totalSteps", 0),
                            loss=d.get("loss") if d.get("loss") is not None else job.progress.loss,
                            global_percent=d.get("globalPercent", 0.0),
                        )
                    elif msg_type == "log":
                        job.logs.append(msg.get("line", ""))

                    job.publish(msg)
                except queue.Empty:
                    await asyncio.sleep(0.05)
        except Exception as e:
            if job.status != 'stopped':
                job.error_message = str(e)

        if job.status == 'running':
            if job.error_message:
                job.status = 'failed'
            else:
                job.status = 'completed'
                self._finish_progress(job)

        job.finished_at = datetime.now().isoformat()
        job.publish({"type": "status", "status": job.status,
                     "error": job.error_message,
                     "progress": self._progress_payload(job)})

    # ------------------------------------------------------------------
    # My-PC training (SSH callback to the user's own computer)
    # ------------------------------------------------------------------
    async def run_mypc(self, job: TrainingJob, config_file: str = "train_my_pc.conf",
                       working_dir: Optional[str] = None,
                       ssh_credentials: Optional[dict] = None,
                       tub: Optional[str] = None):
        """Train on the user's own computer (the machine running the browser).

        Same SSH pipeline as online training, but driven by a separate config
        file (train_my_pc.conf) pointing at the user's machine instead of a
        cloud server.
        """
        await self.run_online(job, config_file=config_file, working_dir=working_dir,
                              ssh_credentials=ssh_credentials, tub=tub)

    async def run_mypc_resume(self, job: TrainingJob, config_file: str = "train_my_pc.conf",
                              working_dir: Optional[str] = None,
                              ssh_credentials: Optional[dict] = None,
                              tub: Optional[str] = None):
        """mypc 断点续训：有历史会话则从上次最佳权重继续训练，否则回退全新训练。"""
        if job.status == 'stopped':
            return
        cwd = working_dir or os.getcwd()
        session = load_session(cwd, config_file)
        if not session or session.get("tub") != tub:
            fallback_log = "没有可续训的历史训练（或训练数据已变化），改为全新训练"
            job.logs.append(fallback_log)
            job.publish({
                "type": "log",
                "line": fallback_log,
                "level": "info",
                "timestamp": datetime.now().isoformat(),
            })
            await self.run_online(job, config_file=config_file, working_dir=working_dir,
                                  ssh_credentials=ssh_credentials, tub=tub)
            return

        if job.status == 'stopped':
            return
        job.status = 'running'

        thread_queue: queue.Queue = queue.Queue()
        job.stop_event = threading.Event()
        if job.status == 'stopped':
            return

        def run_trainer():
            try:
                trainer = WebOnlineTrainer(
                    config_file=config_file,
                    log_queue=thread_queue,
                    working_dir=cwd,
                    ssh_credentials=ssh_credentials,
                    tub=tub,
                )
                job.trainer = trainer  # stop_job 据此杀远程进程
                if job.stop_event.is_set():
                    return
                trainer.run_resume(session)
            except SystemExit as e:
                # SystemExit 不是 Exception 的子类，必须单独捕获，
                # 否则线程静默死掉、任务被误标 completed
                if e.code:
                    thread_queue.put({"type": "error", "message": f"Training flow exited abnormally (code {e.code}) — see the error line above for the reason"})
            except Exception as e:
                thread_queue.put({"type": "error", "message": str(e)})

        job.trainer_thread = threading.Thread(target=run_trainer, daemon=True)
        job.trainer_thread.start()

        await self._pump_thread_queue(job, thread_queue)

    # ------------------------------------------------------------------
    # My-PC shared uv environment install
    # ------------------------------------------------------------------
    async def run_mypc_install(self, job: TrainingJob, host: str, user: str,
                               password: str, repo_path: str, gym_path: str,
                               python_path: str = "", port: int = 22,
                               key_path: str = ""):
        """Run the phase-based installer and bridge its logs into the job queue."""
        if job.status == 'stopped':
            return
        job.status = 'running'

        thread_queue: queue.Queue = queue.Queue()
        job.stop_event = threading.Event()
        if job.status == 'stopped':
            return

        def run_installer():
            try:
                from mypc_installer import install_mypc_environment
                code = install_mypc_environment(
                    host=host,
                    user=user,
                    password=password,
                    repo_path=repo_path,
                    gym_path=gym_path,
                    python_path=python_path,
                    port=port,
                    log_queue=thread_queue,
                    stop_event=job.stop_event,
                    key_path=key_path,
                )
                if code == -1 and job.stop_event.is_set():
                    job.status = 'stopped'
                elif code != 0:
                    thread_queue.put({
                        "type": "error",
                        "message": f"环境配置失败，退出码: {code}",
                    })
            except Exception as e:
                thread_queue.put({"type": "error", "message": str(e)})

        job.trainer_thread = threading.Thread(target=run_installer, daemon=True)
        job.trainer_thread.start()

        await self._pump_thread_queue(job, thread_queue)

    # ------------------------------------------------------------------
    # Training-environment self-healing install (#724)
    # ------------------------------------------------------------------
    async def run_self_install(self, job: TrainingJob, host: str, user: str,
                               password: str, remote_dir_base: str = "~/projects",
                               port: int = 22, key_path: str = ""):
        """Auto-repair the target computer's training env (venv + PyPI deps)."""
        if job.status == 'stopped':
            return
        job.status = 'running'

        thread_queue: queue.Queue = queue.Queue()
        job.stop_event = threading.Event()

        def run_installer():
            try:
                from trainer_self_install import self_install_training_env
                code = self_install_training_env(
                    host=host,
                    user=user,
                    password=password,
                    remote_dir_base=remote_dir_base,
                    port=port,
                    log_queue=thread_queue,
                    stop_event=job.stop_event,
                    key_path=key_path,
                )
                if code == -1 and job.stop_event.is_set():
                    job.status = 'stopped'
                elif code != 0:
                    thread_queue.put({
                        "type": "error",
                        "message": f"环境自动修复失败，退出码: {code}",
                    })
            except Exception as e:
                thread_queue.put({"type": "error", "message": str(e)})

        job.trainer_thread = threading.Thread(target=run_installer, daemon=True)
        job.trainer_thread.start()

        await self._pump_thread_queue(job, thread_queue)

    # ------------------------------------------------------------------
    # Shared parsing
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_aimo_line(job: TrainingJob, line: str):
        """Parse aimo_npu_convert output into coarse stage progress.

        The tool prints [0/5]..[5/5] stage markers (including [2.5/5] for the
        calibration upload) and a final download line:
            [3/5] 已提交，轮询中（间隔 15s，上限 3600s）...
            [5/5] 已下载到: /abs/path/models/xxx.aidem
        """
        try:
            m = re.match(r"^\[(\d+(?:\.\d)?)/5\]", line)
            if m:
                stage = float(m.group(1))
                job.progress.current_step = int(stage)
                job.progress.total_steps = 5
                job.progress.global_percent = min(stage / 5.0 * 100.0, 100.0)
            m = re.search(r"已下载到[:：]\s*(\S+)", line)
            if m:
                job.result_path = m.group(1)
        except Exception:
            pass

    @staticmethod
    def _finish_progress(job: TrainingJob):
        """训练成功收尾：进度归位到 100%。

        早停时 current_epoch 可能小于 total_epochs（例如 22/100）：保留真实
        已训轮数不伪造，只把 global_percent 置 100、当前轮步数归位。
        """
        p = job.progress
        if p.total_steps > 0:
            p.current_step = p.total_steps
        p.global_percent = 100.0

    def _parse_line(self, job: TrainingJob, line: str):
        """Parse Keras-style training output for local jobs.

        兼容 Keras 2（``Epoch 1/100`` + ``[====>...]``）、Keras 3
        （``Epoch 1/100`` + ``━━━``）与 torch 回退（小写 ``epoch 1/100``）。

        百分比推进规则（Issue #740）：
        - 只有**训练**进度条行（带步数、不带 val_loss）才按
          ``(ce-1)/te + (cs/ts)/te`` 重算；
        - 每个 epoch 末尾的**验证**进度条行（带 val_loss）步数是验证集
          比例，比训练末步小，用它重算会让进度条回退——只更新 loss，
          不动百分比；
        - 没有步数的行（汇总行、torch 行）不重算；torch 行按已完成
          epoch 数 ``(ce-1)/te`` 估算，否则 torch 训练永远 0%。
        """
        try:
            line = _clean_training_line(line)
            if not line:
                return

            # torch 回退打印 "epoch 1/100 - loss: x - val_loss: y"，整行同时
            # 含 epoch 与 loss；Keras 的 Epoch 行单独一行
            epoch_match = re.search(r"(?i)\bepoch (\d+)/(\d+)", line)
            if epoch_match:
                job.progress.current_epoch = int(epoch_match.group(1))
                job.progress.total_epochs = int(epoch_match.group(2))

            # 兼容 Keras 2 的 [====>...] 与 Keras 3 的 ━━━ Unicode 粗线进度条。
            # 每个 epoch 末尾的验证进度条（带 val_loss）步数是验证集比例，
            # 比训练末步小：既不推进百分比，也不覆盖步数，否则面板的
            # 「步数」会从 437/437 跳回 1/50、进度条回退（Issue #740）
            step_match = re.match(r"^\s*(\d+)/(\d+)\s+[\[━]", line)
            is_validation_bar = step_match is not None and "val_loss" in line
            if step_match is not None and not is_validation_bar:
                job.progress.current_step = int(step_match.group(1))
                job.progress.total_steps = int(step_match.group(2))

            # 只取独立的 "loss:" 键；"val_loss:" 末尾同样匹配 loss:，
            # 否则验证 loss 会被当成训练 loss 显示
            loss_match = None
            for m in re.finditer(r"(?<![a-z_])loss: ([\d.]+(?:e[+-]?\d+)?)", line):
                loss_match = m
            if loss_match:
                job.progress.loss = float(loss_match.group(1))

            if epoch_match and "-" not in line:
                return  # Keras 的 "Epoch n/m" 单独行到此为止

            ce = job.progress.current_epoch
            te = job.progress.total_epochs
            cs = job.progress.current_step
            ts = job.progress.total_steps
            if te <= 0:
                return

            if step_match is not None and not is_validation_bar and ts > 0:
                job.progress.global_percent = ((ce - 1) / te + (cs / ts) / te) * 100
            elif epoch_match is not None and "val_loss" in line:
                # torch 行：无步数，按已完成 epoch 估算
                job.progress.global_percent = max(
                    job.progress.global_percent, (ce - 1) / te * 100)
        except Exception:
            pass


# Global singleton
job_manager = TrainingJobManager()
