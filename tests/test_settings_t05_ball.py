# -*- coding: utf-8 -*-
"""T05 灵动球挂载数据逻辑回归测试（自包含、隔离临时目录；无真实密钥/个人数据）。

运行：runtime/python.exe -B tests/test_settings_t05_ball.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(tempfile.mkdtemp(prefix="wisland_t05_repo_test_"))
os.environ["WHISLAND_CONFIG_PATH"] = str(BASE / "_module" / "config.json")
os.environ["WHISLAND_DATA_DIR"] = str(BASE / "_module_data")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wisland.core import config as cfgmod  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


class Isolated:
    def __init__(self, name):
        self.tmp = Path(tempfile.mkdtemp(prefix=f"{name}_", dir=str(BASE)))
        self.cfg_path = self.tmp / "config.json"
        self.data_dir = self.tmp / "data"

    def __enter__(self):
        self.old = (cfgmod.CONFIG_PATH, cfgmod.DATA_DIR)
        cfgmod.CONFIG_PATH = self.cfg_path
        cfgmod.DATA_DIR = self.data_dir
        self.cfg_path.parent.mkdir(parents=True, exist_ok=True)
        return self

    def __exit__(self, *a):
        cfgmod.CONFIG_PATH, cfgmod.DATA_DIR = self.old

    def write(self, obj):
        self.cfg_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    def disk(self):
        return json.loads(self.cfg_path.read_text(encoding="utf-8"))


def new_cfg(env, extra=None):
    data = {"onboarding": {"completed": True, "skipped": False, "version": "1.9.2",
                           "completed_at": "2026-12-27 00:00:00"}}
    if extra:
        data.update(extra)
    env.write(data)
    return cfgmod.Config()


try:
    # ---------- 纯函数 ----------
    all4 = ["clock", "weather", "date", "music"]
    check("norm_dedupe_order", cfgmod.normalize_ball_mounted(["weather", "clock", "weather", "x", "date"])
          == ["weather", "clock", "date"])
    check("norm_cap5", len(cfgmod.normalize_ball_mounted(all4 + ["x"])) == 4)
    check("mirror", cfgmod.ball_mounted_mirror(["weather", "clock"]) == ["clock", "weather"])
    check("candidates", cfgmod.ball_candidate_functions(["clock", "date"]) == ["weather", "music"])
    check("add", cfgmod.ball_add_mounted(["clock"], "music") == ["clock", "music"]
          and cfgmod.ball_add_mounted(["clock"], "clock") == ["clock"]
          and cfgmod.ball_add_mounted(all4, "clock") == all4)
    check("remove", cfgmod.ball_remove_mounted(["clock", "music"], "music") == ["clock"]
          and cfgmod.ball_remove_mounted(["clock"], "weather") == ["clock"])
    check("move", cfgmod.ball_move_mounted(["clock", "weather", "date"], 0, 1) == ["weather", "clock", "date"]
          and cfgmod.ball_move_mounted(["clock", "weather"], 0, -1) == ["clock", "weather"]
          and cfgmod.ball_move_mounted(["clock", "weather"], 1, 1) == ["clock", "weather"])
    check("reorder", cfgmod.ball_reorder_mounted(["clock", "weather", "date"], ["date", "clock"])
          == ["date", "clock", "weather"])
    check("legacy_available", cfgmod.ball_legacy_available_to_mounted(
        ["weather", "clock"], ["clock", "weather", "music"]) == ["weather", "clock", "music"])

    # ---------- T01 A–D 兼容（保持 T01 语义） ----------
    with Isolated("ball_a") as env:
        env.write({"island": {"ball_available": ["weather", "clock", "date"]},
                   "station": {"drag_action": "move"}})
        a = cfgmod.Config()
        state1 = (a.get("island.ball_mounted"), a.get("island.ball_available"))
        a2 = cfgmod.Config()
        state2 = (a2.get("island.ball_mounted"), a2.get("island.ball_available"))
        check("BALL-A", state1 == (["clock", "weather", "date"], ["clock", "weather", "date"])
              and state2 == state1 and "ball_mounted_recovered_v1" in (a.last_migration.get("migrations") or [])
              and state1[1] == cfgmod.ball_mounted_mirror(state1[0])
              and not a2.last_migration.get("need_persist"), str(state1))

    with Isolated("ball_b") as env:
        env.write({"island": {"ball_mounted": [], "ball_available": ["clock", "weather"]}})
        b = cfgmod.Config()
        b2 = cfgmod.Config()
        check("BALL-B", b.get("island.ball_mounted") == [] and b.get("island.ball_available") == []
              and b2.get("island.ball_mounted") == [] and b2.get("island.ball_available") == []
              and "ball_mounted_recovered_v1" not in (b.last_migration.get("migrations") or [])
              and "ball_available_synced_v1" in (b.last_migration.get("migrations") or [])
              and not b2.last_migration.get("need_persist"))

    with Isolated("ball_c") as env:
        env.write({"island": {"ball_mounted": ["weather", "clock"]}})
        c = cfgmod.Config()
        c2 = cfgmod.Config()
        check("BALL-C", c.get("island.ball_mounted") == ["weather", "clock"]
              and c.get("island.ball_available") == ["clock", "weather"]
              and "ball_available_recovered_v1" in (c.last_migration.get("migrations") or [])
              and not c2.last_migration.get("need_persist"))

    with Isolated("ball_d") as env:
        env.write({"island": {"ball_mounted": [], "ball_available": []}})
        d = cfgmod.Config()
        d2 = cfgmod.Config()
        check("BALL-D", d.get("island.ball_mounted") == [] and d.get("island.ball_available") == []
              and d2.get("island.ball_mounted") == [] and d2.get("island.ball_available") == []
              and not d2.last_migration.get("need_persist"))

    # ---------- T05 D：冲突以 mounted 为准并同步兼容字段 ----------
    with Isolated("conflict") as env:
        env.write({"island": {"ball_mounted": ["weather", "clock"],
                              "ball_available": ["weather", "clock", "music"]}})
        c = cfgmod.Config()
        disk1 = env.disk()
        c2 = cfgmod.Config()
        check("T05-compat-D", c.get("island.ball_mounted") == ["weather", "clock"]
              and c.get("island.ball_available") == ["clock", "weather"]
              and disk1["island"]["ball_available"] == ["clock", "weather"]
              and "ball_available_synced_v1" in (c.last_migration.get("migrations") or [])
              and c2.get("island.ball_available") == ["clock", "weather"]
              and not c2.last_migration.get("need_persist"), str(disk1["island"]))

    # ---------- E 重复项保留首次位置；F 未注册丢弃且不破坏其他配置 ----------
    with Isolated("dupe_unknown") as env:
        env.write({"island": {"ball_mounted": ["weather", "clock", "weather", "bogus", "date"],
                              "ball_available": ["clock", "clock", "bogus", "weather"]},
                   "island_ext": {"keep": 1}, "future": {"nested": [1, 2]}})
        c = cfgmod.Config()
        c2 = cfgmod.Config()
        check("T05-compat-EF", c.get("island.ball_mounted") == ["weather", "clock", "date"]
              and c.get("island.ball_available") == ["clock", "weather", "date"]
              and c.get("island_ext.keep") == 1 and c.get("future.nested") == [1, 2]
              and not c2.last_migration.get("need_persist"), str(c.get("island.ball_mounted")))

    # ---------- set_many 单次写盘与失败回滚 ----------
    with Isolated("set_many") as env:
        c = new_cfg(env)
        saves = []
        orig_save = cfgmod.Config.save

        def counting(self):
            saves.append(1)
            return orig_save(self)

        cfgmod.Config.save = counting
        try:
            c.set_many({"island.ball_mounted": ["weather", "clock"],
                        "island.ball_available": ["clock", "weather"]}, save=True)
            ok_one = len(saves) == 1
            disk = env.disk()
            ok_disk = disk["island"]["ball_mounted"] == ["weather", "clock"]
        finally:
            cfgmod.Config.save = orig_save

        def fail(self):
            raise OSError("disk full")

        c.set_preview("ui.card_scrim_top", 42.0)
        before_data = json.dumps(c.data, sort_keys=True, ensure_ascii=False)
        before_disk = env.cfg_path.read_bytes()
        cfgmod.Config.save = fail
        try:
            raised = False
            try:
                c.set_many({"island.ball_mounted": ["clock"],
                            "island.ball_available": ["clock"]}, save=True)
            except OSError:
                raised = True
        finally:
            cfgmod.Config.save = orig_save
        check("set_many", ok_one and ok_disk and raised
              and c.get("island.ball_mounted") == ["weather", "clock"]
              and c.get("island.ball_available") == ["clock", "weather"]
              and json.dumps(c.data, sort_keys=True, ensure_ascii=False) == before_data
              and env.cfg_path.read_bytes() == before_disk
              and c.has_previews(), f"saves={len(saves)}")

    # ---------- T05 R2：镜像一致性补充 ----------
    with Isolated("mirror_b") as env:
        env.write({"island": {"ball_mounted": [], "ball_available": ["clock", "weather", "date", "music"]}})
        b = cfgmod.Config()
        d1 = env.disk()
        b2 = cfgmod.Config()
        check("mirror_explicit_empty_mounted", b.get("island.ball_mounted") == []
              and b.get("island.ball_available") == [] and d1["island"]["ball_available"] == []
              and b2.get("island.ball_available") == [] and not b2.last_migration.get("need_persist"))

    with Isolated("mirror_c") as env:
        env.write({"island": {"ball_mounted": ["weather", "clock"], "ball_available": []}})
        c = cfgmod.Config()
        d1 = env.disk()
        c2 = cfgmod.Config()
        check("mirror_nonempty_empty_available", c.get("island.ball_mounted") == ["weather", "clock"]
              and c.get("island.ball_available") == ["clock", "weather"]
              and d1["island"]["ball_available"] == ["clock", "weather"]
              and not c2.last_migration.get("need_persist"))

    with Isolated("mirror_consistent") as env:
        env.write({"config_meta": {"schema_version": cfgmod.CONFIG_SCHEMA_VERSION,
                                   "dev_enabled_by_user": False},
                   "island": {"ball_mounted": ["weather", "clock"],
                              "ball_available": ["clock", "weather"]}})
        before_bytes = env.cfg_path.read_bytes()
        saves = []
        orig_save = cfgmod.Config.save

        def counting(self):
            saves.append(1)
            return orig_save(self)

        cfgmod.Config.save = counting
        try:
            c = cfgmod.Config()
        finally:
            cfgmod.Config.save = orig_save
        check("mirror_consistent_no_write", c.get("island.ball_mounted") == ["weather", "clock"]
              and c.get("island.ball_available") == ["clock", "weather"]
              and not c.last_migration.get("need_persist") and len(saves) == 0
              and env.cfg_path.read_bytes() == before_bytes, f"saves={len(saves)}")

    with Isolated("mirror_double_empty") as env:
        env.write({"config_meta": {"schema_version": cfgmod.CONFIG_SCHEMA_VERSION,
                                   "dev_enabled_by_user": False},
                   "island": {"ball_mounted": [], "ball_available": []}})
        before_bytes = env.cfg_path.read_bytes()
        saves = []
        orig_save = cfgmod.Config.save

        def counting(self):
            saves.append(1)
            return orig_save(self)

        cfgmod.Config.save = counting
        try:
            c = cfgmod.Config()
        finally:
            cfgmod.Config.save = orig_save
        check("mirror_double_empty_no_write", c.get("island.ball_mounted") == []
              and c.get("island.ball_available") == [] and len(saves) == 0
              and env.cfg_path.read_bytes() == before_bytes)

    # ---------- 预设替换：冲突同步 / 显式空挂载不补齐 ----------
    with Isolated("preset_replace") as env:
        c = new_cfg(env)
        c.replace_data({"island": {"ball_mounted": ["music"], "ball_available": ["clock", "music"]}},
                       backup=False)
        ok1 = (c.get("island.ball_mounted") == ["music"]
               and c.get("island.ball_available") == ["music"])
        c.replace_data({"island": {"ball_mounted": [], "ball_available": all4}}, backup=False)
        ok2 = (c.get("island.ball_mounted") == [] and c.get("island.ball_available") == [])
        check("preset_replace_ball", ok1 and ok2,
              {"conflict": c.get("island.ball_available"), "empty": c.get("island.ball_mounted")})
finally:
    shutil.rmtree(BASE, ignore_errors=True)

print("ALL PASS" if not FAILS else "FAILED: " + ", ".join(FAILS))
sys.exit(0 if not FAILS else 1)
