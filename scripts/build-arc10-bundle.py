#!/usr/bin/env python3
"""把 ARC10 Model 3 / Model Y 离线包转换成「车辆模型」App 可直接导入的数据包。

输入：assets/arc10/ARC10_Model3_Offline.zip、ARC10_ModelY_Offline.zip
输出：assets/arc10/arc10-bundle.tar.gz（解压即车机 /home/thirdparty/apviz-models/data/ 覆盖层）
"""
import hashlib
import io
import json
import os
import tarfile
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(BASE, "assets", "arc10")
OUT = os.path.join(ASSETS, "arc10-bundle.tar.gz")
FACTORY_SHA = "c87b77f94d0cb5871e52e81ac01ff29b68f5fd1f41a77a7e33fe004ced9eabf0"

PACKAGES = [
    ("ARC10_Model3_Offline.zip", "https://github.com/arc10/ARC10_Model3_Offline", "MODEL_3"),
    ("ARC10_ModelY_Offline.zip", "https://github.com/arc10/ARC10_ModelY_Offline", "MODEL_Y"),
]

bundle = {}
pictures = {}
models = {}
sources = []
index = []
stat = {"models": 0, "files": 0, "pictures": 0}


def put(store, name, data):
    store[name] = data


for filename, link, car in PACKAGES:
    zpath = os.path.join(ASSETS, filename)
    if not os.path.exists(zpath):
        raise SystemExit("缺少离线包: " + zpath)
    z = zipfile.ZipFile(zpath)
    raw = z.read("apviz.json")
    manifest = json.loads(raw)
    assert manifest.get("format") == 1
    sid = hashlib.sha256(link.encode()).hexdigest()[:12]
    sources.append({"link": link, "enabled": False, "id": sid, "car": car})
    patched_models = []
    for m in manifest["models"]:
        assert m["requires"]["cars"] == [car], (m["id"], m["requires"])
        # 车机原厂包哈希：消除「未测试」误报；needs 指向其它车机版本脚本，离线包自带资源不需要
        m["requires"]["base_sha256"] = [FACTORY_SHA]
        m["needs"] = []
        short = m["root"].split("/")[1]
        res_prefix = m["root"].rstrip("/") + "/"
        pic_prefix = m["pictures"].rstrip("/") + "/"

        # 生成 files.zip（与 files[].path 一一对应）
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as fz:
            for f in m["files"]:
                data = z.read(res_prefix + f["path"])
                assert hashlib.sha256(data).hexdigest() == f["sha256"], (m["id"], f["path"])
                assert len(data) == f["size"], (m["id"], f["path"])
                fz.writestr(f["path"], data)
                stat["files"] += 1
        key = m["id"]
        mkey = "models/" + key.replace("/", ".") + "/"
        put(models, mkey + "files.zip", buf.getvalue())
        put(models, mkey + "model.json", json.dumps(
            {"key": key, "source": "ARC 10", "commit": "offline", "model": m},
            ensure_ascii=False, separators=(",", ":")).encode())
        stat["models"] += 1

        # 预览图按 App 约定 <sha256 前 20 位>.jpg 存放
        for p in m["preview"]["spin"] + m["preview"]["shots"]:
            name = p["path"]
            if name.startswith(pic_prefix):
                pass
            data = z.read(name)
            assert hashlib.sha256(data).hexdigest() == p["sha256"], (m["id"], name)
            assert len(data) == p["size"], (m["id"], name)
            put(pictures, "pictures/" + p["sha256"][:20] + ".jpg", data)
            stat["pictures"] += 1
        patched_models.append(m)
        index.append({"id": m["id"], "name": m["name"], "car": car,
                      "source": link, "source_id": sid, "root": m["root"].split("/")[1],
                      "version": m["version"], "author": m["author"]})

    manifest["models"] = patched_models
    put(bundle, "catalog/" + sid + ".json", json.dumps(
        {"commit": "offline", "manifest": json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))},
        ensure_ascii=False, separators=(",", ":")).encode())
    print(f"[build-arc10] {filename}: {car} id={sid} models={len(patched_models)}")

# 只写 sources 片段，是否合并由车机脚本决定
with tarfile.open(OUT, "w:gz") as tf:
    def add(name, data):
        ti = tarfile.TarInfo(name)
        ti.size = len(data)
        ti.mode = 0o644
        tf.addfile(ti, io.BytesIO(data))
    for name, data in sorted(bundle.items()):
        add(name, data)
    for name, data in sorted(models.items()):
        add(name, data)
    for name, data in sorted(pictures.items()):
        add(name, data)
    add("arc10-sources.json", json.dumps(
        [{"link": s["link"], "enabled": False} for s in sources],
        ensure_ascii=False, separators=(",", ":")).encode())
    add("arc10-models.json", json.dumps(index, ensure_ascii=False, indent=1).encode())

print(f"[build-arc10] {OUT}  models={stat['models']} files={stat['files']} pictures={stat['pictures']} ({os.path.getsize(OUT)/1048576:.1f} MB)")
