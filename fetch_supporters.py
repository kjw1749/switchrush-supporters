#!/usr/bin/env python3
"""
Switch Rush 후원자 목록 만들기 (2026-11-30 · AutoChats AI/WeaponMotion/228 §12).

디스코드 서버의 후원 역할 (패트리온 연동이 자동으로 주는 등급 역할 · 손으로 준 역할) 을 가진 사람을 모아
월드가 받아 읽는 글 파일 (supporters.txt) 로 쓴다.

  이름 = 그 사람의 서버 별명 (없으면 디스코드 표시 이름) — 후원자에게 '서버 별명 = VRChat 이름' 으로 해 달라고 안내한다.
  한 사람이 등급 역할을 여럿 가지면 config.json 의 tiers 에서 먼저 나오는 (높은) 등급 하나에만 적는다.

쓰는 법 (GitHub Actions 가 부른다):
  DISCORD_BOT_TOKEN=... DISCORD_GUILD_ID=... python3 fetch_supporters.py --config config.json --out site/supporters.txt
시험 (디스코드 없이):
  python3 fetch_supporters.py --config config.json --out out.txt --mock members.json

표준 라이브러리만 쓴다 (설치할 것 없음).
"""
import argparse
import json
import os
import sys
import time
import unicodedata
import urllib.error
import urllib.request

API = "https://discord.com/api/v10"


def api_get(path, token):
    req = urllib.request.Request(API + path, headers={
        "Authorization": "Bot " + token,
        "User-Agent": "DiscordBot (https://github.com, 1.0)",
    })
    for _ in range(6):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 429:   # 너무 자주 — 디스코드가 알려 준 시간만큼 쉬고 다시
                try:
                    wait = float(json.loads(body).get("retry_after", 2))
                except ValueError:
                    wait = 2.0
                time.sleep(wait + 0.5)
                continue
            hint = ""
            if e.code == 401:
                hint = " (봇 토큰이 틀림 — 저장소 비밀 값 DISCORD_BOT_TOKEN)"
            elif e.code == 403:
                hint = " (봇이 서버에 없거나 'Server Members Intent' 가 꺼짐)"
            elif e.code == 404:
                hint = " (서버 ID 가 틀림 — 저장소 비밀 값 DISCORD_GUILD_ID)"
            sys.exit("Discord API %d on %s%s: %s" % (e.code, path, hint, body[:300]))
    sys.exit("Discord API: rate limited too long")


def fetch_members(guild_id, token):
    out, after = [], "0"
    while True:
        page = api_get("/guilds/%s/members?limit=1000&after=%s" % (guild_id, after), token)
        out.extend(page)
        if len(page) < 1000:
            return out
        after = page[-1]["user"]["id"]


def resolve_guild(token):
    """서버 ID: 비밀 값 DISCORD_GUILD_ID 가 있으면 그것 · 없으면 봇이 들어간 서버가 하나일 때 그 서버."""
    gid = os.environ.get("DISCORD_GUILD_ID", "").strip()
    if gid:
        return gid
    guilds = api_get("/users/@me/guilds", token)
    if len(guilds) == 1:
        return guilds[0]["id"]
    if not guilds:
        sys.exit("봇이 아무 서버에도 없다 — 봇 초대 주소로 서버에 초대한다")
    sys.exit("봇이 서버 여럿에 있다 — 비밀 값 DISCORD_GUILD_ID 에 쓸 서버 ID 를 넣는다: "
             + ", ".join("%s (%s)" % (g.get("name"), g.get("id")) for g in guilds))


def resolve_roles(tiers, roles):
    """등급마다 역할 ID: role_id (숫자) 가 있으면 그것 · 없으면 role (역할 이름) 으로 서버 역할에서 찾는다."""
    by_name = {}
    for r in roles:
        by_name.setdefault(r.get("name", ""), r.get("id"))
        by_name.setdefault(r.get("name", "").casefold(), r.get("id"))
    for tier in tiers:
        rid = str(tier.get("role_id", "")).strip()
        if rid and rid.strip("0"):
            tier["_rid"] = rid
            continue
        name = tier.get("role", "")
        rid = by_name.get(name) or by_name.get(name.casefold())
        if not rid:
            sys.exit("서버에 '%s' 역할이 없다 — 있는 역할: %s" % (name, ", ".join(r.get("name", "") for r in roles)))
        tier["_rid"] = str(rid)


def clean_name(name, max_len):
    name = "".join(ch for ch in (name or "") if not unicodedata.category(ch).startswith("C"))   # 줄바꿈 · 제어 글자 뺌
    name = " ".join(name.split())
    return name[:max_len]


def build_text(members, cfg):
    tiers = cfg.get("tiers") or []
    max_len = int(cfg.get("max_name_length", 32))
    groups = [[] for _ in tiers]
    seen = set()
    for m in members:
        user = m.get("user") or {}
        if user.get("bot"):
            continue
        roles = set(str(r) for r in (m.get("roles") or []))
        for i, tier in enumerate(tiers):
            if str(tier.get("_rid", tier.get("role_id", ""))) not in roles:
                continue
            uid = user.get("id")
            if uid in seen:
                break
            name = clean_name(m.get("nick") or user.get("global_name") or user.get("username"), max_len)
            if name:
                groups[i].append(name)
                seen.add(uid)
            break
    # 손으로 더하는 이름 (디스코드 밖 후원 — config.json 의 manual: { 등급 이름: [이름, …] })
    manual = cfg.get("manual") or {}
    for i, tier in enumerate(tiers):
        for name in manual.get(tier.get("label", ""), []):
            name = clean_name(name, max_len)
            if name and name not in groups[i]:
                groups[i].append(name)

    title = cfg.get("tier_title", "[{label}]")
    lines = []
    for tier, names in zip(tiers, groups):
        if not names:
            continue
        names.sort(key=str.casefold)
        if title:
            lines.append(title.format(label=tier.get("label", "")))
        lines.extend(names)
        lines.append("")
    return "\n".join(lines).rstrip("\n") + ("\n" if lines else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--out", default="site/supporters.txt")
    ap.add_argument("--mock", help="디스코드 대신 이 JSON 파일 (멤버 목록) 을 읽는다 — 시험용")
    a = ap.parse_args()

    with open(a.config, encoding="utf-8") as f:
        cfg = json.load(f)
    if not cfg.get("tiers"):
        sys.exit("config.json: tiers 가 비었다 (등급 이름 · 디스코드 역할 이름 또는 ID)")

    if a.mock:
        with open(a.mock, encoding="utf-8") as f:
            data = json.load(f)
        members = data.get("members", []) if isinstance(data, dict) else data
        roles = data.get("roles", []) if isinstance(data, dict) else []
    else:
        token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
        if not token:
            # 비밀 값을 넣기 전 (처음 설치) = 실패 메일이 매시 가지 않게 경고만 남기고 지금 목록을 그대로 둔다
            print("::warning::DISCORD_BOT_TOKEN not set (Settings -> Secrets and variables -> Actions) - list unchanged")
            if not os.path.exists(a.out):
                os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
                open(a.out, "w", encoding="utf-8").close()
            return
        guild = resolve_guild(token)
        roles = api_get("/guilds/%s/roles" % guild, token)
        members = fetch_members(guild, token)
    resolve_roles(cfg["tiers"], roles)

    text = build_text(members, cfg)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    count = sum(1 for ln in text.splitlines() if ln and not (cfg.get("tier_title", "[{label}]") and ln.startswith("[") and ln.endswith("]")))
    print("members %d -> supporters %d -> %s" % (len(members), count, a.out))


if __name__ == "__main__":
    main()
