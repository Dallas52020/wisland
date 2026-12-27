# -*- coding: utf-8 -*-
"""T01 配置校验与迁移回归测试（自包含、全程隔离临时目录；无真实密钥/个人数据）。

运行：runtime\python.exe -B tests\test_settings_t01_config.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(tempfile.mkdtemp(prefix="wisland_t01_repo_test_"))
os.environ["WHISLAND_CONFIG_PATH"] = str(BASE / "_module" / "config.json")
os.environ["WHISLAND_DATA_DIR"] = str(BASE / "_module_data")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wisland.core import config as cfgmod  # noqa: E402
from wisland.core import preset as presetmod  # noqa: E402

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
        return self

    def __exit__(self, *a):
        cfgmod.CONFIG_PATH, cfgmod.DATA_DIR = self.old

    def write(self, obj):
        if isinstance(obj, (bytes, bytearray)):
            self.cfg_path.write_bytes(bytes(obj))
        elif isinstance(obj, dict):
            self.cfg_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            self.cfg_path.write_text(str(obj), encoding="utf-8")


def new_cfg():
    return cfgmod.Config()


try:
    # 1) 新用户默认
    with Isolated("fresh") as iso:
        c = new_cfg()
        check("defaults", c.get("dev.enabled") is False and c.get("station.drag_action") == "copy"
              and c.get("island.theme") == "black" and c.get("island.ball_mounted") == []
              and c.get("config_meta") == {"schema_version": 2, "dev_enabled_by_user": False})
        exp0 = presetmod.export_preset(c)
        hk0 = c.get("apps.restore_hotkey") or {}
        expect0 = len(presetmod.PRESET_SHAREABLE_PATHS) + len([k for k in hk0 if isinstance(hk0.get(k), str)])
        check("preset_shareable_count", len(exp0["items"]) == expect0 == 96
              and not any("api_key" in k or k == "mail.imap" for k in exp0["items"])
              and "api_key" not in json.dumps(exp0, ensure_ascii=False).lower())
        leaves = [p for p, _ in cfgmod.iter_leaf_settings()]
        check("no_duplicate_leaves", len(leaves) == len(set(leaves)) == 160)  # T08: 新增内部字段 onboarding.legacy_record

    # 2) 旧配置迁移：保留有效 move/非默认主题/挂载顺序、dev 关闭、home 移除、幂等
    with Isolated("q01") as iso:
        iso.write({"island": {"theme": "light", "hidden_pages": ["weather", "home"],
                              "ball_mounted": ["weather", "clock"], "ball_available": ["weather", "clock", "music"]},
                   "station": {"drag_action": "move"}, "dev": {"enabled": True},
                   "future_ext": {"keep": True}})
        c1 = new_cfg()
        data1 = json.dumps(c1.data, sort_keys=True, ensure_ascii=False)
        c2 = new_cfg()
        data2 = json.dumps(c2.data, sort_keys=True, ensure_ascii=False)
        check("q01_migrate", c1.get("island.theme") == "light" and c1.get("station.drag_action") == "move"
              and c1.get("island.ball_mounted") == ["weather", "clock"]
              and c1.get("island.ball_available") == ["clock", "weather"]
              and c1.get("island.hidden_pages") == ["weather"] and c1.get("dev.enabled") is False
              and c1.get("future_ext.keep") is True and c1.get("config_meta.schema_version") == 2)
        check("q01_idempotent", data1 == data2 and not c2.last_migration.get("need_persist"))

    # 3) 灵动球挂载兼容：缺失 ball_mounted vs 显式空数组
    with Isolated("ball_a") as iso:
        iso.write({"island": {"ball_available": ["weather", "clock", "date"]}, "station": {"drag_action": "move"}})
        a = new_cfg()
        a_state = (list(a.get("island.ball_mounted") or []), list(a.get("island.ball_available") or []))
        a_re = new_cfg()
        a_state2 = (list(a_re.get("island.ball_mounted") or []), list(a_re.get("island.ball_available") or []))
        check("ball_missing_recovers", a_state == (["clock", "weather", "date"], ["clock", "weather", "date"])
              and a_state2 == a_state and "ball_mounted_recovered_v1" in (a.last_migration.get("migrations") or [])
              and a_state[1] == cfgmod.ball_mounted_mirror(a_state[0]))
    with Isolated("ball_b") as iso:
        iso.write({"island": {"ball_mounted": [], "ball_available": ["clock", "weather"]}})
        b = new_cfg()
        b_state = (list(b.get("island.ball_mounted") or []), list(b.get("island.ball_available") or []))
        b_re = new_cfg()
        b_state2 = (list(b_re.get("island.ball_mounted") or []), list(b_re.get("island.ball_available") or []))
        check("ball_explicit_empty_kept", b_state == ([], []) and b_state2 == b_state
              and b_state != a_state and "ball_mounted_recovered_v1" not in (b.last_migration.get("migrations") or [])
              and "ball_available_synced_v1" in (b.last_migration.get("migrations") or [])
              and not b_re.last_migration.get("need_persist"))
    with Isolated("ball_c") as iso:
        iso.write({"island": {"ball_mounted": ["weather", "clock"]}})
        c = new_cfg()
        check("available_missing_filled", c.get("island.ball_mounted") == ["weather", "clock"]
              and c.get("island.ball_available") == ["clock", "weather"])
        check("available_missing_mirror_consistent",
              c.get("island.ball_available") == cfgmod.ball_mounted_mirror(c.get("island.ball_mounted"))
              and "ball_available_recovered_v1" in (c.last_migration.get("migrations") or []))
    with Isolated("ball_c2") as iso:
        iso.write({"island": {"ball_mounted": ["weather", "clock"], "ball_available": []}})
        c2 = new_cfg()
        check("available_explicit_empty_filled", c2.get("island.ball_mounted") == ["weather", "clock"]
              and c2.get("island.ball_available") == ["clock", "weather"]
              and c2.get("island.ball_available") == cfgmod.ball_mounted_mirror(c2.get("island.ball_mounted")))
    with Isolated("ball_d") as iso:
        iso.write({"island": {"ball_mounted": [], "ball_available": []}})
        d = new_cfg()
        d_re = new_cfg()
        check("ball_double_empty_idempotent", d.get("island.ball_mounted") == [] and d.get("island.ball_available") == []
              and not d_re.last_migration.get("need_persist")
              and "ball_available_synced_v1" not in (d.last_migration.get("migrations") or []))

    # 4) 热键五类兼容 + 导出/导入/重启
    hk_cases = [
        ("flat", {"weixin.exe": "Ctrl+Alt+1"}, "Ctrl+Alt+1"),
        ("nested", {"weixin": {"exe": "Ctrl+Alt+1"}}, "Ctrl+Alt+1"),
        ("both_same", {"weixin.exe": "Ctrl+Alt+1", "weixin": {"exe": "Ctrl+Alt+1"}}, "Ctrl+Alt+1"),
        ("conflict", {"weixin.exe": "Ctrl+Alt+1", "weixin": {"exe": "Ctrl+Alt+2"}}, "Ctrl+Alt+1"),
    ]
    for name, raw, want in hk_cases:
        with Isolated("hk_" + name) as iso:
            iso.write({"apps": {"restore_hotkey": raw}})
            c = new_cfg()
            got = c.get("apps.restore_hotkey") or {}
            check(f"hotkey_{name}", got == {"weixin.exe": want, "wechat.exe": "Ctrl+Alt+W"}
                  and got.get("weixin.exe") == want and isinstance(got.get("weixin.exe"), str))
    with Isolated("hk_custom") as iso:
        iso.write({"apps": {"restore_hotkey": {"weixin.exe": "Ctrl+Alt+9", "my.app.exe": "Ctrl+Alt+8"}}})
        c = new_cfg()
        exp = presetmod.export_preset(c)
        hk1 = c.get("apps.restore_hotkey") or {}
        expect1 = len(presetmod.PRESET_SHAREABLE_PATHS) + len([k for k in hk1 if isinstance(hk1.get(k), str)])
        check("hotkey_custom_export", len(exp["items"]) == expect1 == 97
              and exp["items"]["apps.restore_hotkey.my.app.exe"]["value"] == "Ctrl+Alt+8")
        res = presetmod.validate_preset(exp)
        with Isolated("hk_import") as iso2:
            dst = new_cfg()
            ok = False
            if res.ok:
                presetmod.apply_preset(dst, res, iso2.data_dir / "config_backups")
                ok = True
            dst2 = new_cfg()
            check("hotkey_import_restart", ok
                  and dst2.get("apps.restore_hotkey") == {"weixin.exe": "Ctrl+Alt+9", "wechat.exe": "Ctrl+Alt+W",
                                                          "my.app.exe": "Ctrl+Alt+8"})

    # 5) 损坏配置不覆盖 + 宽容修复 + 预设严格校验
    with Isolated("broken") as iso:
        iso.write('{"island": {,,}')
        c = new_cfg()
        check("corrupt_kept", c.load() is False and iso.cfg_path.read_text(encoding="utf-8") == '{"island": {,,}'
              and len(list((iso.data_dir / "config_backups").glob("config_corrupt_*.json"))) == 1)
    with Isolated("abnormal") as iso:
        iso.write({"island": {"theme": "neon", "ball_mounted": ["clock", "clock", "weather", "date", "music", "x"],
                              "hidden_pages": ["home", "stock"]},
                   "station": {"drag_action": "teleport"}, "future": {"keep": 1}})
        c = new_cfg()
        check("lenient_repair", c.get("island.theme") == "black"
              and c.get("island.ball_mounted") == ["clock", "weather", "date", "music"]
              and c.get("island.hidden_pages") == ["stock"] and c.get("station.drag_action") == "copy"
              and c.get("future.keep") == 1)
    with Isolated("preset_strict") as iso:
        c = new_cfg()
        before = json.dumps(c.data, sort_keys=True)
        bad = {"format": presetmod.FORMAT, "format_version": 1, "items": {
            "island.theme": {"name": "island.theme", "value": "neon", "type": "string"}}}
        check("preset_strict_reject", presetmod.validate_preset(bad).ok is False
              and json.dumps(c.data, sort_keys=True) == before)
finally:
    shutil.rmtree(BASE, ignore_errors=True)

print(f"SUMMARY total={len(FAILS)} failures" if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
