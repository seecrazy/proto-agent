"""M100：模型失败重试策略（Run 级、用户可配、全舰队共享）。

此前硬编码在 fleet/runs.py：重试节奏 _MODEL_RETRY_DELAYS=(5,10,20)、耗尽后
600 秒自动续接。现拆成三个可配项（sqlite 单例表持久）：
  max_retries       瞬时故障（TRANSIENT_MODEL_REASONS）最多重试次数
  retry_interval_s  每次重试的等待间隔；供应方明示的更晚恢复时刻
                    （Retry-After / 额度重置 / 熔断冷却）仍优先于它
  exhausted_wait_s  全部失败后等待多久自动重置重试次数并续跑原任务
不开放配置的硬顶：AUTO_RECOVER_MAX（自动续接总轮数，防「永远重试」空转烧
预算）与 model_request_failed 最多重试 1 次（原因不明的失败不重锤）。
"""
from __future__ import annotations

import threading

# 出厂默认对齐 M100 之前的量级：3 次、10 秒（原为 5/10/20 递增，固定间隔取
# 中值；限流的真实退避来自 model_pressure 冷却表，这里只是下限）、10 分钟。
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_INTERVAL_S = 10
DEFAULT_EXHAUSTED_WAIT_S = 600
AUTO_RECOVER_MAX = 24

_FIELDS = {"max_retries": (0, 50), "retry_interval_s": (0, 3600), "exhausted_wait_s": (10, 86400)}
_COLUMNS = ("max_retries", "retry_interval_s", "exhausted_wait_s")


class ModelRetryPolicy:
    def __init__(self, database):
        self.database = database
        self._lock = threading.Lock()
        with self._lock:
            self._values = {"max_retries": DEFAULT_MAX_RETRIES,
                            "retry_interval_s": DEFAULT_RETRY_INTERVAL_S,
                            "exhausted_wait_s": DEFAULT_EXHAUSTED_WAIT_S}
            if self.database is not None:
                with self.database.connect(write=True) as connection:
                    connection.execute("""CREATE TABLE IF NOT EXISTS model_retry_config (
                        singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                        max_retries INTEGER NOT NULL,
                        retry_interval_s INTEGER NOT NULL,
                        exhausted_wait_s INTEGER NOT NULL)""")
                    row = connection.execute(
                        "SELECT max_retries, retry_interval_s, exhausted_wait_s"
                        " FROM model_retry_config WHERE singleton = 1").fetchone()
                    if row is None:
                        connection.execute("INSERT INTO model_retry_config VALUES (1, ?, ?, ?)",
                                           tuple(self._values[key] for key in _COLUMNS))
                    else:
                        self._values = {key: row[key] for key in self._values}

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._values)

    def view(self) -> dict:
        return {**self.snapshot(), "auto_recover_rounds": AUTO_RECOVER_MAX}

    def configure(self, **fields) -> dict:
        """部分更新：至少一项、只认识三项、严格整数、各自量程内。"""
        if not fields or set(fields) - set(_FIELDS):
            raise ValueError("invalid_retry_fields")
        updates = {}
        for name, value in fields.items():
            if type(value) is not int:
                raise ValueError(f"{name}_must_be_integer")
            low, high = _FIELDS[name]
            if not low <= value <= high:
                raise ValueError(f"{name}_out_of_range")
            updates[name] = value
        # 落盘成功才改内存，且全程持锁：并发部分更新不会用旧快照覆盖新值，
        # 写库失败（锁超时/磁盘满）也不会留下内存与磁盘分裂（M100 审查）。
        with self._lock:
            values = dict(self._values, **updates)
            if self.database is not None:
                with self.database.connect(write=True) as connection:
                    connection.execute("INSERT OR REPLACE INTO model_retry_config VALUES (1, ?, ?, ?)",
                                       tuple(values[key] for key in _COLUMNS))
            self._values = values
        return self.view()
