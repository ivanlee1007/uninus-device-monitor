#!/usr/bin/env python3
"""M6 gate: real HACS install chain against a real release on a clean instance.

Runs on Linux (CI ubuntu runner). Boots a pristine Home Assistant, installs HACS
from the official release zip, adds this repository as a HACS custom repository,
installs the requested release version through HACS, verifies the on-disk bytes
match the release zip, creates the config entry, verifies the four services and
the served card bytes, then uninstalls: entry delete must leave zero service
residue and the HACS uninstall must remove the files.

Usage: python scripts/hacs_gate.py --config DIR --python PY --version v0.7.4
       [--hacs-zip PATH] [--release-zip PATH] [--repo SLUG]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request
import zipfile

DOMAIN = "uninus_device_monitor"
SERVICES = (
    "acknowledge_alert",
    "evaluate_health",
    "pause_rule_notifications",
    "resume_rule_notifications",
)


def http_json(method: str, url: str, token: str | None = None, body: dict | None = None,
              form: bool = False):
    data = None
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if body is not None:
        if form:
            from urllib.parse import urlencode
            data = urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:  # noqa: PERF203
        raw = err.read().decode()
        try:
            return err.code, json.loads(raw)
        except ValueError:
            return err.code, raw


def download(url: str, dest: pathlib.Path) -> pathlib.Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"download {url}", flush=True)
    urllib.request.urlretrieve(url, dest)
    return dest


async def ws_call(url: str, token: str, msg: dict, timeout: float = 60.0):
    import aiohttp

    async with aiohttp.ClientSession() as session:
        # HACS repositories/list can exceed aiohttp's 4 MiB default frame limit.
        async with session.ws_connect(url, max_msg_size=64 * 1024 * 1024) as ws:
            await ws.send_json({"type": "auth", "access_token": token})
            # The server prompts with auth_required on connect; skip prompts
            # until the auth verdict arrives.
            while True:
                reply = json.loads(await ws.receive_str())
                if reply.get("type") in ("auth_ok", "auth_invalid"):
                    break
            if reply.get("type") != "auth_ok":
                raise SystemExit(f"hacs gate: ws auth failed: {reply}")
            await ws.send_json(msg)
            while True:
                raw = await asyncio.wait_for(ws.receive_str(), timeout)
                reply = json.loads(raw)
                if reply.get("id") == msg.get("id"):
                    return reply


def sha16(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--python", required=True)
    parser.add_argument("--version", default="v0.7.4")
    parser.add_argument("--hacs-zip", default=None)
    parser.add_argument("--release-zip", default=None)
    parser.add_argument("--repo", default="ivanlee1007/uninus-device-monitor")
    parser.add_argument("--ha-version", default="2026.10.4")
    args = parser.parse_args()

    cfg = pathlib.Path(args.config)
    (cfg / "custom_components").mkdir(parents=True, exist_ok=True)
    (cfg / "www").mkdir(parents=True, exist_ok=True)
    (cfg / "configuration.yaml").write_text("default_config:\n", encoding="utf-8")

    scratch = cfg.parent / "_gate_cache"
    hacs_zip = pathlib.Path(args.hacs_zip) if args.hacs_zip else download(
        "https://github.com/hacs/integration/releases/latest/download/hacs.zip",
        scratch / "hacs.zip")
    release_zip = pathlib.Path(args.release_zip) if args.release_zip else download(
        f"https://github.com/{args.repo}/releases/download/{args.version}/"
        f"uninus-device-monitor-{args.version[1:]}.zip",
        scratch / f"release-{args.version}.zip")

    # HACS into custom_components (zip root is the hacs package itself).
    with zipfile.ZipFile(hacs_zip) as zf:
        target = cfg / "custom_components" / "hacs"
        target.mkdir(parents=True, exist_ok=True)
        for member in zf.namelist():
            if member.endswith("/"):
                continue
            dest = target / member
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(member))

    # HACS config entries normally require the interactive GitHub device
    # flow (no headless path). The device flow is config-flow-only: HACS
    # runtime needs no account. Seed the entry via HA's own storage file
    # (the fixture technique HA's test suite uses) before first boot.
    import uuid

    seed = {
        "data": {
            "minor_version": 1,
            "entries": [{
                "entry_id": str(uuid.uuid4()),
                "version": 1,
                "minor_version": 1,
                "domain": "hacs",
                "title": "HACS",
                "data": {},
                "options": {},
                "pref_disable_new_entities": False,
                "pref_disable_polling": False,
                "source": "user",
                "unique_id": None,
                "disabled_by": None,
            }],
        },
        "key": "core.config_entries",
        "minor_version": 1,
        "version": 1,
    }
    storage = cfg / ".storage"
    storage.mkdir(parents=True, exist_ok=True)
    (storage / "core.config_entries").write_text(
        json.dumps(seed), encoding="utf-8")

    container = "udm-hacs-gate"
    subprocess.run(["docker", "rm", "-f", container], capture_output=True)
    subprocess.run([
        "docker", "run", "-d", "--name", container,
        "-p", "8123:8123", "-v", f"{cfg}:/config",
        "homeassistant/home-assistant:2026.10",
    ], check=True)
    base = "http://127.0.0.1:8123"
    try:
        for _ in range(90):
            time.sleep(2)
            running = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.Running}}", container],
                capture_output=True, text=True).stdout.strip()
            if running != "true":
                logs = subprocess.run(["docker", "logs", container],
                                      capture_output=True, text=True).stdout
                raise SystemExit(
                    f"hacs gate: container exited early:\n{logs[-3000:]}"
                )
            try:
                status, _ = http_json("GET", base + "/api/")
                if status in (200, 401):
                    break
            except Exception:  # noqa: BLE001
                pass
        else:
            logs = subprocess.run(["docker", "logs", container],
                                  capture_output=True, text=True).stdout
            raise SystemExit(f"hacs gate: HA did not come up:\n{logs[-3000:]}")

        status, body = http_json("POST", base + "/api/onboarding/users", body={
            "name": "Gate Owner", "username": "gateowner",
            "password": "Gate-pass-074!", "client_id": "http://127.0.0.1:8123/",
            "language": "en"})
        if status != 200:
            raise SystemExit(f"hacs gate: onboarding failed {status} {body}")
        auth_code = body["auth_code"]
        status, body = http_json("POST", base + "/auth/token", body={
            "grant_type": "authorization_code", "client_id": "http://127.0.0.1:8123/",
            "code": auth_code}, form=True)
        if status != 200:
            raise SystemExit(f"hacs gate: token exchange failed {status} {body}")
        token = body["access_token"]
        print("onboarding+token OK", flush=True)

        # The seeded HACS entry must be loaded; the interactive device flow
        # has no headless path and is not part of HACS runtime.
        entries = http_json("GET", base + "/api/config/config_entries/entry",
                            token=token)[1]
        hacs = [e for e in entries if e.get("domain") == "hacs"]
        if not hacs:
            raise SystemExit(
                f"hacs gate: seeded HACS entry not loaded: {entries}")
        print(f"hacs entry loaded: {hacs[0]['entry_id']}", flush=True)

        ws_url = base.replace("http://", "ws://") + "/api/websocket"
        for _ in range(60):
            try:
                info = await ws_call(ws_url, token, {"id": 1, "type": "hacs/info"})
                if "result" in info:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2)
        else:
            raise SystemExit("hacs gate: hacs/info never answered")

        for _ in range(60):
            reply = await ws_call(ws_url, token,
                                  {"id": 2, "type": "hacs/repositories/add",
                                   "repository": args.repo, "category": "integration"})
            if "result" in reply:
                break
            time.sleep(2)
        repo_id = None
        for _ in range(60):
            listing = await ws_call(ws_url, token,
                                    {"id": 3, "type": "hacs/repositories/list",
                                     "categories": ["integration"]})
            for repo in listing.get("result", []):
                if repo.get("data", {}).get("repository") == args.repo or \
                        repo.get("repository") == args.repo or \
                        repo.get("full_name") == args.repo or repo.get("name") == args.repo:
                    repo_id = repo.get("id") or repo.get("data", {}).get("id") or repo.get("repository_id")
                    break
            if repo_id:
                break
            time.sleep(2)
        if not repo_id:
            raise SystemExit(f"hacs gate: repository {args.repo} not registered: "
                             f"{json.dumps(listing)[:400]}")
        print(f"hacs repository registered id={repo_id}", flush=True)

        reply = await ws_call(ws_url, token,
                              {"id": 4, "type": "hacs/repository/download",
                               "repository": str(repo_id), "version": args.version},
                              timeout=300)
        if "error" in reply:
            raise SystemExit(f"hacs gate: hacs download failed: {reply}")
        print("hacs download OK", flush=True)

        # Byte equality against two authoritative sources:
        #  * the git tag archive (in-tree bytes; HACS installs from this)
        #  * the release asset zip (built from the same tree bytes)
        # Paths are anchored under the archive's top directory so committed
        # evidence snapshots (docs/evidence/**/custom_components/...) can never
        # be mistaken for the installed tree.
        import tarfile

        tag_url = f"https://github.com/{args.repo}/archive/refs/tags/{args.version}.tar.gz"
        tag_path = download(tag_url, scratch / f"tag-{args.version}.tar.gz")
        checked = 0
        with tarfile.open(tag_path) as tf:
            for member in tf.getmembers():
                parts = member.name.split("/", 1)
                if len(parts) != 2 or not member.isfile():
                    continue
                rel = parts[1]
                if not rel.startswith(f"custom_components/{DOMAIN}/"):
                    continue
                disk = cfg / rel
                if not disk.exists():
                    raise SystemExit(f"hacs gate: missing on disk: {rel}")
                handle = tf.extractfile(member)
                if handle is None:
                    raise SystemExit(f"hacs gate: unreadable tag member: {rel}")
                tag_bytes = handle.read()
                disk_bytes = disk.read_bytes()
                if sha16(disk_bytes) != sha16(tag_bytes):
                    off = next((i for i, (x, y) in enumerate(zip(disk_bytes, tag_bytes))
                                if x != y), min(len(disk_bytes), len(tag_bytes)))
                    raise SystemExit(
                        f"hacs gate: tag-archive byte mismatch: {rel} "
                        f"disk={len(disk_bytes)}B tag={len(tag_bytes)}B firstdiff={off} "
                        f"disk[{off}:{off + 60}]={disk_bytes[off:off + 60]!r} "
                        f"tag[{off}:{off + 60}]={tag_bytes[off:off + 60]!r} "
                        f"checked_before={checked}"
                    )
                checked += 1
        print(f"disk bytes == tag archive bytes ({checked} files)", flush=True)

        with zipfile.ZipFile(release_zip) as zf:
            prefix = f"custom_components/{DOMAIN}/"
            checked = 0
            for member in zf.namelist():
                if not member.startswith(prefix) or member.endswith("/"):
                    continue
                disk = cfg / member
                if not disk.exists():
                    raise SystemExit(f"hacs gate: missing on disk: {member}")
                # The published asset was zipped through a Windows build that
                # normalized text files to CRLF (tree card.js is already CRLF,
                # tree .py files are LF); compare with both sides normalized.
                disk_bytes = disk.read_bytes().replace(b"\r\n", b"\n")
                zip_bytes = zf.read(member).replace(b"\r\n", b"\n")
                if sha16(disk_bytes) != sha16(zip_bytes):
                    off = next((i for i, (x, y) in enumerate(zip(disk_bytes, zip_bytes))
                                if x != y), min(len(disk_bytes), len(zip_bytes)))
                    raise SystemExit(
                        f"hacs gate: byte mismatch: {member} "
                        f"disk={len(disk_bytes)}B zip={len(zip_bytes)}B firstdiff={off} "
                        f"disk[{off}:{off + 60}]={disk_bytes[off:off + 60]!r} "
                        f"zip[{off}:{off + 60}]={zip_bytes[off:off + 60]!r}"
                    )
                checked += 1
        print(f"disk bytes == release zip bytes ({checked} files)", flush=True)

        # Real restart: HA discovers custom components at boot, so the
        # HACS-written integration needs a restart before its flow exists.
        subprocess.run(["docker", "restart", container], check=True)
        for _ in range(90):
            time.sleep(2)
            try:
                status, _ = http_json("GET", base + "/api/")
                if status in (200, 401):
                    break
            except Exception:  # noqa: BLE001
                pass
        else:
            raise SystemExit("hacs gate: HA did not come back after restart")
        print("restart after HACS install OK", flush=True)

        # Config entry + services + served card.
        status, body = http_json("POST", base + "/api/config/config_entries/flow",
                                 token=token, body={"handler": DOMAIN})
        flow_id = body.get("flow_id")
        while flow_id and isinstance(body, dict) and body.get("type") not in ("create_entry", None):
            status, body = http_json("POST",
                                     base + f"/api/config/config_entries/flow/{flow_id}",
                                     token=token, body={"user_input": {}})
            flow_id = body.get("flow_id")
        if not (isinstance(body, dict) and body.get("result")):
            raise SystemExit(f"hacs gate: config entry flow failed: {body}")
        await asyncio.sleep(5)
        status, services = http_json("GET", base + "/api/services", token=token)
        registered = {name for dom in services if dom.get("domain") == DOMAIN
                      for name in dom.get("services", [])}
        missing = set(SERVICES) - registered
        if missing:
            raise SystemExit(f"hacs gate: missing services: {missing}")
        print("config entry loaded, 4 services registered", flush=True)

        req = urllib.request.Request(
            base + f"/{DOMAIN}/uninus-device-monitor-card.js",
            headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            served = resp.read()
        with zipfile.ZipFile(release_zip) as zf:
            member = f"custom_components/{DOMAIN}/www/uninus-device-monitor-card.js"
            if sha16(served) != sha16(zf.read(member)):
                raise SystemExit("hacs gate: served card bytes != release zip")
        print("served card bytes == release zip", flush=True)

        # Uninstall: entry delete -> zero service residue.
        entries = http_json("GET", base + "/api/config/config_entries/entry", token=token)[1]
        our = [e for e in entries if e.get("domain") == DOMAIN]
        if not our:
            raise SystemExit("hacs gate: our config entry not found for uninstall")
        status, body = http_json("DELETE",
                                 base + f"/api/config/config_entries/entry/{our[0]['entry_id']}",
                                 token=token)
        if status not in (200, 204):
            raise SystemExit(f"hacs gate: entry delete failed {status}")
        await asyncio.sleep(5)
        services = http_json("GET", base + "/api/services", token=token)[1]
        residue = [name for dom in services if dom.get("domain") == DOMAIN
                   for name in dom.get("services", [])]
        if residue:
            raise SystemExit(f"hacs gate: service residue after uninstall: {residue}")
        print("uninstall: zero service residue", flush=True)

        # HACS uninstall removes the files.
        reply = await ws_call(ws_url, token,
                              {"id": 5, "type": "hacs/repository/remove",
                               "repository": str(repo_id)}, timeout=120)
        if "error" in reply:
            raise SystemExit(f"hacs gate: hacs remove failed: {reply}")
        await asyncio.sleep(5)
        if (cfg / "custom_components" / DOMAIN).exists():
            raise SystemExit("hacs gate: files survived HACS uninstall")
        print("hacs uninstall: files removed", flush=True)
        print("HACS_GATE_PASS", flush=True)
        return 0
    finally:
        logs = subprocess.run(["docker", "logs", container],
                              capture_output=True, text=True).stdout or ""
        (cfg / "hass-gate.log").write_text(logs, encoding="utf-8")
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))