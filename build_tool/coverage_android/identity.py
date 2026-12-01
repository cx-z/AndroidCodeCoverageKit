"""Freeze exact Git trees without staging, committing, or changing checkout state."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import shutil


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def file_digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while True:
            raw = stream.read(1024*1024)
            if not raw:
                break
            value.update(raw)
    return value.hexdigest()


def durable_copy(source,destination):
    """Publish exact bytes exclusively; an interrupted identical attempt is recoverable."""
    source,destination = Path(source),Path(destination)
    expected = file_digest(source)
    descriptor,temporary = tempfile.mkstemp(prefix='.artifact-',dir=destination.parent)
    try:
        with os.fdopen(descriptor,'wb') as output,source.open('rb') as stream:
            shutil.copyfileobj(stream,output)
            output.flush()
            os.fsync(output.fileno())
        if file_digest(temporary) != expected:
            raise ValueError('artifact copy changed')
        try:
            os.link(temporary,destination)
        except FileExistsError:
            if destination.is_symlink() or file_digest(destination) != expected:
                raise ValueError('immutable artifact publication conflicts')
            with destination.open('rb') as stream:
                os.fsync(stream.fileno())
        directory = os.open(destination.parent,os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        os.unlink(temporary)


def git(root, *args):
    """Use literal paths and bounded argv-only Git reads; never reflect stderr."""
    result = subprocess.run(["git", "--literal-pathspecs", "-C", str(root), *args],
                            capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError("required Git identity is unavailable")
    return result.stdout


def freeze_repository(root):
    """Include tracked blobs and all initialized gitlink children, also detached ones."""
    root = Path(root).resolve()
    if Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root:
        raise ValueError("repository must be its Git root")
    # Never hide modifications behind assume-unchanged/skip-worktree flags: blob
    # comparison below is required even when porcelain reports a clean checkout.
    if git(root, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("coverage requires a clean source checkout")
    commit = git(root, "rev-parse", "HEAD").decode().strip()
    files, children = {}, {}
    for record in git(root, "ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not record:
            continue
        header, raw_path = record.split(b"\t", 1)
        mode, kind, oid = header.decode().split()
        relative = raw_path.decode("utf-8")
        path = root / relative
        if mode == "160000":
            child = freeze_repository(path)
            if child["commit"] != oid:
                raise ValueError("embedded Git HEAD differs from fixed parent gitlink")
            children[relative] = child
        elif mode in ("100644", "100755"):
            if path.is_symlink() or not path.is_file():
                raise ValueError("fixed Git file is not a regular checkout file")
            raw = path.read_bytes()
            hasher = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
            if hasher(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != oid:
                raise ValueError("checkout bytes differ from fixed Git blob")
            files[relative] = digest(raw)
        elif mode == "120000":
            if not path.is_symlink():
                raise ValueError("fixed symlink changed type")
            raw = os.fsencode(os.readlink(path))
            hasher = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
            if hasher(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != oid:
                raise ValueError("fixed symlink changed target")
            files[relative] = "symlink:" + digest(raw)
        else:
            raise ValueError("unsupported Git entry in coverage checkout")
    return dict(root=str(root), commit=commit, files=files, children=children)


def verify_repository(snapshot):
    """Recheck frozen trees and actual bytes immediately before publication."""
    if freeze_repository(snapshot["root"]) != snapshot:
        raise ValueError("source identity changed after prepare")


def durable_json(path, value):
    """Publish owner-only JSON on the same filesystem and persist its directory."""
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=".coverage-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
