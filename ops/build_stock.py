"""用原版 Dockerfile 构建 Core v5.2.1，不启动服务。需 Python 3.11+ 和 Docker BuildKit。"""

import hashlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".runtime" / "upstream"
IMAGE = "sh-lab521-core-stock:local"
VERSION = "v5.2.1"
CORE = "b68e5c3c48de3296a666f56d73cd9f4dcc44b7a6"
PAM = "64cd2816569916df50330e0deb60bcb53a63e9ba"
CORE_SHA256 = "9694322ef7b55d05992d44a56b9fb218edbffa3be97c17a88dd6fdad0c27bfa4"
PAM_SHA256 = "1a31024a835605ed1c8c23007d8054365b857d4dd7563de66e602c30e53c6f66"


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(repo, ref, expected):
    target = CACHE / f"{repo}-{ref.split('/')[-1]}.tar.gz"
    if target.is_file() and checksum(target) == expected:
        return target
    url = f"https://codeload.github.com/jumpserver/{repo}/tar.gz/{ref}"
    print(f"下载 {repo} {ref}", flush=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as temp:
        source = Path(temp) / target.name
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=120) as response, source.open("wb") as output:
                    shutil.copyfileobj(response, output)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
        if checksum(source) != expected:
            raise RuntimeError(f"{target.name} 的 SHA-256 与固定版本不符，终止构建")
        source.replace(target)
    return target


def add_archive(context, archive, commit, prefix=""):
    # 直接转存归档，保留上游文件的 Unix 执行权限，不解包到宿主机目录。
    with tarfile.open(archive, "r:gz") as source:
        if source.pax_headers.get("comment") != commit:
            raise RuntimeError(f"{archive.name} 的提交号与预期不符")
        for member in source:
            name = member.name.partition("/")[2]
            if not name:
                continue
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError(member.name)
            member.name = prefix + name
            member.pax_headers.pop("path", None)
            if member.islnk():
                member.linkname = prefix + member.linkname.split("/", 1)[1]
                member.pax_headers.pop("linkpath", None)
            if member.isfile():
                with source.extractfile(member) as stream:
                    context.addfile(member, stream)
            else:
                context.addfile(member)


def redact(line):
    return re.sub(r"(?i)\b(SECRET_KEY|BOOTSTRAP_TOKEN|DB_PASSWORD|REDIS_PASSWORD)=\S+", r"\1=[已隐藏]", line)


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    core = download("jumpserver", f"refs/tags/{VERSION}", CORE_SHA256)
    pam = download("pam-clients", PAM, PAM_SHA256)
    cmd = [
        "docker", "build", "--progress=plain",
        "--build-arg", f"VERSION={VERSION}",
        "--build-arg", "APT_MIRROR=https://deb.debian.org",
        "-t", IMAGE, "-",
    ]
    logfile = CACHE / "stock-build.log"
    print(f"开始构建 {IMAGE}，进度写入 {logfile}", flush=True)
    with tempfile.TemporaryFile(dir=CACHE) as context, logfile.open("w", encoding="utf-8") as log:
        with tarfile.open(fileobj=context, mode="w:gz", compresslevel=1) as archive:
            add_archive(archive, core, CORE)
            add_archive(archive, pam, PAM, "apps/accounts/clients/")
        context.seek(0)
        print(core.name, CORE, CORE_SHA256, file=log)
        print(pam.name, PAM, PAM_SHA256, file=log)
        print(" ".join(cmd), file=log, flush=True)
        with subprocess.Popen(cmd, stdin=context, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            for raw in proc.stdout:
                log.write(redact(raw.decode("utf-8", "replace")))
                log.flush()
            code = proc.wait()
        print("Build exit code", code, file=log)
    if code:
        raise SystemExit(f"Core 镜像构建失败，详见 {logfile}")
    print(f"已构建 {IMAGE}")


if __name__ == "__main__":
    main()
