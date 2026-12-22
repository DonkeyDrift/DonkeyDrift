"""线程并发步进的 SB3 VecEnv(M5 S1):语义与 DummyVecEnv 严格对齐。

为什么用线程池而非 SubprocVecEnv:
- 每个 DonkeyDriftEnv 对应独立 sim 进程与独立 TCP socket,socket 阻塞/自旋 sleep 会释放 GIL,
  线程即可让 N 个 sim 真正并行推进物理,无需子进程 pickle env(env 内部有后台重连线程/锁,
  不可 pickle)或 SubprocVecEnv 管道死锁(sdsandbox/roadmap 有死锁前科)。
- 语义完全复刻 SB3 DummyVecEnv(gymnasium 26 语义):
    buf_dones = terminated or truncated;
    info['TimeLimit.truncated'] = truncated and not terminated;
    done 时 info['terminal_observation'] = 终止帧 obs,并立即 env.reset() 作为下一拍 obs;
  所有对 buf_obs/buf_dones/buf_rews/buf_infos/reset_infos 的写入都在主线程 step_wait 汇总完成,
  worker 线程只碰自己的 envs[i],无共享可变状态。
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from typing import Any, Callable, List

import numpy as np
from stable_baselines3.common.vec_env import DummyVecEnv


class ThreadedVecEnv(DummyVecEnv):
    """与 DummyVecEnv 行为等价、env.step/reset 在线程池并发执行的 VecEnv。"""

    def __init__(self, env_fns: List[Callable[[], Any]], max_workers: int | None = None):
        super().__init__(env_fns)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers or self.num_envs,
            thread_name_prefix="ddrl-vec-step")
        self._futs: List[Future] | None = None
        self._closed = False

    def _step_and_reset_one(self, env_idx: int, action):
        env = self.envs[env_idx]
        obs, rew, terminated, truncated, info = env.step(action)
        done = bool(terminated or truncated)
        reset_obs, reset_info = None, None
        if done:
            # 在 worker 内并发 reset(独立 env,互不触碰);主线程负责写 reset_infos
            reset_obs, reset_info = env.reset()
        return obs, rew, terminated, truncated, info, done, reset_obs, reset_info

    def step_async(self, actions: np.ndarray) -> None:
        if self._closed:
            raise RuntimeError("ThreadedVecEnv 已关闭")
        if self._futs is not None:
            raise RuntimeError("step_async 重复调用而未 step_wait")
        self.actions = actions
        self._futs = [self._executor.submit(self._step_and_reset_one, i, actions[i])
                      for i in range(self.num_envs)]

    def step_wait(self):
        if self._futs is None:
            raise RuntimeError("step_wait 前必须先 step_async")
        futs, self._futs = self._futs, None
        results = []
        try:
            for f in futs:
                results.append(f.result())
        except Exception:
            # 任一 worker 异常:仍等其余 future 结束(避免后台裸写 env),向上抛原异常
            for f in futs:
                try:
                    f.result()
                except Exception:
                    pass
            raise

        for env_idx, (obs, rew, terminated, truncated, info, done, reset_obs, reset_info) in enumerate(results):
            self.buf_rews[env_idx] = rew
            self.buf_dones[env_idx] = done
            self.buf_infos[env_idx] = info if info is not None else {}
            self.buf_infos[env_idx]["TimeLimit.truncated"] = bool(truncated) and not bool(terminated)
            if done:
                self.buf_infos[env_idx]["terminal_observation"] = obs
                self.reset_infos[env_idx] = reset_info if reset_info is not None else {}
                obs_out = reset_obs
            else:
                obs_out = obs
            self._save_obs(env_idx, obs_out)
        return (self._obs_from_buf(), np.copy(self.buf_rews),
                np.copy(self.buf_dones), deepcopy(self.buf_infos))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._futs is not None:
            for f in self._futs:
                try:
                    f.result()
                except Exception:
                    pass
            self._futs = None
        self._executor.shutdown(wait=True)
        super().close()
