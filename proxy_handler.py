#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
proxy_handler.py -- Parse PROXY_URL and generate sing-box config.json

Supported protocols:
  socks5://[user:pass@]host:port
  http://[user:pass@]host:port
  https://[user:pass@]host:port
  vless://uuid@host:port?security=tls&type=ws&...#name
  vmess://base64EncodedJSON
  hy2://password@host:port?sni=xxx&insecure=1
  hysteria2://password@host:port?sni=xxx
  anytls://password@host:port?sni=xxx&fp=chrome
  tuic://uuid:password@host:port?sni=xxx&alpn=h3&congestion_control=bbr

Output: config.json with HTTP inbound on 127.0.0.1:8080
"""

import os
import re
import sys
import json
import base64
from urllib.parse import urlparse, parse_qs, unquote

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8080


# ============================================================
# Protocol Parsers
# ============================================================

def parse_socks5(parsed):
    outbound = {
        "type": "socks",
        "tag": "proxy",
        "server": parsed.hostname,
        "server_port": parsed.port or 1080,
        "version": "5",
    }
    if parsed.username:
        outbound["username"] = unquote(parsed.username)
    if parsed.password:
        outbound["password"] = unquote(parsed.password)
    return outbound


def parse_http(parsed):
    outbound = {
        "type": "http",
        "tag": "proxy",
        "server": parsed.hostname,
        "server_port": parsed.port or 8080,
    }
    if parsed.username:
        outbound["username"] = unquote(parsed.username)
    if parsed.password:
        outbound["password"] = unquote(parsed.password)
    if parsed.scheme == "https":
        outbound["tls"] = {"enabled": True}
    return outbound


def parse_vless(parsed, params):
    outbound = {
        "type": "vless",
        "tag": "proxy",
        "server": parsed.hostname,
        "server_port": parsed.port or 443,
        "uuid": parsed.username,
    }

    # Flow (e.g. xtls-rprx-vision)
    flow = params.get("flow", [""])[0]
    if flow:
        outbound["flow"] = flow

    # TLS / REALITY
    security = params.get("security", [""])[0]
    if security in ("tls", "reality"):
        tls = {"enabled": True}

        sni = params.get("sni", [""])[0]
        if sni:
            tls["server_name"] = sni

        fp = params.get("fp", [""])[0]
        if fp:
            tls["utls"] = {"enabled": True, "fingerprint": fp}

        alpn = params.get("alpn", [""])[0]
        if alpn:
            tls["alpn"] = alpn.split(",")

        insecure = params.get("insecure", params.get("allowInsecure", ["0"]))[0]
        if insecure == "1":
            tls["insecure"] = True

        if security == "reality":
            reality = {"enabled": True}
            pbk = params.get("pbk", [""])[0]
            if pbk:
                reality["public_key"] = pbk
            sid = params.get("sid", [""])[0]
            if sid:
                reality["short_id"] = sid
            tls["reality"] = reality

        outbound["tls"] = tls

    # Transport
    net_type = params.get("type", [""])[0]
    if net_type == "ws":
        transport = {"type": "ws"}
        path = params.get("path", [""])[0]
        if path:
            transport["path"] = unquote(path)
        host = params.get("host", [""])[0]
        if host:
            transport["headers"] = {"Host": host}
        outbound["transport"] = transport
    elif net_type == "grpc":
        transport = {"type": "grpc"}
        sn = params.get("serviceName", [""])[0]
        if sn:
            transport["service_name"] = sn
        outbound["transport"] = transport
    elif net_type in ("http", "h2"):
        transport = {"type": "http"}
        path = params.get("path", [""])[0]
        if path:
            transport["path"] = unquote(path)
        host = params.get("host", [""])[0]
        if host:
            transport["host"] = [host]
        outbound["transport"] = transport

    return outbound


def parse_vmess(url_str):
    encoded = url_str[len("vmess://"):]
    # Fix base64 padding
    pad = 4 - len(encoded) % 4
    if pad != 4:
        encoded += "=" * pad
    decoded = base64.b64decode(encoded).decode("utf-8")
    cfg = json.loads(decoded)

    outbound = {
        "type": "vmess",
        "tag": "proxy",
        "server": cfg.get("add", ""),
        "server_port": int(cfg.get("port", 443)),
        "uuid": cfg.get("id", ""),
        "security": cfg.get("scy", "auto"),
        "alter_id": int(cfg.get("aid", 0)),
    }

    # TLS
    if cfg.get("tls") == "tls":
        tls = {"enabled": True}
        sni = cfg.get("sni", "")
        if sni:
            tls["server_name"] = sni
        elif cfg.get("host"):
            tls["server_name"] = cfg["host"]
        alpn = cfg.get("alpn", "")
        if alpn:
            tls["alpn"] = alpn.split(",")
        outbound["tls"] = tls

    # Transport
    net = cfg.get("net", "tcp")
    if net == "ws":
        transport = {"type": "ws"}
        if cfg.get("path"):
            transport["path"] = cfg["path"]
        if cfg.get("host"):
            transport["headers"] = {"Host": cfg["host"]}
        outbound["transport"] = transport
    elif net == "grpc":
        transport = {"type": "grpc"}
        if cfg.get("path"):
            transport["service_name"] = cfg["path"]
        outbound["transport"] = transport
    elif net in ("h2", "http"):
        transport = {"type": "http"}
        if cfg.get("path"):
            transport["path"] = cfg["path"]
        if cfg.get("host"):
            transport["host"] = [cfg["host"]]
        outbound["transport"] = transport

    return outbound


def parse_hysteria2(parsed, params):
    outbound = {
        "type": "hysteria2",
        "tag": "proxy",
        "server": parsed.hostname,
        "server_port": parsed.port or 443,
        "password": unquote(parsed.username or ""),
    }

    tls = {"enabled": True}
    sni = params.get("sni", [""])[0]
    if sni:
        tls["server_name"] = sni
    insecure = params.get("insecure", params.get("allowInsecure", ["0"]))[0]
    if insecure == "1":
        tls["insecure"] = True
    alpn = params.get("alpn", [""])[0]
    if alpn:
        tls["alpn"] = alpn.split(",")
    outbound["tls"] = tls

    # Obfuscation (optional)
    obfs = params.get("obfs", [""])[0]
    if obfs:
        obfs_pwd = params.get("obfs-password", [""])[0]
        outbound["obfs"] = {"type": obfs, "password": obfs_pwd}

    return outbound


def parse_anytls(parsed, params):
    """Translate anytls:// URI to a sing-box anytls outbound."""
    outbound = {
        "type": "anytls",
        "tag": "proxy",
        "server": parsed.hostname,
        "server_port": parsed.port or 443,
        "password": unquote(parsed.username or ""),
    }
    tls = {"enabled": True}
    sni = params.get("sni", [""])[0]
    if sni:
        tls["server_name"] = sni
    fp = params.get("fp", params.get("client-fingerprint", [""]))[0]
    if fp:
        tls["utls"] = {"enabled": True, "fingerprint": fp}
    insecure = params.get("insecure", params.get("allowInsecure", ["0"]))[0]
    if insecure == "1":
        tls["insecure"] = True
    outbound["tls"] = tls
    return outbound


def parse_trojan(parsed, params):
    """Translate trojan:// URI to a sing-box trojan outbound."""
    outbound = {
        "type": "trojan",
        "tag": "proxy",
        "server": parsed.hostname,
        "server_port": parsed.port or 443,
        "password": unquote(parsed.username or ""),
    }
    tls = {"enabled": True}
    sni = params.get("sni", [""])[0]
    if sni:
        tls["server_name"] = sni
    insecure = params.get("insecure", params.get("allowInsecure", ["0"]))[0]
    if insecure == "1":
        tls["insecure"] = True
    alpn = params.get("alpn", [""])[0]
    if alpn:
        tls["alpn"] = alpn.split(",")
    outbound["tls"] = tls
    transport = params.get("type", [""])[0]
    if transport == "ws":
        ws = {"type": "ws"}
        path = params.get("path", [""])[0]
        if path:
            ws["path"] = unquote(path)
        host = params.get("host", [""])[0]
        if host:
            ws["headers"] = {"Host": host}
        outbound["transport"] = ws
    return outbound


def parse_tuic(parsed, params):
    outbound = {
        "type": "tuic",
        "tag": "proxy",
        "server": parsed.hostname,
        "server_port": parsed.port or 443,
        "uuid": "",
        "password": "",
        "congestion_control": params.get("congestion_control", ["bbr"])[0],
    }

    user_part = unquote(parsed.username or "")
    pass_part = unquote(parsed.password or "")

    if ":" in user_part and not pass_part:
        outbound["uuid"], outbound["password"] = user_part.split(":", 1)
    else:
        outbound["uuid"] = user_part
        outbound["password"] = pass_part

    tls = {"enabled": True}
    sni = params.get("sni", [""])[0]
    if sni:
        tls["server_name"] = sni
    insecure = params.get("insecure", params.get("allowInsecure", ["0"]))[0]
    if insecure == "1":
        tls["insecure"] = True
    alpn = params.get("alpn", [""])[0]
    if alpn:
        tls["alpn"] = alpn.split(",")
    outbound["tls"] = tls

    return outbound


# ============================================================
# Main
# ============================================================

def _load_pool():
    """Read pool.json (node topology, no passwords) if present."""
    pool_file = os.environ.get("POOL_FILE", "pool.json")
    if not os.path.exists(pool_file):
        return []
    with open(pool_file) as f:
        data = json.load(f)
    return [n for n in data if n.get("server") and n.get("port")]


def _build_pool_outbounds(base_out, pool_nodes):
    """Expand an anytls base outbound into one outbound per pool node.

    All pool nodes share the same server domain + password; only port/SNI
    differ. Password/fingerprint comes from the PROXY_URL credentials.
    """
    outbounds = []
    for i, node in enumerate(pool_nodes, 1):
        ob = json.loads(json.dumps(base_out))  # deep copy
        ob["tag"] = f"node-{i}"
        ob["server_port"] = int(node["port"])
        if node.get("sni"):
            ob.setdefault("tls", {}).setdefault("enabled", True)
            ob["tls"]["server_name"] = node["sni"]
        outbounds.append(ob)

    outbounds.append(
        {
            "type": "urltest",
            "tag": "proxy",
            "outbounds": [f"node-{i}" for i in range(1, len(pool_nodes) + 1)],
            "url": "https://www.gstatic.com/generate_204",
            "interval": "30s",
        }
    )
    outbounds.append({"type": "direct", "tag": "direct"})
    return outbounds


def _split_proxy_urls(raw):
    """支持在 PROXY_URL 里配置多个节点：换行 / 逗号 / 分号分隔。"""
    return [
        u.strip()
        for u in re.split(r"[\s,;]+", raw.strip())
        if u.strip() and "://" in u
    ]


def _parse_proxy_uri(uri):
    """解析单个代理分享链接，返回 (scheme, outbound)。"""
    scheme = uri.split("://")[0].lower()
    if scheme == "vmess":
        return scheme, parse_vmess(uri)
    parsed = urlparse(uri)
    params = parse_qs(parsed.query)
    if scheme == "socks5":
        return scheme, parse_socks5(parsed)
    if scheme in ("http", "https"):
        return scheme, parse_http(parsed)
    if scheme == "vless":
        return scheme, parse_vless(parsed, params)
    if scheme in ("hy2", "hysteria2"):
        return scheme, parse_hysteria2(parsed, params)
    if scheme == "trojan":
        return scheme, parse_trojan(parsed, params)
    if scheme == "anytls":
        return scheme, parse_anytls(parsed, params)
    if scheme == "tuic":
        return scheme, parse_tuic(parsed, params)
    raise ValueError(f"Unsupported protocol: {scheme}")


def _read_config(path="config.json"):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_config(cfg, path="config.json"):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def _candidate_tags(cfg):
    """可用于健康检查/轮换的 outbound tag 列表。
    多节点（node-1..node-N）逐个返回；单节点 / urltest 池模式只返回当前 final。"""
    outs = [o for o in (cfg.get("outbounds") or []) if isinstance(o, dict)]
    final = str((cfg.get("route") or {}).get("final") or "proxy")
    if any(o.get("type") in ("urltest", "selector") for o in outs):
        return [final]
    nodes = [str(o.get("tag")) for o in outs if str(o.get("tag", "")).startswith("node-")]
    if len(nodes) > 1:
        return nodes
    return [final]


def _set_route_final(tag: str) -> int:
    try:
        cfg = _read_config()
    except Exception as e:
        print(f"❌ 读取 config.json 失败: {e}")
        return 1
    tags = [str(o.get("tag")) for o in (cfg.get("outbounds") or []) if isinstance(o, dict)]
    if tag not in tags:
        print(f"❌ config.json 中不存在 outbound: {tag}")
        return 1
    route = cfg.setdefault("route", {})
    old = route.get("final")
    route["final"] = tag
    _write_config(cfg)
    print(f"route.final: {old} -> {tag}")
    return 0


def run_cli(args) -> int:
    """命令行辅助（供工作流做节点健康检查/切换，输出不含任何节点地址或凭据）：
      --list-nodes          打印候选 outbound tag（空格分隔）
      --current-final       打印当前 route.final
      --set-final <tag>     修改 config.json 的 route.final"""
    if args[0] == "--list-nodes":
        try:
            cfg = _read_config()
        except Exception as e:
            print(f"❌ 读取 config.json 失败: {e}")
            return 1
        print(" ".join(_candidate_tags(cfg)))
        return 0
    if args[0] == "--current-final":
        try:
            cfg = _read_config()
        except Exception as e:
            print(f"❌ 读取 config.json 失败: {e}")
            return 1
        print(str((cfg.get("route") or {}).get("final") or ""))
        return 0
    if args[0] == "--set-final" and len(args) == 2:
        return _set_route_final(args[1])
    print("Usage: proxy_handler.py [--list-nodes | --current-final | --set-final <tag>]")
    return 2


def main():
    args = sys.argv[1:]
    if args:
        sys.exit(run_cli(args))

    proxy_url = os.environ.get("PROXY_URL", "").strip()
    if not proxy_url:
        print("PROXY_URL is empty, skipping sing-box config generation.")
        sys.exit(0)

    uris = _split_proxy_urls(proxy_url)
    if not uris:
        print("No valid proxy URI found in PROXY_URL.")
        sys.exit(1)

    print(f"Proxy URI(s) detected: {len(uris)}  (details masked)")
    parsed_items = []
    for idx, uri in enumerate(uris, 1):
        scheme = uri.split("://")[0].lower()
        try:
            sc, ob = _parse_proxy_uri(uri)
            parsed_items.append((sc, ob))
            print(f"  node #{idx}: protocol={scheme} parsed OK")
        except Exception as e:
            print(f"  node #{idx}: protocol={scheme} parse failed: {e}")

    if not parsed_items:
        print("No valid proxy node parsed from PROXY_URL.")
        sys.exit(1)

    outbounds = None
    final_tag = "proxy"
    proto_desc = ""
    node_count = len(parsed_items)

    # anytls 单节点 + pool.json：沿用池模式（节点 + urltest）
    if len(parsed_items) == 1 and parsed_items[0][0] == "anytls":
        pool = _load_pool()
        if pool:
            node_obs = _build_pool_outbounds(parsed_items[0][1], pool)
            if node_obs:
                outbounds = node_obs
                final_tag = "proxy"
                proto_desc = "anytls (pool + urltest)"
                node_count = len(pool)
                print(f"  Pool mode: {node_count} nodes + urltest")

    if outbounds is None:
        if len(parsed_items) == 1:
            scheme, outbound = parsed_items[0]
            outbound["tag"] = "proxy"
            outbounds = [outbound, {"type": "direct", "tag": "direct"}]
            final_tag = "proxy"
            proto_desc = scheme
            node_count = 1
        else:
            nodes = []
            for i, (scheme, ob) in enumerate(parsed_items, 1):
                ob["tag"] = f"node-{i}"
                nodes.append(ob)
            outbounds = nodes + [{"type": "direct", "tag": "direct"}]
            final_tag = "node-1"
            proto_desc = ",".join(sorted({s for s, _ in parsed_items}))
            print(f"  Multi-node mode: {node_count} nodes, initial route.final=node-1")

    config = {
        "log": {"level": "info", "timestamp": True},
        "inbounds": [
            {
                "type": "http",
                "tag": "http-in",
                "listen": LISTEN_HOST,
                "listen_port": LISTEN_PORT,
            }
        ],
        "outbounds": outbounds,
        # Without this, curl through the HTTP inbound has no outbound to use.
        "route": {"final": final_tag},
    }

    with open("config.json", "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

    # 输出脱敏：只打印协议类型和节点数量，不打印 server / port / 凭据
    print("sing-box config.json generated.")
    print(f"  Inbound: http://{LISTEN_HOST}:{LISTEN_PORT}")
    print(f"  Outbound protocol: {proto_desc}")
    print(f"  Nodes: {node_count}  (server/port/credentials masked)")


if __name__ == "__main__":
    main()
