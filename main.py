#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import json
import time
import subprocess
import requests
from seleniumbase import SB

TG_CHAT_ID   = os.environ.get("TG_CHAT_ID") or ""
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN") or ""

BASE_URL = "https://dashboard.katabump.com"
KATABUMP_COOKIES_RAW = os.environ.get("KATABUMP_COOKIES") or ""

def load_accounts():
    raw = os.environ.get("USERS_JSON", "")
    if not raw:
        email = os.environ.get("KATABUMP_EMAIL", "")
        pwd   = os.environ.get("KATABUMP_PASSWORD", "")
        if email:
            return [{"email": email, "password": pwd}]
        print("❌ 未配置 USERS_JSON 或 KATABUMP_EMAIL/KATABUMP_PASSWORD")
        return []
    try:
        users = json.loads(raw)
        accounts = []
        for u in users:
            accounts.append({
                "email": u.get("username") or u.get("email") or "",
                "password": u.get("password") or "",
            })
        return [a for a in accounts if a["email"]]
    except Exception as e:
        print(f"❌ USERS_JSON 解析失败: {e}")
        return []

ACCOUNTS = load_accounts()
CURRENT_EMAIL = ""
LAST_EXIT_IP = ""

def send_tg_message(status_icon, status_text, time_left=""):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("ℹ️ 未配置 TG_BOT_TOKEN 或 TG_CHAT_ID，跳过 Telegram 推送。")
        return
    local_time = time.gmtime(time.time() + 8 * 3600)
    current_time_str = time.strftime("%Y-%m-%d %H:%M:%S", local_time)
    email = CURRENT_EMAIL
    if '@' in email:
        name, domain = email.split('@', 1)
        if len(name) > 4:
            masked_email = f"{name[:2]}****{name[-2:]}@{domain}"
        else:
            masked_email = f"{name}@{domain}"
    else:
        masked_email = (email[:2] + '****') if email else "未知"
    detail = (time_left or "").strip()
    text = (
        f"🇫🇷 katabump 续期通知\n\n"
        f"{status_icon} {status_text}\n"
        f"👤 续期账户: {masked_email}\n"
        f"⏱️ 续期时间: {current_time_str}"
    )
    if detail:
        text += f"\n📋 详情: {detail}"
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": TG_CHAT_ID, "text": text}
    try:
        r = requests.post(url, json=payload, timeout=10)
        if r.status_code == 200:
            print("📩 Telegram 通知发送成功！")
        else:
            print(f"⚠️ Telegram 通知发送失败: {r.text}")
    except Exception as e:
        print(f"⚠️ Telegram 通知发送异常: {e}")

_EXISTS_JS = """
(function(){
    return document.querySelector('input[name="cf-turnstile-response"]') !== null;
})()
"""

_SOLVED_JS = """
(function(){
    var i = document.querySelector('input[name="cf-turnstile-response"]');
    return !!(i && i.value && i.value.length > 20);
})()
"""

_WININFO_JS = """
(function(){
    return {
        sx: window.screenX || 0,
        sy: window.screenY || 0,
        ow: window.outerWidth || 0,
        oh: window.outerHeight || 800,
        iw: window.innerWidth || 0,
        ih: window.innerHeight || 768
    };
})()
"""

def js_fill_input(sb, selector: str, text: str):
    safe_text = text.replace('\\', '\\\\').replace('"', '\\"')
    sb.execute_script(f"""
    (function(){{
        var el = document.querySelector('{selector}');
        if (!el) return;
        var nativeInputValueSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
        if (nativeInputValueSetter) {{
            nativeInputValueSetter.call(el, "{safe_text}");
        }} else {{
            el.value = "{safe_text}";
        }}
        el.dispatchEvent(new Event('input', {{ bubbles: true }}));
        el.dispatchEvent(new Event('change', {{ bubbles: true }}));
    }})()
    """)

def _activate_window():
    for cls in ["chrome", "chromium", "Chromium", "Chrome", "google-chrome"]:
        try:
            r = subprocess.run(["xdotool", "search", "--onlyvisible", "--class", cls], capture_output=True, text=True, timeout=3)
            wids = [w for w in r.stdout.strip().split("\n") if w.strip()]
            if wids:
                subprocess.run(["xdotool", "windowactivate", "--sync", wids[0]], timeout=3, stderr=subprocess.DEVNULL)
                time.sleep(0.2)
                return
        except Exception:
            pass
    try:
        subprocess.run(["xdotool", "getactivewindow", "windowactivate"], timeout=3, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def _xdotool_click(x: int, y: int):
    _activate_window()
    try:
        subprocess.run(["xdotool", "mousemove", "--sync", str(x), str(y)], timeout=3, stderr=subprocess.DEVNULL)
        time.sleep(0.15)
        subprocess.run(["xdotool", "click", "1"], timeout=2, stderr=subprocess.DEVNULL)
    except Exception:
        os.system(f"xdotool mousemove {x} {y} click 1 2>/dev/null")

def _load_proxy_config():
    try:
        with open("config.json", "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _proxy_node_tags():
    """返回可显式轮换的节点 tag 列表（PROXY_URL 配了多个节点时由 proxy_handler 生成
    node-1..node-N）。单节点或 urltest/selector 池模式返回 []，表示无法靠重启换 IP。"""
    cfg = _load_proxy_config()
    if not cfg:
        return []
    outs = cfg.get("outbounds") or []
    if any(isinstance(o, dict) and o.get("type") in ("urltest", "selector") for o in outs):
        return []
    tags = [
        o.get("tag")
        for o in outs
        if isinstance(o, dict) and str(o.get("tag", "")).startswith("node-")
    ]
    return tags if len(tags) > 1 else []


def _probe_exit_ip(timeout=20) -> str:
    """经代理查询当前出口 IP，用于判断切换节点是否真的生效。"""
    try:
        proxies = None
        if os.environ.get("IS_PROXY", "false").lower() == "true":
            proxy_str = os.environ.get("PROXY_SERVER", "").strip() or "http://127.0.0.1:8080"
            proxies = {"http": proxy_str, "https": proxy_str}
        r = requests.get("https://api.ip.sb/ip", proxies=proxies, timeout=timeout)
        if r.status_code == 200:
            return r.text.strip()
        print(f"  ⚠️ 出口 IP 检测返回 HTTP {r.status_code}")
    except Exception as e:
        print(f"  ⚠️ 出口 IP 检测失败: {e}")
    return ""


def _restart_proxy(route_final=None):
    if not os.path.exists("sing-box"):
        print("  （本环境无 sing-box 可执行文件，跳过代理节点切换）")
        return
    if route_final:
        try:
            cfg = _load_proxy_config()
            if cfg is not None:
                cfg.setdefault("route", {})["final"] = route_final
                with open("config.json", "w", encoding="utf-8") as f:
                    json.dump(cfg, f, indent=2, ensure_ascii=False)
                print(f"\n🔄 切换代理节点 -> {route_final} 并重启 sing-box...")
            else:
                print("\n🔄 重启 sing-box（未读到 config.json，节点不变）...")
        except Exception as e:
            print(f"  ⚠️ 改写 config.json 失败，按原配置重启: {e}")
    else:
        print("\n🔄 重启 sing-box...")
    subprocess.run(["pkill", "-9", "-f", "sing-box"], capture_output=True)
    time.sleep(2)
    log = open("singbox.log", "ab")
    try:
        subprocess.Popen(
            ["./sing-box", "run", "-c", "config.json"],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
    finally:
        log.close()
    time.sleep(26)
    try:
        with open("singbox.log", "rb") as f:
            lines = f.read().decode("utf-8", "ignore").splitlines()
        shown = 0
        for ln in lines[-40:]:
            if ("urltest" in ln or "selected" in ln or "node-" in ln) and shown < 5:
                print("   sing-box:", ln.strip())
                shown += 1
    except Exception:
        pass

def _ensure_connected(sb) -> bool:
    """SeleniumBase 的 UC 验证码辅助方法内部会 disconnect/reconnect chromedriver。
    一旦它的 reconnect 失败被库自己吞掉，之后裸调 sb.driver.xxx 就会 Connection refused，
    所以每次 GUI 辅助调用之后都统一检查并恢复驱动连接。"""
    try:
        driver = sb.driver
        if not hasattr(driver, "is_connected") or driver.is_connected():
            return True
    except Exception:
        pass
    for name in ("connect", "reconnect"):
        try:
            if name == "reconnect":
                sb.driver.reconnect(0.5)
            else:
                sb.driver.connect()
        except Exception as e:
            print(f"  ⚠️ chromedriver {name}() 异常: {e}")
        time.sleep(0.5)
        try:
            if sb.driver.is_connected():
                print("  🔌 chromedriver 已恢复连接")
                return True
        except Exception:
            pass
    print("  ⚠️ chromedriver 处于断连状态且无法恢复")
    return False


def _wait_turnstile_solved(sb, timeout: float, label: str = "") -> bool:
    """轮询 cf-turnstile-response，等待 Cloudflare 写入 token。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if sb.execute_script(_SOLVED_JS):
                if label:
                    print(f"✅ Turnstile 通过（{label}）")
                return True
        except Exception as e:
            print(f"  ⚠️ 读取 Turnstile token 异常: {e}")
            _ensure_connected(sb)
        time.sleep(0.5)
    return False


def _save_debug(sb, name: str):
    """保存截图与页面源码，供 Actions Artifact 排查。"""
    try:
        sb.save_screenshot(f"{name}.png")
        print(f"  📸 已保存截图: {name}.png")
    except Exception as e:
        print(f"  ⚠️ 保存截图失败: {e}")
    try:
        src = sb.get_page_source() or ""
        with open(f"{name}.html", "w", encoding="utf-8") as f:
            f.write(src)
        print(f"  📄 已保存页面源码: {name}.html")
    except Exception as e:
        print(f"  ⚠️ 保存页面源码失败: {e}")


def _cdp_turnstile_iframe_box(sb):
    """用 CDP DOM.getDocument(pierce=True) 穿透 closed shadow root，定位真正的
    Turnstile iframe（JS 的 document.querySelectorAll('iframe') 看不到它），
    返回 iframe 在视口内的坐标 {x, y, w, h, src}（失败返回 None）。"""
    try:
        doc = sb.driver.execute_cdp_cmd("DOM.getDocument", {"depth": -1, "pierce": True})
    except Exception as e:
        print(f"  ⚠️ CDP DOM.getDocument 失败: {e}")
        return None
    found = {"node": None, "src": ""}

    def walk(node):
        if not node or found["node"] is not None:
            return
        if node.get("nodeName") == "IFRAME":
            attrs = node.get("attributes") or []
            amap = {attrs[i]: attrs[i + 1] for i in range(0, len(attrs) - 1, 2)}
            src = amap.get("src", "")
            if "challenges.cloudflare.com" in src or "/turnstile/" in src:
                found["node"] = node
                found["src"] = src
                return
        for child in node.get("children") or []:
            walk(child)
        for shadow_root in node.get("shadowRoots") or []:
            walk(shadow_root)
        if node.get("contentDocument"):
            walk(node["contentDocument"])

    try:
        walk(doc.get("root"))
    except Exception as e:
        print(f"  ⚠️ 解析 CDP DOM 失败: {e}")
        return None
    node = found["node"]
    if not node:
        return None
    try:
        model = sb.driver.execute_cdp_cmd("DOM.getBoxModel", {"nodeId": node["nodeId"]})["model"]
    except Exception as e:
        print(f"  ⚠️ CDP DOM.getBoxModel 失败: {e}")
        return None
    quad = model.get("border") or model.get("content") or []
    if len(quad) < 8:
        return None
    xs, ys = quad[0::2], quad[1::2]
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    return {"x": left, "y": top, "w": right - left, "h": bottom - top, "src": found["src"]}


def _turnstile_click_point(sb, box):
    """把 iframe 视口坐标换算成屏幕坐标；点击位置对准 Turnstile 左上角的复选框。"""
    try:
        wi = sb.execute_script(_WININFO_JS) or {}
    except Exception as e:
        print(f"  ⚠️ 读取窗口信息失败: {e}")
        return None
    if not isinstance(wi, dict):
        return None
    content_left = wi.get("sx", 0) + max(0, wi.get("ow", 0) - wi.get("iw", 0)) / 2.0
    content_top = wi.get("sy", 0) + (wi.get("oh", 800) - wi.get("ih", 768))
    offset_y = min(32.0, max(16.0, box["h"] / 2.0))
    return (content_left + box["x"] + 30, content_top + box["y"] + offset_y)


def _gui_click_disconnected(sb, x: float, y: float):
    """先停掉 chromedriver 再用真实鼠标点击（UC 模式的常规做法），点完恢复连接。"""
    try:
        sb.driver.disconnect()
    except Exception as e:
        print(f"  ⚠️ disconnect 失败: {e}")
    try:
        sb.uc_gui_click_x_y(x, y, timeframe=0.32)
    except Exception as e:
        print(f"  ⚠️ uc_gui_click_x_y 异常: {e}，回退 xdotool 点击")
        _xdotool_click(int(x), int(y))
    finally:
        _ensure_connected(sb)


def handle_turnstile(sb) -> bool:
    print("🔍 处理 Cloudflare Turnstile 验证...")
    # 1) 静默等待：该 widget 多为非交互形态，Cloudflare 校验通过后会自动写入 token
    if _wait_turnstile_solved(sb, 15, "静默通过"):
        return True

    # 记录尚未操作前的组件状态，便于区分"加载即失败"还是"操作后失败"
    try:
        sb.save_screenshot("turnstile_before_action.png")
        print("  📸 已保存操作前的 Turnstile 状态截图: turnstile_before_action.png")
    except Exception as e:
        print(f"  ⚠️ 保存操作前截图失败: {e}")

    box = _cdp_turnstile_iframe_box(sb)
    if box:
        print(f"  📄 CDP 穿透 shadow DOM 找到 Turnstile iframe: "
              f"x={box['x']:.0f} y={box['y']:.0f} w={box['w']:.0f} h={box['h']:.0f} src={box['src'][:80]}")
    else:
        print("  ⚠️ CDP 未定位到 Turnstile iframe（可能未渲染或被拦截）")

    # 2) SeleniumBase 键盘方案：Tab 聚焦 + 空格（适配 iframe 在 closed shadow root 内的情况）
    print("⌨️  [KB] 调用 uc_gui_handle_cf（Tab 聚焦 + 空格）...")
    try:
        sb.uc_gui_handle_cf()
    except Exception as e:
        print(f"  ⚠️ [KB] 调用异常: {e}")
    _ensure_connected(sb)
    if _wait_turnstile_solved(sb, 6, "KB 键盘方案"):
        return True

    # 3) CDP 坐标点击：点 hidden iframe 内复选框所在位置
    for attempt in range(1, 3):
        box = _cdp_turnstile_iframe_box(sb) or box
        if not box:
            print("  ⚠️ [CLICK] 没有 iframe 坐标，跳过点击")
            break
        point = _turnstile_click_point(sb, box)
        if not point:
            print("  ⚠️ [CLICK] 无法换算屏幕坐标，跳过点击")
            break
        print(f"🖱️ [CLICK] 第 {attempt}/2 次点击 Turnstile 复选框，屏幕坐标 ({point[0]:.0f}, {point[1]:.0f})")
        _gui_click_disconnected(sb, point[0], point[1])
        if _wait_turnstile_solved(sb, 6, f"CDP 坐标点击 第 {attempt} 次"):
            return True

    # 4) 兜底：SeleniumBase 自己的盲点方案
    print("🖱️ [SB-BLIND] 调用 uc_gui_click_cf(frame='iframe', retry=True, blind=True)...")
    try:
        sb.uc_gui_click_cf(frame="iframe", retry=True, blind=True)
    except Exception as e:
        print(f"  ⚠️ [SB-BLIND] 调用异常: {e}")
    _ensure_connected(sb)
    if _wait_turnstile_solved(sb, 8, "SB 盲点"):
        return True

    # 悬停在组件上，让 Turnstile 的错误提示（错误码 / Ray ID）显示出来，供随后的失败截图识别
    try:
        hover_box = _cdp_turnstile_iframe_box(sb) or box
        hover_pt = _turnstile_click_point(sb, hover_box) if hover_box else None
        if hover_pt:
            import pyautogui
            pyautogui.moveTo(hover_pt[0] + 60, hover_pt[1] - 8, 0.2)
            time.sleep(1.5)
            print("  🖱️ 已悬停 Turnstile 组件以显示错误码")
    except Exception as e:
        print(f"  ⚠️ 悬停 Turnstile 组件失败: {e}")

    print("  ❌ Turnstile 未通过：Cloudflare 未发放 token（当前出口 IP 可能被风控）")
    return False

def _parse_cookies(raw: str):
    """解析 KATABUMP_COOKIES，支持三种格式：
    1) 浏览器请求头里的 Cookie 字符串：name1=value1; name2=value2
    2) JSON 对象：{"name1": "value1", ...}
    3) JSON 数组（DevTools / 插件导出的 cookie 列表）：[{"name": ..., "value": ...}, ...]"""
    raw = (raw or "").strip()
    if not raw:
        return []
    try:
        if raw.startswith("["):
            arr = json.loads(raw)
            return [c for c in arr if isinstance(c, dict) and c.get("name") and c.get("value") is not None]
        if raw.startswith("{"):
            obj = json.loads(raw)
            if "name" in obj and "value" in obj:
                return [obj]
            return [{"name": str(k), "value": str(v)} for k, v in obj.items()]
    except Exception as e:
        print(f"⚠️ KATABUMP_COOKIES JSON 解析失败，改按 Cookie 头字符串处理: {e}")
    cookies = []
    for part in raw.replace("\n", ";").replace("\r", ";").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k:
            cookies.append({"name": k, "value": v.strip()})
    return cookies


def _is_cloudflare_cookie(name: str) -> bool:
    """Cloudflare 相关 Cookie（cf_clearance / __cf_bm / CF_VERIFIED_DEVICE_* 等）
    绑定导出时的 IP 与 UA，注入到 CI 里不但无效，还可能让 Cloudflare 进入重定向循环。"""
    n = (name or "").strip().lower()
    if n in ("cf_clearance", "__cf_bm", "__cfruid", "__cflb", "_cfuvid",
             "__cf_logged_in", "optanonconsent"):
        return True
    return n.startswith("__cf") or n.startswith("cf_chl") or n.startswith("cf_verified")


def _inject_cookies(sb, cookies, site_cookies=None):
    """通过 CDP Network.setCookie 注入 Cookie。
    尽量复用站点自己设置的 Cookie 的 domain/path（site_cookies），避免出现同名不同域的
    重复 Cookie 导致登录态错乱（容易出现 ERR_TOO_MANY_REDIRECTS）。
    返回 (成功数, 跳过数)。"""
    site_cookies = site_cookies or {}
    fallback_domain = ""
    for sc in site_cookies.values():
        d = str(sc.get("domain") or "")
        if "katabump.com" in d:
            fallback_domain = d
            break
    ok = 0
    skipped = 0
    for c in cookies:
        name = c.get("name")
        if not name or c.get("value") is None:
            continue
        if _is_cloudflare_cookie(name):
            skipped += 1
            continue
        params = {
            "name": str(name),
            "value": str(c.get("value")),
            "secure": True,
        }
        ref = site_cookies.get(name)
        if ref and ref.get("domain"):
            params["domain"] = ref["domain"]
            params["path"] = c.get("path") or ref.get("path") or "/"
        elif fallback_domain:
            params["domain"] = fallback_domain
            params["path"] = c.get("path") or "/"
        else:
            params["url"] = BASE_URL + "/"
            params["path"] = c.get("path") or "/"
        if c.get("httpOnly"):
            params["httpOnly"] = True
        try:
            sb.driver.execute_cdp_cmd("Network.setCookie", params)
            ok += 1
        except Exception as e:
            print(f"  ⚠️ 注入 Cookie {name} 失败: {e}")
    return ok, skipped


def _page_problem(sb) -> str:
    """返回当前页面的异常状态（Chrome 错误页 / Cloudflare 挑战页），正常页面返回空串。"""
    try:
        title = (sb.get_title() or "").strip()
    except Exception:
        title = ""
    low_title = title.lower()
    if low_title in ("dashboard.katabump.com", "katabump.com") \
            or "isn't working" in low_title or "isn\u2019t working" in low_title:
        return f"Chrome 错误页（标题: {title or '空'}）"
    if any(k in low_title for k in ("just a moment", "attention required", "checking your browser")):
        return f"Cloudflare 挑战页（标题: {title}）"
    try:
        src = (sb.get_page_source() or "").lower()
    except Exception:
        src = ""
    if src:
        for code in ("err_too_many_redirects", "err_connection", "err_name_not_resolved",
                     "err_timed_out", "err_cert", "err_ssl", "err_empty_response"):
            if code in src:
                return f"Chrome 错误页（{code.upper()}）"
        if "main-frame-error" in src:
            return "Chrome 错误页（main-frame-error）"
        if "challenge-running" in src or "cf-challenge" in src:
            return "Cloudflare 挑战页"
    return ""


def _dashboard_state(sb):
    """返回 (是否已真正进入 dashboard, 异常原因)。
    URL 是 /dashboard 但页面其实是 Chrome 错误页 / CF 挑战页时不算成功。"""
    try:
        cur_url = sb.get_current_url().split('?')[0].lower()
    except Exception:
        return False, "无法读取当前 URL"
    if not cur_url.startswith(f"{BASE_URL}/dashboard"):
        return False, ""
    problem = _page_problem(sb)
    if problem:
        return False, problem
    return True, ""


def _is_dashboard_page(sb) -> bool:
    return _dashboard_state(sb)[0]


def _open_dashboard_until_ready(sb, reconnect: bool) -> bool:
    """打开 /dashboard 并等待进入；被重定向到登录页 / 出现错误页时尽快返回 False。"""
    try:
        if reconnect:
            sb.uc_open_with_reconnect(BASE_URL + "/dashboard", reconnect_time=8)
        else:
            sb.open(BASE_URL + "/dashboard")
    except Exception as e:
        print(f"  ⚠️ 打开 dashboard 异常: {e}")
    time.sleep(2)
    for _ in range(10):
        ok, problem = _dashboard_state(sb)
        if ok:
            return True
        if problem:
            print(f"  ⚠️ 页面异常: {problem}")
            return False
        try:
            cur = sb.get_current_url().lower()
        except Exception:
            cur = ""
        if "/auth/login" in cur:
            return False
        time.sleep(1)
    return _dashboard_state(sb)[0]


def _try_cookie_login(sb) -> bool:
    """用已登录的 Cookie 直接进 /dashboard，跳过登录页与 Turnstile；失败返回 False 由调用方回退。"""
    cookies = _parse_cookies(KATABUMP_COOKIES_RAW)
    if not cookies:
        return False
    names = ", ".join(str(c.get("name", "?")) for c in cookies)
    print(f"🍪 检测到 KATABUMP_COOKIES（{len(cookies)} 个）: {names}")
    # 先打开一次登录页：一方面过 Cloudflare 的页面级校验，另一方面读取站点自己下发的 Cookie
    # 属性（domain/path），后面按同样的 domain 覆盖注入，避免出现同名重复 Cookie
    try:
        sb.uc_open_with_reconnect(BASE_URL + "/auth/login", reconnect_time=8)
        time.sleep(2)
    except Exception as e:
        print(f"  ⚠️ 打开登录页异常: {e}")
    _ensure_connected(sb)
    site_cookies = {}
    try:
        for c in sb.driver.get_cookies() or []:
            site_cookies[c.get("name")] = c
        if site_cookies:
            brief = ", ".join(f"{k}({v.get('domain')})" for k, v in site_cookies.items())
            print(f"  🍪 站点自身 Cookie: {brief}")
    except Exception as e:
        print(f"  ⚠️ 读取站点 Cookie 失败: {e}")
    injected, skipped = _inject_cookies(sb, cookies, site_cookies)
    msg = f"  🍪 已注入 {injected}/{len(cookies)} 个 Cookie"
    if skipped:
        msg += f"（跳过 {skipped} 个 Cloudflare/无关 Cookie）"
    print(msg + "，访问 dashboard...")
    if _open_dashboard_until_ready(sb, reconnect=False):
        print(f"✅ Cookie 登录成功！(URL: {sb.get_current_url()}, Title: {sb.get_title() or ''})")
        return True
    # 有些情况下第一次跳转页还没稳定，再重新导航一次
    _ensure_connected(sb)
    try:
        sb.open(BASE_URL + "/dashboard")
    except Exception as e:
        print(f"  ⚠️ 重新访问 dashboard 异常: {e}")
    time.sleep(2)
    for _ in range(6):
        ok, problem = _dashboard_state(sb)
        if ok:
            print(f"✅ Cookie 登录成功！(URL: {sb.get_current_url()}, Title: {sb.get_title() or ''})")
            return True
        if problem:
            print(f"  ⚠️ 页面异常: {problem}")
            break
        time.sleep(1)
    try:
        cur = sb.get_current_url()
        title = sb.get_title() or ""
    except Exception:
        cur, title = "(未知)", ""
    print(f"  ⚠️ Cookie 登录未生效（可能已过期/被登出）。(URL: {cur}, Title: {title})")
    _save_debug(sb, "cookie_login_fail")
    return False


def login(sb, email, password) -> bool:
    if KATABUMP_COOKIES_RAW.strip():
        if _try_cookie_login(sb):
            return True
        print("⚠️ Cookie 方式未成功，回退到账号密码登录流程...")
    print(f"🌐 打开登录页面: {BASE_URL}/auth/login")
    sb.uc_open_with_reconnect(BASE_URL + "/auth/login", reconnect_time=8)
    time.sleep(6)
    print("⏳ 等待 Cloudflare 验证通过...")
    cf_passed = False
    for i in range(30):
        page_src = sb.get_page_source() or ""
        if 'input[name="email"]' in page_src.lower() or 'name="email"' in page_src.lower():
            cf_passed = True
            print(f"✅ Cloudflare 验证已通过（{i+1}s）")
            break
        time.sleep(1)
    if not cf_passed:
        print("⚠️ Cloudflare 验证可能未通过，继续尝试...")
    try:
        sb.wait_for_element('input[name="email"]', timeout=15)
    except Exception:
        try:
            sb.wait_for_element('input[name="Email"]', timeout=5)
        except Exception:
            print("❌ 页面未加载出登录表单")
            print(f"  当前 URL: {sb.get_current_url()}")
            print(f"  当前标题: {sb.get_title() or ''}")
            _save_debug(sb, "login_load_fail")
            return False
    print("🍪 关闭可能的 Cookie 弹窗...")
    try:
        for btn in sb.find_elements("button"):
            if "Accept" in (btn.text or ""):
                btn.click()
                time.sleep(0.5)
                break
    except Exception:
        pass
    print("📧 填写邮箱...")
    js_fill_input(sb, 'input[name="email"]', email)
    time.sleep(0.3)
    print("🔑 填写密码...")
    js_fill_input(sb, 'input[name="password"]', password)
    time.sleep(1)
    print("⏳ 等待 Turnstile 验证框出现...")
    ts_found = False
    for i in range(10):
        if sb.execute_script(_EXISTS_JS):
            ts_found = True
            print(f"✅ 检测到 Turnstile（{i+1}s）")
            break
        time.sleep(1)
    if ts_found:
        if not handle_turnstile(sb):
            print("❌ 登录界面的 Turnstile 验证失败")
            _save_debug(sb, "login_turnstile_fail")
            return False
    else:
        print("ℹ️ 未检测到 Turnstile")
    print("🖱️ 敲击回车提交表单...")
    sb.press_keys('input[name="password"]', '\n')
    print("⏳ 等待登录跳转...")
    for _ in range(12):
        time.sleep(1)
        if _is_dashboard_page(sb):
            break
    if _is_dashboard_page(sb):
        print(f"✅ 登录成功！(URL: {sb.get_current_url()}, Title: {sb.get_title() or ''})")
        return True
    print(f"❌ 登录失败，页面未跳转到账户页。(URL: {sb.get_current_url()}, Title: {sb.get_title() or ''})")
    _save_debug(sb, "login_failed")
    return False

def _read_alert(sb):
    try:
        el = sb.find_element("div.alert", timeout=4)
        return (el.text or "").strip()
    except Exception:
        return ""

def _goto_server_detail(sb) -> str:
    """返回状态：ok / not_ready（未到续期时间，已通知）/ fail（页面异常或找不到入口）"""
    print("\n🖥️  正在进入服务器续期页...")
    time.sleep(5)
    alert_text = _read_alert(sb)
    if alert_text and "can't renew" in alert_text.lower():
        print(f"ℹ️  页面顶部提示: {alert_text}")
        send_tg_message("ℹ️", "⚠️ 未到续期时间", alert_text)
        return "not_ready"
    see_link = None
    try:
        see_link = sb.find_element('a[href*="/servers/edit?id="]', timeout=10)
        print(f"✅ 找到链接: {see_link.get_attribute('href')}")
    except Exception:
        print("❌ 未找到 /servers/edit?id= 链接")
        try:
            print(f"  当前 URL: {sb.get_current_url()}")
            print(f"  当前标题: {sb.get_title() or ''}")
            problem = _page_problem(sb)
            if problem:
                print(f"  页面异常: {problem}")
        except Exception:
            pass
        _save_debug(sb, "servers_page_fail")
        return "fail"
    see_link.click()
    time.sleep(5)
    print(f"📄 当前页面: {sb.get_current_url()}")
    return "ok"

def _open_renew_modal(sb) -> bool:
    print("\n🔄 查找 Renew 按钮...")
    try:
        renew_btn = sb.find_element('button[data-bs-target="#renew-modal"]', timeout=10)
    except Exception:
        try:
            renew_btn = sb.find_element('button.btn.btn-outline-primary', timeout=5)
        except Exception:
            print("  ❌ 未找到 Renew 按钮")
            return False
    sb.execute_script("""
        (function(){
            var btn = document.querySelector('button[data-bs-target="#renew-modal"]')
                     || document.querySelector('button.btn.btn-outline-primary');
            if (btn) btn.scrollIntoView({behavior:'smooth',block:'center'});
        })()
    """)
    time.sleep(0.8)
    renew_btn.click()
    print("🖱️ 已点击 Renew 按钮，等待模态框弹出...")
    time.sleep(3)
    try:
        sb.find_element('div.modal.show', timeout=5)
        print("✅ Renew 模态框已弹出")
        return True
    except Exception:
        print("⚠️ 模态框未弹出")
        return False

def _submit_first_renew(sb):
    """点击模态框内第一次 Renew 按钮"""
    print("🖱️  点击第一次 Renew 按钮...")
    try:
        submit = sb.find_element('div.modal.show button.btn-primary', timeout=5)
        submit.click()
    except Exception:
        sb.execute_script("""
            (function(){
                var m = document.querySelector('div.modal.show');
                if (!m) return;
                var bs = m.querySelectorAll('button');
                for (var i = 0; i < bs.length; i++)
                    if (/renew/i.test(bs[i].textContent)) { bs[i].click(); break; }
            })()
        """)
    time.sleep(3)

def _confirm_second_renew(sb):
    """处理二次确认弹窗：点第二次 Renew，然后等待被动 ALTCHA 自动完成"""
    print("\n🔄 检查是否有二次确认弹窗...")
    alert_text = _read_alert(sb)
    if alert_text and ("changing the server type" in alert_text.lower()
                       or "startup command" in alert_text.lower()):
        print(f"⚠️ 检测到确认弹窗，点击第二次 Renew...")
        clicked = False
        try:
            confirm_btn = sb.find_element('div.modal.show button.btn-primary', timeout=5)
            confirm_btn.click()
            clicked = True
            print("✅ 第二次点击 btn-primary")
        except Exception:
            pass
        if not clicked:
            sb.execute_script("""
                (function(){
                    var m = document.querySelector('div.modal.show') || document.body;
                    var bs = m.querySelectorAll('button');
                    for (var i = 0; i < bs.length; i++){
                        var t = (bs[i].textContent || '').toLowerCase();
                        if (t.includes('renew') || t.includes('confirm') ||
                            t.includes('ok') || t.includes('continue'))
                            { bs[i].click(); break; }
                    }
                })()
            """)
            print("✅ JS 第二次点击确认按钮")
    else:
        print("ℹ️ 无二次确认弹窗，继续等待...")
    print("⏳ 等待 30 秒（被动 ALTCHA 自动验证中）...")
    time.sleep(30)

def _check_renew_result(sb):
    print("\n📋 检查续期结果...")
    alert_text = _read_alert(sb)
    if not alert_text:
        time.sleep(3)
        alert_text = _read_alert(sb)
    if alert_text:
        print(f"📩 页面提示: {alert_text}")
        low = alert_text.lower()
        if "can't renew" in low or "unable" in low:
            send_tg_message("⏳", "未到续期时间", alert_text)
        elif any(kw in low for kw in ("renewed", "success", "extended")):
            send_tg_message("✅", "续期成功", alert_text)
        else:
            send_tg_message("ℹ️", "续期操作已执行", alert_text)
    else:
        print("ℹ️ 未检测到明确的提示框，可能续期操作未生效")
        send_tg_message("ℹ️", "续期操作已执行", "未检测到明确提示")

def renew_server(sb) -> bool:
    """返回 True 表示流程正常走完（含"未到续期时间"），False 表示续期失败。"""
    print("\n" + "#" * 25)
    print("  开始自动续期流程")
    print("#" * 25)
    status = _goto_server_detail(sb)
    if status == "not_ready":
        return True
    if status != "ok":
        send_tg_message("❌", "续期失败", "未能进入服务器续期页（未找到 /servers/edit 链接，页面可能异常）")
        return False
    if not _open_renew_modal(sb):
        send_tg_message("❌", "续期失败", "未找到 Renew 按钮或续期弹窗未弹出")
        return False
    _submit_first_renew(sb)
    _confirm_second_renew(sb)
    _check_renew_result(sb)
    return True

def _run_account(sb_kwargs, email, pwd) -> bool:
    global CURRENT_EMAIL, LAST_EXIT_IP
    CURRENT_EMAIL = email
    print("🚀 启动浏览器...")
    try:
        with SB(**sb_kwargs) as sb:
            try:
                sb.open("https://api.ip.sb/ip")
                ip_text = (sb.get_text('body') or '').strip()
                LAST_EXIT_IP = ip_text
                print(f"📍  当前出口IP: {ip_text}")
            except Exception:
                pass
            try:
                if login(sb, email, pwd):
                    if renew_server(sb):
                        return True
                    print("\n❌ 续期流程失败，终止该账号本次尝试。")
                    return False
                print("\n❌ 登录失败，终止该账号续期操作。")
                send_tg_message("❌", "登录失败", "未知")
                return False
            except Exception as e:
                print(f"\n❌ 账号 {email} 处理异常: {e}")
                _ensure_connected(sb)
                _save_debug(sb, "account_exception")
                send_tg_message("❌", f"处理异常: {e}", "未知")
                return False
    except Exception as e:
        print(f"\n❌ 账号 {email} 启动/退出异常: {e}")
        send_tg_message("❌", f"处理异常: {e}", "未知")
        return False

def main():
    print("#" * 25)
    print("   katabump 自动登录续期")
    print("#" * 25)
    if not ACCOUNTS:
        print("❌ 没有可用的账号，退出。")
        raise SystemExit(1)
    IS_PROXY = os.environ.get("IS_PROXY", "false").lower() == "true"
    proxy_str = os.environ.get("PROXY_SERVER", "").strip() or "http://127.0.0.1:8080"
    sb_kwargs = {"uc": True, "headless": False}
    if IS_PROXY:
        print(f"🔗 挂载代理: {proxy_str}")
        sb_kwargs["proxy"] = proxy_str
    else:
        print("🌐 未使用代理，直连访问")
    print(f"👥 共 {len(ACCOUNTS)} 个账号待处理")
    ok_count = 0
    global LAST_EXIT_IP
    configured_max = int(os.environ.get("NODE_ATTEMPTS") or "3")
    node_tags = _proxy_node_tags()
    if node_tags:
        max_attempts = max(1, min(configured_max, len(node_tags)))
        print(f"🔀 检测到 {len(node_tags)} 个可轮换节点，每个账号最多尝试 {max_attempts} 次")
    else:
        max_attempts = 1
        if configured_max > 1:
            print("ℹ️ 当前只有单个代理出口（重启也不会换 IP），已自动关闭重复重试；"
                  "如需多节点重试，请在 PROXY_URL 中配置多个节点链接（换行/逗号分隔）")
    for idx, acc in enumerate(ACCOUNTS, 1):
        email = acc["email"]
        pwd   = acc["password"]
        print("\n" + "=" * 25)
        print(f"  处理账号 {idx}/{len(ACCOUNTS)}: {email}")
        print("=" * 25)
        acc_ok = False
        LAST_EXIT_IP = ""
        for attempt in range(1, max_attempts + 1):
            print(f"  ── 节点尝试 {attempt}/{max_attempts} ──")
            if attempt > 1:
                next_tag = node_tags[(attempt - 1) % len(node_tags)]
                _restart_proxy(route_final=next_tag)
                prev_ip = LAST_EXIT_IP
                new_ip = _probe_exit_ip()
                if new_ip:
                    print(f"  🌐 切换后出口IP: {new_ip}")
                if prev_ip and new_ip and new_ip == prev_ip:
                    print(f"  ⚠️ 切换节点后出口 IP 未变化（仍为 {new_ip}），跳过剩余重试")
                    break
            if _run_account(sb_kwargs, email, pwd):
                acc_ok = True
                break
        if acc_ok:
            ok_count += 1
        else:
            print(f"❌ 账号 {email} 所有尝试均失败")
            send_tg_message("❌", "节点尝试均失败", f"共尝试 {max_attempts} 次")
    print("\n" + "#" * 25)
    print(f"  全部账号处理完毕: {ok_count}/{len(ACCOUNTS)} 成功")
    print("#" * 25)
    if ok_count < len(ACCOUNTS):
        raise SystemExit(1)

if __name__ == "__main__":
    main()
