"""Resolve a suggested GitHub login, never the repository owner or Git display name."""
import os
import re
import subprocess
import shutil

def query(home,*args):
    executable=shutil.which(args[0])
    if not executable:return ''
    try:
        result=subprocess.run([executable,*args[1:]],cwd=home,
            env=dict(os.environ,GH_PROMPT_DISABLED='1',GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='never'),
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            encoding='utf-8',errors='replace',timeout=4,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return result.stdout.strip() if result.returncode==0 else ''
    except (OSError,subprocess.TimeoutExpired):
        return ''

def login(value):
    return value if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,38}',value) else ''

def detect(home):
    active=login(query(home,'gh','api','--hostname','github.com','user','--jq','.login'))
    if active:return active
    for field in ('credential.https://github.com.username','github.user'):
        configured=login(query(home,'git','config','--get',field))
        if configured:return configured
    accounts=query(home,'git','credential-manager','github','list').splitlines()
    names={v.lower():v for v in map(str.strip,accounts) if login(v)}
    if len(names)==1:return next(iter(names.values()))
    email=query(home,'git','config','--get','user.email')
    m=re.fullmatch(r'(?:\d+\+)?([^@]+)@users\.noreply\.github\.com',email,re.I)
    hint=login(m[1]) if m else ''
    if names:return names.get(hint.lower(),'')
    return hint
