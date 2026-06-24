# custom_callback.py
# ---- cgroup + CUDA VRAM profiler (TensorFlow/Keras callback) ----
# - CPU via cgroups (v2/v1)
# - RAM via cgroups (v2/v1)
# - GPU VRAM via cudaMemGetInfo (ctypes; no NVML/CuPy)
# - One 4 Hz sampler thread, aligned across all signals
# - Segment tags: "epoch" / "between", with monotonic step labels "E.XXXXXX"

import time, threading, ctypes, ctypes.util
from pathlib import Path
from typing import Optional, Dict, Any
import os, re, shlex, shutil, subprocess

# ---------------- GPU FROM TEGRA

class _TegrastatsProbe:
    """
    One-shot tegrastats reader:
      - runs: tegrastats --interval 0.001 | head -n 1
      - parses GPU usage % from 'GR3D_FREQ <N>%'
      - also grabs GPU power (mW) if present
    Returns None fields if tegrastats not available or parse fails.
    """
    def __init__(self, bin_path: str | None = None):
        path = bin_path or shutil.which("tegrastats") or "/usr/bin/tegrastats"
        self.path = path if os.path.exists(path) else None

    def get(self, timeout: float = 0.6) -> dict[str, float | None]:
        if not self.path:
            return {"gpu_util_pct": None, "gpu_power_mw": None}
        # Use a shell pipeline so we can cleanly read exactly one line.
        cmd = f"{shlex.quote(self.path)} --interval 0.001 | head -n 1"
        try:
            p = subprocess.run(
                ["bash", "-lc", cmd],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            line = (p.stdout or "").strip()
        except Exception:
            return {"gpu_util_pct": None, "gpu_power_mw": None}

        # GR3D_FREQ 70% or GR3D_FREQ 100%@1109
        m = re.search(r"GR3D_FREQ\s+(\d+)%", line)
        util = float(m.group(1)) if m else None

        # Optional goodie: GPU rail power if exposed: VDD_GPU_SOC 3202mW/...
        mp = re.search(r"VDD_GPU_SOC\s+(\d+)mW", line)
        pwr = float(mp.group(1)) if mp else None

        return {"gpu_util_pct": util, "gpu_power_mw": pwr}

# ---------- cgroup readers ----------

class _CgroupCpuReader:
    """Read cumulative CPU usage in microseconds and (on v2) throttle stats."""
    def __init__(self):
        self.mode, self.path_usage, self.path_stat = self._detect()

    @staticmethod
    def _detect():
        p_v2_stat = Path("/sys/fs/cgroup/cpu.stat")
        if p_v2_stat.exists():
            return ("v2", None, p_v2_stat)
        # v1 fallbacks
        for p in (Path("/sys/fs/cgroup/cpuacct/cpuacct.usage"),
                  Path("/sys/fs/cgroup/cpu,cpuacct/cpuacct.usage"),
                  Path("/sys/fs/cgroup/cpuacct.usage")):
            if p.exists():
                return ("v1", p, None)
        raise RuntimeError("No cgroup CPU accounting file found")

    def read_usage_us(self) -> int:
        if self.mode == "v2":
            for line in self.path_stat.read_text().splitlines():
                if line.startswith("usage_usec"):
                    return int(line.split()[1])
            raise RuntimeError("usage_usec not found in v2 cpu.stat")
        else:
            # v1 cpuacct.usage is nanoseconds
            return int(self.path_usage.read_text().strip()) // 1_000

    def read_throttle(self) -> Dict[str, Optional[int]]:
        out = {"nr_periods": None, "nr_throttled": None, "throttled_usec": None}
        if self.mode == "v2":
            for line in self.path_stat.read_text().splitlines():
                k, *rest = line.split()
                if k in out:
                    out[k] = int(rest[0])
        return out


class _CgroupMemReader:
    """Read memory usage/limits and a small breakdown."""
    def __init__(self):
        self.mode, self.paths = self._detect()

    @staticmethod
    def _detect():
        base = Path("/sys/fs/cgroup")
        if (base / "memory.current").exists():  # v2
            return ("v2", {
                "current": base / "memory.current",
                "max":     base / "memory.max",
                "high":    base / "memory.high",
                "swap_current": base / "memory.swap.current",
                "stat":    base / "memory.stat",
                "events":  base / "memory.events",
            })
        # v1
        for d in (Path("/sys/fs/cgroup/memory"), Path("/sys/fs/cgroup/memory,memory")):
            if (d / "memory.usage_in_bytes").exists():
                return ("v1", {
                    "current": d / "memory.usage_in_bytes",
                    "max":     d / "memory.limit_in_bytes",
                    "stat":    d / "memory.stat",
                    "memsw":   d / "memory.memsw.usage_in_bytes",
                    "events":  d / "memory.events" if (d / "memory.events").exists() else None,
                })
        raise RuntimeError("No cgroup memory files found")

    @staticmethod
    def _read_int(p: Optional[Path]) -> Optional[int]:
        if p is None or not p.exists():
            return None
        s = p.read_text().strip()
        if s == "max":
            return None
        try:
            return int(s)
        except Exception:
            return None

    def read(self) -> Dict[str, Optional[int]]:
        m: Dict[str, Optional[int]] = {}
        cur = self._read_int(self.paths["current"])
        lim = self._read_int(self.paths.get("max"))
        m["mem_used_bytes"] = cur
        m["mem_limit_bytes"] = lim

        # swap (v2 or v1 memsw)
        swap_cur = self._read_int(self.paths.get("swap_current")) or self._read_int(self.paths.get("memsw"))
        m["mem_swap_bytes"] = swap_cur

        # stat breakdown
        statp = self.paths.get("stat")
        if statp and statp.exists():
            kv: Dict[str, int] = {}
            for line in statp.read_text().splitlines():
                parts = line.split()
                if len(parts) == 2:
                    kv[parts[0]] = int(parts[1])
            m["mem_anon_bytes"] = kv.get("anon", kv.get("rss"))
            m["mem_file_bytes"] = kv.get("file", kv.get("cache"))
            aa = kv.get("active_anon"); af = kv.get("active_file")
            m["mem_active_anon_bytes"] = aa
            m["mem_active_file_bytes"] = af
            m["mem_workingset_bytes"] = (aa + af) if (aa is not None and af is not None) else None

        # events (optional; snapshot counters)
        evp = self.paths.get("events")
        if evp and evp.exists():
            ev: Dict[str, int] = {}
            for line in evp.read_text().splitlines():
                parts = line.split()
                if len(parts) == 2:
                    ev[parts[0]] = int(parts[1])
            m["mem_events_oom"] = ev.get("oom")
            m["mem_events_oom_kill"] = ev.get("oom_kill")
            m["mem_events_high"] = ev.get("high")

        return m


# ---------- CUDA runtime VRAM probe (ctypes) ----------

class _CudaMemInfo:
    """Minimal cudaMemGetInfo via libcudart; returns None fields if CUDA RT not present."""
    def __init__(self):
        self._fn = None
        self._try_load()

    def _try_load(self):
        names = []
        lib = ctypes.util.find_library("cudart")
        if lib: names.append(lib)
        names += ["libcudart.so", "libcudart.so.12", "libcudart.so.11", "libcudart.so.11.0"]
        for nm in names:
            try:
                lib = ctypes.CDLL(nm)
                fn = lib.cudaMemGetInfo
                fn.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]
                fn.restype = ctypes.c_int
                self._fn = fn
                return
            except Exception:
                self._fn = None

    def get(self) -> Dict[str, Optional[int]]:
        if not self._fn:
            return {"gpu_mem_used_bytes": None, "gpu_mem_total_bytes": None}
        free_v = ctypes.c_size_t(0)
        total_v = ctypes.c_size_t(0)
        rc = self._fn(ctypes.byref(free_v), ctypes.byref(total_v))
        if rc != 0 or total_v.value == 0:
            return {"gpu_mem_used_bytes": None, "gpu_mem_total_bytes": None}
        used = int(total_v.value - free_v.value)
        return {"gpu_mem_used_bytes": used, "gpu_mem_total_bytes": int(total_v.value)}


# ---------- fixed-rate sampler thread ----------

class _FixedRateSampler(threading.Thread):
    def __init__(self, hz: float, cpu_reader: _CgroupCpuReader, mem_reader: _CgroupMemReader,
                 gpu_probe: _CudaMemInfo, handler):
        super().__init__(daemon=True)
        assert hz > 0
        self.period = 1.0 / hz
        self.cpu_reader = cpu_reader
        self.mem_reader = mem_reader
        self.gpu_probe = gpu_probe
        self.handler = handler
        self._stop_event = threading.Event()  # <-- renamed

    def run(self):
        perf_prev = time.perf_counter()
        usage_prev = self.cpu_reader.read_usage_us()
        deadline = perf_prev + self.period

        while not self._stop_event.is_set():
            now = time.perf_counter()
            remaining = deadline - now
            if remaining > 0:
                # if stop gets set while waiting, break cleanly
                if self._stop_event.wait(remaining):
                    break

            now = time.perf_counter()
            wall_ns = time.time_ns()

            usage_us = self.cpu_reader.read_usage_us()
            dt = now - perf_prev
            du = max(0, usage_us - usage_prev)
            cores_used = (du / 1_000_000.0) / dt if dt > 0 else 0.0

            thr = self.cpu_reader.read_throttle()
            throttled_ratio = None
            if thr["throttled_usec"] is not None and usage_us > 0:
                throttled_ratio = max(0.0, min(1.0, thr["throttled_usec"] / usage_us))

            mem = self.mem_reader.read()
            gpu = self.gpu_probe.get()

            sample = {
                "wall_ns": wall_ns,
                "perf": now,
                "dt": dt,
                "cpu_usage_us": usage_us,
                "cpu_delta_usage_us": du,
                "cpu_cores_used": cores_used,
                "cpu_nr_periods": thr["nr_periods"],
                "cpu_nr_throttled": thr["nr_throttled"],
                "cpu_throttled_usec": thr["throttled_usec"],
                "cpu_throttled_ratio": throttled_ratio,
            }
            sample.update(mem)
            sample.update(gpu)

            try:
                if sample.get("mem_used_bytes") is not None and sample.get("mem_limit_bytes"):
                    sample["mem_util"] = sample["mem_used_bytes"] / float(sample["mem_limit_bytes"])
                else:
                    sample["mem_util"] = None
                if sample.get("gpu_mem_used_bytes") is not None and sample.get("gpu_mem_total_bytes"):
                    sample["gpu_mem_util"] = sample["gpu_mem_used_bytes"] / float(sample["gpu_mem_total_bytes"])
                else:
                    sample["gpu_mem_util"] = None
            except Exception:
                sample["mem_util"] = None
                sample["gpu_mem_util"] = None

            try:
                self.handler(sample)
            except Exception:
                pass

            perf_prev = now
            usage_prev = usage_us
            deadline += self.period

    def stop(self):
        self._stop_event.set()

# ---------- Keras callback ----------

try:
    import tensorflow as tf
except Exception as e:
    tf = None

class CgroupCPUGPUMemFixedHz(tf.keras.callbacks.Callback if tf else object):
    """
    Single-callback profiler with a fixed-rate sampler (default 4 Hz):
      • CPU via cgroups (v2/v1), plus throttling stats on v2
      • RAM via cgroups (v2/v1), incl. anon/file/working set when available
      • GPU VRAM via cudaMemGetInfo (ctypes; optional)
    Emits per-tick rows with segment labels and a monotonic step label "E.XXXXXX".
    """
    def __init__(self, hz: float = 4.0, record_outside_epochs: bool = True):
        if tf:
            super().__init__()
        self.hz = float(hz)
        self.record_outside_epochs = bool(record_outside_epochs)

        self.samples = []
        self._lock = threading.Lock()

        self._cpu_reader = None
        self._mem_reader = None
        self._gpu_probe = None
        self._tegrastats = None
        self._sampler = None

        self._in_epoch = False
        self._epoch = 0
        self._epoch_step = 0
        self._last_epoch = 0
        self._global_step = 0

    # ---- Keras hooks ----
    def on_train_begin(self, logs=None):
        self._cpu_reader = _CgroupCpuReader()
        self._mem_reader = _CgroupMemReader()
        self._gpu_probe = _CudaMemInfo()
        self._tegrastats = _TegrastatsProbe()
        self._sampler = _FixedRateSampler(self.hz, self._cpu_reader, self._mem_reader, self._gpu_probe, self._on_sample)
        self._sampler.start()

    def on_train_end(self, logs=None):
        if self._sampler:
            self._sampler.stop()
            self._sampler.join(timeout=2.0)
            self._sampler = None

    def on_epoch_begin(self, epoch, logs=None):
        self._epoch = int(epoch) + 1
        self._epoch_step = 0
        self._in_epoch = True

    def on_epoch_end(self, epoch, logs=None):
        self._in_epoch = False
        self._last_epoch = int(epoch) + 1

    # ---- public helpers ----
    def pop_samples(self):
        """Move out and clear collected samples (list of dicts)."""
        with self._lock:
            out, self.samples = self.samples, []
        return out

    def to_dataframe(self):
        """Optional: return a pandas DataFrame (if pandas available)."""
        try:
            import pandas as pd
        except Exception:
            raise RuntimeError("pandas not available; install pandas to use to_dataframe()")
        df = pd.DataFrame(self.samples)
        if not df.empty:
            for col in ("epoch", "epoch_step"):
                if col in df.columns:
                    df[col] = df[col].astype("Int64")
        return df.sort_values("global_step") if "global_step" in df.columns else df

    # ---- internal ----
    def _on_sample(self, s: Dict[str, Any]):
        ts = self._tegrastats.get() if self._tegrastats else {"gpu_util_pct": None, "gpu_power_mw": None}
        s.update(ts)

        self._global_step += 1
        if self._in_epoch:
            segment_kind = "epoch"
            segment_id = self._epoch
            epoch = self._epoch
            epoch_step = self._epoch_step
            step_label = f"{self._epoch}.{self._global_step:06d}"
            segment_order = 2 * segment_id - 1
            self._epoch_step += 1
        else:
            if not self.record_outside_epochs:
                return
            segment_kind = "between"
            segment_id = self._last_epoch  # "between E and E+1"
            epoch = None
            epoch_step = None
            step_label = f"B{segment_id}.{self._global_step:06d}"
            segment_order = 2 * segment_id

        rec = dict(s)
        rec.update({
            "global_step": self._global_step,
            "segment_kind": segment_kind,
            "segment_id": segment_id,
            "segment_order": segment_order,
            "epoch": epoch,
            "epoch_step": epoch_step,
            "step_label": step_label,
        })
        with self._lock:
            self.samples.append(rec)
