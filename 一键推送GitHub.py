#!/usr/bin/env python3
"""Operit 终端一键推送到 GitHub。

在 Operit 的 Linux(proot) 终端里执行：
    python3 一键推送GitHub.py
    python3 一键推送GitHub.py -m "提交说明"
    python3 一键推送GitHub.py --dry-run
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

# /virtual 挂载不支持 rename 覆盖，git 写 index/refs 会报 Errno 95；
# 同一仓库在 /storage/emulated/0 下完全正常，所以优先用后者。
REPO_HINT = Path('/storage/emulated/0/互动对话项目/Gemini网页版')


def env():
    e = dict(os.environ)
    e['GIT_PAGER'] = 'cat'
    e['PAGER'] = 'cat'
    e['GIT_TERMINAL_PROMPT'] = '0'
    return e


def git(repo, *args, check=True):
    r = subprocess.run(['git', *args], cwd=repo, env=env(), text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and r.returncode:
        print(r.stdout.strip())
        sys.exit(r.returncode)
    return r.stdout.strip()


def find_repo(cli):
    if cli:
        return Path(cli).expanduser().resolve()
    if (REPO_HINT / '.git').is_dir():
        return REPO_HINT
    return Path(__file__).resolve().parent


def read_token(repo):
    f = repo / '.github_sync_token'
    if f.is_file():
        return f.read_text(encoding='utf-8').strip()
    return os.environ.get('GITHUB_TOKEN', '').strip()


def https_url(repo, token):
    url = git(repo, 'remote', 'get-url', 'origin')
    if url.startswith('git@github.com:'):
        url = 'https://github.com/' + url[len('git@github.com:'):]
    elif url.startswith('ssh://git@github.com/'):
        url = 'https://github.com/' + url[len('ssh://git@github.com/'):]
    if token and url.startswith('https://github.com/'):
        url = 'https://x-access-token:' + token + '@github.com/' + url[len('https://github.com/'):]
    return url


def ensure_safe_directory(repo):
    cur = subprocess.run(['git', 'config', '--global', '--get-all', 'safe.directory'],
                         capture_output=True, text=True).stdout.split()
    if '*' not in cur and str(repo) not in cur:
        subprocess.run(['git', 'config', '--global', '--add', 'safe.directory', str(repo)],
                       capture_output=True)


def main():
    ap = argparse.ArgumentParser(description='一键推送当前仓库到 GitHub')
    ap.add_argument('-m', '--message', default='', help='带上它就先提交全部改动再推送')
    ap.add_argument('--dry-run', action='store_true', help='只测连通性，不改远端')
    ap.add_argument('--repo', default='')
    args = ap.parse_args()

    repo = find_repo(args.repo)
    if not (repo / '.git').is_dir():
        sys.exit('不是 git 仓库: ' + str(repo))
    if str(repo).startswith('/virtual/'):
        print('警告: /virtual 挂载不支持 rename 覆盖，git 会写失败；请用 /storage/emulated/0/... 路径')
    print('仓库:', repo)

    ensure_safe_directory(repo)

    dirty = git(repo, 'status', '--short')
    if args.message:
        if dirty:
            git(repo, 'add', '-A')
            git(repo, 'commit', '-m', args.message)
            print('已提交:', git(repo, 'log', '-1', '--oneline'))
        else:
            print('没有改动需要提交')
    elif dirty:
        print('未提交改动（本次不推）:\n' + dirty)

    branch = git(repo, 'rev-parse', '--abbrev-ref', 'HEAD')
    token = read_token(repo)
    if not token:
        print('提示: 没找到 .github_sync_token，沿用原远端地址')
    url = https_url(repo, token)

    argv = ['git', 'push'] + (['--dry-run'] if args.dry_run else []) + [url, 'HEAD:' + branch]
    r = subprocess.run(argv, cwd=repo, env=env(), text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.strip()
    if token:
        out = out.replace(token, '***')
    print(out)
    sys.exit(r.returncode)


if __name__ == '__main__':
    main()
