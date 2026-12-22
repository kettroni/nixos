"""Safe, session-scoped NixOS configuration controller."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

MAX_FILE = 1024 * 1024
MAX_SNAPSHOT = 128 * 1024 * 1024
MAX_JOBS = 100
MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_STATUS_BYTES = 16000
MAX_READ_TEXT = 64 * 1024
STORE_RE = re.compile(r"/nix/store/[0123456789abcdfghijklmnpqrsvwxyz]{32}-nixos-system-[^/]+\Z")
INPUT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
HOST_RE = re.compile(r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\Z", re.ASCII)


class ControllerError(RuntimeError):
    """An expected configuration-controller failure."""


class Controller:
    def __init__(self, root, host, helper=None, runner=None):
        self.root = Path(root).resolve(strict=True)
        if not isinstance(host, str) or not HOST_RE.fullmatch(host):
            raise ControllerError("host must match [a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
        if not (self.root / ".git").exists() or not (self.root / "flake.nix").is_file() or not (self.root / "flake.lock").is_file():
            raise ControllerError("root must be a Git worktree top-level containing flake.nix and flake.lock")
        proc = subprocess.run(
            ["git", "-C", str(self.root), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, check=True,
        )
        if Path(proc.stdout.strip()).resolve() != self.root:
            raise ControllerError("root is not the Git worktree top-level")
        self.host = host
        self.helper = helper if helper is not None else os.environ.get(
            "NIXOS_MCP_ACTIVATE_HELPER", str(Path(__file__).with_name("activate.py"))
        )
        self.runner = runner or subprocess.run
        self._custom_runner = runner is not None
        self._tmp = tempfile.TemporaryDirectory(prefix="nixos-mcp-")
        os.chmod(self._tmp.name, 0o700)
        self.temp = Path(self._tmp.name)
        self.lock = threading.RLock()
        self.jobs = {}
        self.receipts = {}
        self.active = None
        self.job_count = 0
        self._workers = {}
        self._closed = False

    def close(self):
        """Wait for the active worker before removing private snapshots and logs."""
        with self.lock:
            self._closed = True
            workers = list(self._workers.values())
        for worker in workers:
            worker.join()
        self._tmp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def _ensure_idle(self):
        if self._closed:
            raise ControllerError("controller is closed")
        if self.active is not None:
            raise ControllerError("another mutating job is active")

    @staticmethod
    def _rel(path):
        if not isinstance(path, str) or not path or "\0" in path or os.path.isabs(path):
            raise ControllerError("path must be a nonempty relative path")
        bits = Path(path).parts
        if ".." in bits or path.startswith("/"):
            raise ControllerError("path traversal is not allowed")
        rel = Path(*bits)
        if rel.as_posix() != path or path in (".", ""):
            raise ControllerError("path must be normalized")
        return rel

    def _safe(self, rel, must_exist=True):
        cur = self.root
        for part in rel.parts:
            if part == ".git":
                raise ControllerError(".git is excluded")
            cur = cur / part
            if cur.is_symlink():
                raise ControllerError("symlinks are not allowed")
        if must_exist and not cur.exists():
            raise ControllerError("file does not exist")
        if cur.exists() and not cur.is_file():
            raise ControllerError("regular files only")
        return cur

    def _tracked(self):
        proc = self.runner(
            ["git", "--no-pager", "-c", "core.fsmonitor=false", "-C", str(self.root),
             "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            capture_output=True, check=True,
        )
        names = sorted({item.decode("utf-8", "surrogateescape") for item in proc.stdout.split(b"\0") if item})
        result = []
        for name in names:
            try:
                rel = self._rel(name)
                candidate = self.root / rel
                # Keep symlinks, including dangling ones, so snapshotting rejects them.
                if candidate.is_symlink() or candidate.exists():
                    result.append(name)
            except (ControllerError, OSError):
                continue
        return result

    def _listed(self, rel):
        return rel.as_posix() in set(self._tracked())

    def _read_bytes(self, path):
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise ControllerError(f"cannot stat file: {exc}") from exc
        if size > MAX_FILE:
            raise ControllerError("file exceeds 1 MiB")
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ControllerError("file exceeds 1 MiB")
        return data

    def config_list(self, prefix=""):
        if not isinstance(prefix, str) or "\0" in prefix or os.path.isabs(prefix) or ".." in Path(prefix).parts:
            raise ControllerError("invalid prefix")
        out = []
        for name in self._tracked():
            if name.startswith(prefix):
                try:
                    path = self._safe(self._rel(name))
                    if path.stat().st_size <= MAX_FILE:
                        out.append(name)
                except (ControllerError, OSError):
                    pass
        return {"files": out[:2000], "truncated": len(out) > 2000}

    def config_read(self, path, line_offset=0, limit=200):
        if not isinstance(line_offset, int) or not isinstance(limit, int) or line_offset < 0 or not 0 <= limit <= 2000:
            raise ControllerError("line_offset must be nonnegative and limit must be 0..2000")
        rel = self._rel(path)
        if not self._listed(rel):
            raise ControllerError("file is not indexed or non-ignored untracked")
        data = self._read_bytes(self._safe(rel))
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise ControllerError("file is not UTF-8 text") from exc
        selected = []
        used = 0
        idx = line_offset
        while idx < len(lines) and len(selected) < limit:
            encoded = lines[idx].encode("utf-8")
            if len(encoded) > MAX_READ_TEXT:
                if not selected:
                    raise ControllerError("single line exceeds 64 KiB response limit")
                break
            cost = len(encoded) + (1 if selected else 0)
            if used + cost > MAX_READ_TEXT:
                break
            selected.append(lines[idx])
            used += cost
            idx += 1
        has_more = idx < len(lines)
        return {"path": path, "line_offset": line_offset, "lines": selected,
                "next_offset": idx if has_more else None, "has_more": has_more}

    def config_search(self, query, max_results=100):
        if not isinstance(query, str) or not query:
            raise ControllerError("query must not be empty")
        if not isinstance(max_results, int) or not 1 <= max_results <= 1000:
            raise ControllerError("max_results must be 1..1000")
        hits = []
        for name in self._tracked():
            try:
                data = self._read_bytes(self._safe(self._rel(name)))
                lines = data.decode("utf-8").splitlines()
            except (ControllerError, OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(lines, 1):
                if query in line:
                    hits.append({"path": name, "line": number, "text": line[:2000]})
                    if len(hits) >= max_results:
                        return {"results": hits, "truncated": True}
        return {"results": hits, "truncated": False}

    @staticmethod
    def _mutable(rel):
        name = rel.as_posix()
        return (name in ("flake.nix", "flake.lock") or
                name.startswith(("home/", "hosts/", "modules/", "installer/")))

    def _invalidate(self):
        self.receipts.clear()

    def _write(self, rel, data, create=False):
        if not self._mutable(rel):
            raise ControllerError("path is outside mutation allowlist")
        path = self._safe(rel, must_exist=not create)
        if create and (path.exists() or path.is_symlink()):
            raise ControllerError("file already exists")
        if len(data) > MAX_FILE:
            raise ControllerError("file exceeds 1 MiB")
        parent = path.parent
        if not parent.resolve().is_relative_to(self.root):
            raise ControllerError("unsafe parent directory")
        current = self.root
        for part in rel.parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise ControllerError("symlink parent directories are not allowed")
        parent.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
        fd, temp_name = tempfile.mkstemp(prefix=".nixos-mcp-", dir=parent)
        try:
            os.fchmod(fd, mode)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, path)
        finally:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
        self._invalidate()

    def config_edit(self, path, original, new):
        with self.lock:
            self._ensure_idle()
            rel = self._rel(path)
            target = self._safe(rel)
            if not self._listed(rel):
                raise ControllerError("file is not indexed or non-ignored untracked")
            data = self._read_bytes(target)
            try:
                data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ControllerError("file is not UTF-8 text") from exc
            if not isinstance(original, str) or not isinstance(new, str):
                raise ControllerError("original and new must be strings")
            old = original.encode("utf-8")
            if not old:
                raise ControllerError("original must be nonempty")
            if data.count(old) != 1:
                raise ControllerError("original is stale or ambiguous")
            self._write(rel, data.replace(old, new.encode("utf-8"), 1))
            return {"path": path, "updated": True}

    def config_create(self, path, content):
        with self.lock:
            self._ensure_idle()
            rel = self._rel(path)
            if not isinstance(content, str):
                raise ControllerError("content must be a string")
            if not self._mutable(rel):
                raise ControllerError("path is outside mutation allowlist")
            ignored = self.runner(
                ["git", "--no-pager", "-c", "core.fsmonitor=false", "-C", str(self.root),
                 "check-ignore", "--no-index", "--quiet", "--", rel.as_posix()],
                capture_output=True,
            )
            if ignored.returncode == 0:
                raise ControllerError("cannot create an ignored file")
            if ignored.returncode != 1:
                raise ControllerError("git check-ignore failed")
            self._write(rel, content.encode("utf-8"), create=True)
            return {"path": path, "created": True}

    def config_diff(self):
        proc = self.runner(
            ["git", "--no-pager", "-c", "core.fsmonitor=false", "-C", str(self.root),
             "diff", "--no-ext-diff", "--no-textconv", "HEAD", "--"],
            capture_output=True, check=True, text=True,
        )
        untracked = []
        for name in self._tracked():
            checked = self.runner(
                ["git", "--no-pager", "-c", "core.fsmonitor=false", "-C", str(self.root),
                 "ls-files", "--error-unmatch", "--", name], capture_output=True,
            )
            if checked.returncode:
                untracked.append(name)
        text = proc.stdout[:200000]
        return {"diff": text, "untracked": untracked, "truncated": len(proc.stdout) > 200000}

    @staticmethod
    def _hash_component(hasher, value):
        hasher.update(len(value).to_bytes(8, "big"))
        hasher.update(value)

    def _capture(self, dest=None, expected_total=MAX_SNAPSHOT):
        hasher = hashlib.sha256()
        total = 0
        for name in self._tracked():
            rel = self._rel(name)
            source = self.root
            for component in rel.parts:
                source = source / component
                if source.is_symlink():
                    raise ControllerError(f"symlink in repository snapshot: {name}")
            if not source.exists():
                continue
            info = source.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ControllerError(f"non-regular file in repository snapshot: {name}")
            size = info.st_size
            total += size
            if total > expected_total:
                raise ControllerError("snapshot exceeds 128 MiB")
            with source.open("rb") as stream:
                data = stream.read(size + 1)
            if len(data) != size:
                raise ControllerError(f"source changed while reading snapshot: {name}")
            total += max(0, len(data) - size)
            mode = stat.S_IMODE(info.st_mode)
            encoded_name = name.encode("utf-8", "surrogateescape")
            self._hash_component(hasher, encoded_name)
            self._hash_component(hasher, str(mode).encode("ascii"))
            self._hash_component(hasher, data)
            if dest is not None:
                output = dest / rel
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(data)
                os.chmod(output, mode)
        return hasher.hexdigest()

    def _fingerprint(self):
        return self._capture()

    def _snapshot(self, dest):
        before = self._capture()
        copied = self._capture(dest)
        after = self._capture()
        if before != copied or copied != after:
            raise ControllerError("source changed while snapshot was copied")
        return copied

    def _append_log(self, job, text):
        if not text:
            return
        encoded = text.encode("utf-8", "replace")
        with open(job["log_path"], "ab") as stream:
            stream.write(encoded)
            stream.flush()

    def _start(self, kind, fn):
        with self.lock:
            self._ensure_idle()
            if self.job_count >= MAX_JOBS:
                raise ControllerError("session job limit reached")
            job_id = uuid.uuid4().hex
            log_path = self.temp / (job_id + ".log")
            log_path.touch(mode=0o600)
            job = {"id": job_id, "kind": kind, "status": "running", "result": None,
                   "error": None, "log_path": log_path, "created": time.time()}
            self.jobs[job_id] = job
            self.active = job_id
            self.job_count += 1

            def work():
                result = None
                error = None
                try:
                    result = fn(job)
                except BaseException as exc:
                    error = str(exc)
                    try:
                        self._append_log(job, error + "\n")
                    except OSError as log_exc:
                        error += f"; additionally failed to write job log: {log_exc}"
                finally:
                    with self.lock:
                        job["result"] = result
                        job["error"] = error
                        job["status"] = "failed" if error is not None else "succeeded"
                        if self.active == job_id:
                            self.active = None

            worker = threading.Thread(target=work, name=f"nixos-mcp-{job_id}", daemon=False)
            self._workers[job_id] = worker
            worker.start()
            return {"job_id": job_id, "status": "running"}

    def _runlog(self, job, args, cwd, timeout=7200):
        if self._custom_runner:
            try:
                proc = self.runner(args, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                self._append_log(job, f"command timed out: {args!r}\n")
                raise ControllerError("command timed out") from exc
            self._append_log(job, f"$ {args!r}\n")
            self._append_log(job, proc.stdout or "")
            self._append_log(job, proc.stderr or "")
            if proc.returncode:
                self._append_log(job, f"command failed with exit status {proc.returncode}\n")
                raise ControllerError(f"command failed (exit {proc.returncode})")
            if len((proc.stdout or "").encode("utf-8", "replace")) > MAX_LOG_BYTES:
                raise ControllerError("command stdout exceeds 2 MiB limit")
            return proc.stdout or ""

        self._append_log(job, f"$ {args!r}\n")
        stdout_path = self.temp / (job["id"] + ".stdout")
        try:
            with stdout_path.open("w+b") as stdout_stream, open(job["log_path"], "ab") as stderr_stream:
                proc = self.runner(args, cwd=str(cwd), stdin=subprocess.DEVNULL,
                                   stdout=stdout_stream, stderr=stderr_stream, timeout=timeout)
                stdout_stream.flush()
                stdout_size = stdout_stream.tell()
                stdout_stream.seek(0)
                output = stdout_stream.read(MAX_LOG_BYTES + 1)
            decoded_output = output[:MAX_LOG_BYTES].decode("utf-8", "replace")
            self._append_log(job, decoded_output)
            if stdout_size > MAX_LOG_BYTES:
                raise ControllerError("command stdout exceeds 2 MiB limit")
            if proc.returncode:
                self._append_log(job, f"command failed with exit status {proc.returncode}\n")
                raise ControllerError(f"command failed (exit {proc.returncode})")
            return decoded_output
        except subprocess.TimeoutExpired as exc:
            try:
                with stdout_path.open("rb") as timed_stdout:
                    timed_output = timed_stdout.read(MAX_LOG_BYTES)
                self._append_log(job, timed_output.decode("utf-8", "replace"))
            except OSError as log_exc:
                self._append_log(job, f"unable to preserve timed-out stdout: {log_exc}\n")
            self._append_log(job, f"command timed out: {args!r}\n")
            raise ControllerError("command timed out") from exc
        finally:
            try:
                stdout_path.unlink()
            except FileNotFoundError:
                pass

    def config_validate(self):
        with self.lock:
            self._ensure_idle()
            self._invalidate()

            def task(job):
                snapshot = self.temp / (job["id"] + "-snapshot")
                snapshot.mkdir(mode=0o700)
                source_digest = self._snapshot(snapshot)
                self._runlog(job, ["nix", "flake", "check", "--no-update-lock-file",
                                   "--no-write-lock-file", f"path:{snapshot}"], self.root)
                out_link = self.temp / job["id"] / "system"
                out_link.parent.mkdir(mode=0o700)
                output = self._runlog(
                    job, ["nix", "build", "--no-update-lock-file", "--no-write-lock-file",
                          "--json", "--out-link", str(out_link),
                          f"path:{snapshot}#nixosConfigurations.{self.host}.config.system.build.toplevel"],
                    self.root,
                )
                try:
                    results = json.loads(output)
                except (TypeError, json.JSONDecodeError) as exc:
                    raise ControllerError("invalid nix build JSON") from exc
                if (not isinstance(results, list) or len(results) != 1 or
                        not isinstance(results[0], dict) or
                        not isinstance(results[0].get("outputs"), dict) or
                        not isinstance(results[0]["outputs"].get("out"), str)):
                    raise ControllerError("expected exactly one build result with outputs.out")
                store = results[0]["outputs"]["out"]
                if (not STORE_RE.fullmatch(store) or os.path.realpath(store) != store or
                        not os.path.isdir(store) or
                        not os.access(store + "/bin/switch-to-configuration", os.X_OK)):
                    raise ControllerError("invalid NixOS system output")
                with self.lock:
                    if source_digest != self._fingerprint():
                        raise ControllerError("source changed during validation")
                    validation_id = uuid.uuid4().hex
                    receipt = {"validation_id": validation_id, "host": self.host,
                               "source_digest": source_digest, "system": store,
                               "out_link": str(out_link)}
                    self.receipts[validation_id] = receipt
                    return dict(receipt)

            return self._start("validate", task)

    def config_update(self, inputs: list[str]):
        with self.lock:
            self._ensure_idle()
            if not isinstance(inputs, list) or not inputs:
                raise ControllerError("inputs must be a nonempty list")
            for name in inputs:
                if not isinstance(name, str) or not INPUT_RE.fullmatch(name):
                    raise ControllerError("input names must match [A-Za-z0-9][A-Za-z0-9_-]*")
            lock_path = self._safe(self._rel("flake.lock"))
            lock_data = json.loads(self._read_bytes(lock_path).decode("utf-8"))
            root_key = lock_data.get("root", "root")
            allowed = lock_data.get("nodes", {}).get(root_key, {}).get("inputs", {})
            if not isinstance(allowed, dict):
                raise ControllerError("flake.lock root inputs must be an object")
            if any(name not in allowed for name in inputs):
                raise ControllerError("input names must exist in the root flake.lock node.inputs")
            unique_inputs = list(dict.fromkeys(inputs))
            self._invalidate()

            def task(job):
                output = self._runlog(job, ["nix", "flake", "update", "--flake",
                                             str(self.root), *unique_inputs], self.root)
                return {"updated": unique_inputs, "output": output}

            return self._start("update", task)

    def job_status(self, job_id, offset=0, limit=MAX_STATUS_BYTES):
        if not isinstance(offset, int) or not isinstance(limit, int) or offset < 0 or not 0 <= limit <= MAX_STATUS_BYTES:
            raise ControllerError("offset must be nonnegative and limit must be 0..16000")
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                raise ControllerError("unknown job id")
            status = job["status"]
            result = job["result"]
            error = job["error"]
            log_path = job["log_path"]
        try:
            with log_path.open("rb") as stream:
                stream.seek(offset)
                raw = stream.read(limit)
        except OSError as exc:
            raise ControllerError(f"cannot read job log: {exc}") from exc
        end = offset + len(raw)
        has_more = log_path.stat().st_size > end
        return {"job_id": job_id, "kind": job["kind"], "status": status,
                "log": raw.decode("utf-8", "replace"), "next_offset": end,
                "has_more": has_more, "result": result, "error": error}

    def config_switch(self, validation_id):
        with self.lock:
            self._ensure_idle()
            if not isinstance(validation_id, str) or not validation_id:
                raise ControllerError("validation_id must be a nonempty string")
            receipt = self.receipts.get(validation_id)
            if receipt is None:
                raise ControllerError("unknown or invalidated validation receipt")
            if receipt["host"] != self.host or receipt["source_digest"] != self._fingerprint():
                raise ControllerError("validated source or host no longer matches")
            helper = Path(self.helper)
            if not helper.is_absolute() or not str(helper).startswith("/nix/store/"):
                raise ControllerError("activation helper must be an absolute /nix/store path")
            helper_real = helper.resolve(strict=True)
            if not str(helper_real).startswith("/nix/store/") or not helper_real.is_file() or not os.access(helper_real, os.X_OK):
                raise ControllerError("activation helper must resolve to an executable /nix/store file")
            pkexec = "/run/wrappers/bin/pkexec"
            if not os.path.isabs(pkexec) or not os.path.isfile(pkexec) or not os.access(pkexec, os.X_OK):
                raise ControllerError("NixOS pkexec wrapper is unavailable")
            self._invalidate()

            def task(job):
                self._runlog(job, [pkexec, str(helper_real), receipt["system"]], self.root, timeout=None)
                return {"host": self.host, "system": receipt["system"]}

            return self._start("switch", task)
