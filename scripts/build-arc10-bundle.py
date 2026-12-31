#!/usr/bin/env python3
"""把 ARC10 V2 Model 3 / Model Y 离线包转换成「车辆模型」App 可直接导入的数据包。

输入：assets/arc10/ARC10_Model3_Offline.zip、ARC10_ModelY_Offline.zip
输出：
  assets/arc10/arc10-bundle.tar.gz            （两车型合并）
  assets/arc10/arc10-bundle-MODEL_Y.tar.gz    （仅 Model Y 10 款）
  assets/arc10/arc10-bundle-MODEL_3.tar.gz    （仅 Model 3 10 款）
每个车型只保留 3 张旋转预览图（0°/120°/240°），清单同步裁剪，减小车机占用。
"""
import hashlib
import io
import json
import os
import tarfile
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(BASE, "assets", "arc10")
FACTORY_SHA = "c87b77f94d0cb5871e52e81ac01ff29b68f5fd1f41a77a7e33fe004ced9eabf0"

PACKAGES = [
    ("ARC10_Model3_Offline.zip", "https://github.com/arc10/ARC10_Model3_Offline", "MODEL_3"),
    ("ARC10_ModelY_Offline.zip", "https://github.com/arc10/ARC10_ModelY_Offline", "MODEL_Y"),
]

bundles = {}
pictures = {}
models = {}
sources = {}
index = {}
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
    sources.setdefault(car, []).append({"link": link, "enabled": False, "id": sid, "car": car})
    bundles.setdefault(car, {})
    models.setdefault(car, {})
    pictures.setdefault(car, {})
    index.setdefault(car, [])
    patched_models = []
    for m in manifest["models"]:
        assert m["requires"]["cars"] == [car], (m["id"], m["requires"])
        # 消除「未测试」误报；needs 指向其它车机版本脚本，离线包自带资源不需要
        m["requires"]["base_sha256"] = [FACTORY_SHA]
        m["needs"] = []
        # 每个车型只保留 3 张旋转预览图（0°/120°/240°），不保留连拍和 shot 图
        spin_all = m["preview"]["spin"]
        if len(spin_all) > 3:
            step = len(spin_all) / 3.0
            keep = [spin_all[int(i * step)] for i in range(3)]
        else:
            keep = spin_all
        m["preview"] = {"spin": keep, "shots": []}

        short = m["root"].split("/")[1]
        res_prefix = m["root"].rstrip("/") + "/"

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
        put(models[car], mkey + "files.zip", buf.getvalue())
        put(models[car], mkey + "model.json", json.dumps(
            {"key": key, "source": "ARC 10", "commit": "offline", "model": m},
            ensure_ascii=False, separators=(",", ":")).encode())
        stat["models"] += 1

        # 预览图按 App 约定存到 pictures/<pictures_id>/<sha256 前 20 位>.jpg
        # pictures_id 与 apviz-modelsd 的 Model::pictures_id() 保持一致：
        # sha256( 所有 spin.sha256 顺序拼接 + 所有 (shot.title + shot.sha256) 顺序拼接 ) 前 24 位
        pic_key = "".join(x["sha256"] for x in m["preview"]["spin"]) + \
                  "".join((x.get("title", "") + x["sha256"]) for x in m["preview"]["shots"])
        pic_id = hashlib.sha256(pic_key.encode("utf-8")).hexdigest()[:24]
        for p in m["preview"]["spin"] + m["preview"]["shots"]:
            data = z.read(p["path"])
            assert hashlib.sha256(data).hexdigest() == p["sha256"], (m["id"], p["path"])
            assert len(data) == p["size"], (m["id"], p["path"])
            put(pictures[car], "pictures/" + pic_id + "/" + p["sha256"][:20] + ".jpg", data)
            stat["pictures"] += 1
        patched_models.append(m)
        index[car].append({"id": m["id"], "name": m["name"], "car": car,
                           "source": link, "source_id": sid, "root": short,
                           "pictures_id": pic_id,
                           "version": m["version"], "author": m["author"]})

    manifest["models"] = patched_models
    put(bundles[car], "catalog/" + sid + ".json", json.dumps(
        {"commit": "offline", "manifest": json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))},
        ensure_ascii=False, separators=(",", ":")).encode())
    print(f"[build-arc10] {filename}: {car} id={sid} models={len(patched_models)}")


def write_bundle(path, cars):
    with tarfile.open(path, "w:gz") as tf:
        def add(name, data):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(data))
        all_bundle, all_models, all_pics = {}, {}, {}
        all_src, all_idx = [], []
        for c in cars:
            all_bundle.update(bundles[c])
            all_models.update(models[c])
            all_pics.update(pictures[c])
            all_src.extend(sources[c])
            all_idx.extend(index[c])
        for name, data in sorted(all_bundle.items()):
            add(name, data)
        for name, data in sorted(all_models.items()):
            add(name, data)
        for name, data in sorted(all_pics.items()):
            add(name, data)
        add("arc10-sources.json", json.dumps(
            [{"link": s["link"], "enabled": False} for s in all_src],
            ensure_ascii=False, separators=(",", ":")).encode())
        add("arc10-models.json", json.dumps(all_idx, ensure_ascii=False, indent=1).encode())


OUT_ALL = os.path.join(ASSETS, "arc10-bundle.tar.gz")
write_bundle(OUT_ALL, ["MODEL_3", "MODEL_Y"])
for c in ("MODEL_3", "MODEL_Y"):
    write_bundle(os.path.join(ASSETS, f"arc10-bundle-{c}.tar.gz"), [c])
for p in [OUT_ALL, os.path.join(ASSETS, "arc10-bundle-MODEL_3.tar.gz"), os.path.join(ASSETS, "arc10-bundle-MODEL_Y.tar.gz")]:
    print(f"[build-arc10] {p}  ({os.path.getsize(p)/1048576:.2f} MB)")
print(f"[build-arc10] models={stat['models']} files={stat['files']} pictures={stat['pictures']}")
