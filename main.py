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

def _restart_proxy():
    if not os.path.exists("sing-box"):
        print("  （本环境无 sing-box 可执行文件，跳过代理节点切换）")
        return
    print("\n🔄 重启 sing-box 以切换代理节点...")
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

    print("  ❌ Turnstile 未通过：Cloudflare 未发放 token（当前出口 IP 可能被风控）")
    return False

def login(sb, email, password) -> bool:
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
        cur_url = sb.get_current_url().split('?')[0].lower()
        page_title = sb.get_title() or ""
        if cur_url.startswith(f"{BASE_URL}/dashboard") or "dashboard | katabump" in page_title.lower():
            break
    cur_url = sb.get_current_url().split('?')[0].lower()
    page_title = sb.get_title() or ""
    if cur_url.startswith(f"{BASE_URL}/dashboard") or "dashboard | katabump" in page_title.lower():
        print(f"✅ 登录成功！(URL: {sb.get_current_url()}, Title: {page_title})")
        return True
    print(f"❌ 登录失败，页面未跳转到账户页。(URL: {sb.get_current_url()}, Title: {page_title})")
    _save_debug(sb, "login_failed")
    return False

def _read_alert(sb):
    try:
        el = sb.find_element("div.alert", timeout=4)
        return (el.text or "").strip()
    except Exception:
        return ""

def _goto_server_detail(sb) -> bool:
    print("\n🖥️  正在进入服务器续期页...")
    time.sleep(5)
    alert_text = _read_alert(sb)
    if alert_text and "can't renew" in alert_text.lower():
        print(f"ℹ️  页面顶部提示: {alert_text}")
        send_tg_message("ℹ️", "⚠️ 未到续期时间", alert_text)
        return False
    see_link = None
    try:
        see_link = sb.find_element('a[href*="/servers/edit?id="]', timeout=10)
        print(f"✅ 找到链接: {see_link.get_attribute('href')}")
    except Exception:
        print("❌ 未找到 /servers/edit?id= 链接")
        _save_debug(sb, "servers_page_fail")
        return False
    see_link.click()
    time.sleep(5)
    print(f"📄 当前页面: {sb.get_current_url()}")
    return True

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

def renew_server(sb):
    print("\n" + "#" * 25)
    print("  开始自动续期流程")
    print("#" * 25)
    if not _goto_server_detail(sb):
        return
    if not _open_renew_modal(sb):
        return
    _submit_first_renew(sb)
    _confirm_second_renew(sb)
    _check_renew_result(sb)

def _run_account(sb_kwargs, email, pwd) -> bool:
    global CURRENT_EMAIL
    CURRENT_EMAIL = email
    print("🚀 启动浏览器...")
    try:
        with SB(**sb_kwargs) as sb:
            try:
                sb.open("https://api.ip.sb/ip")
                print(f"📍  当前出口IP: {sb.get_text('body')}")
            except Exception:
                pass
            try:
                if login(sb, email, pwd):
                    renew_server(sb)
                    return True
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
    max_attempts = int(os.environ.get("NODE_ATTEMPTS", "3"))
    for idx, acc in enumerate(ACCOUNTS, 1):
        email = acc["email"]
        pwd   = acc["password"]
        print("\n" + "=" * 25)
        print(f"  处理账号 {idx}/{len(ACCOUNTS)}: {email}")
        print("=" * 25)
        acc_ok = False
        for attempt in range(1, max_attempts + 1):
            print(f"  ── 节点尝试 {attempt}/{max_attempts} ──")
            if attempt > 1:
                _restart_proxy()
            if _run_account(sb_kwargs, email, pwd):
                acc_ok = True
                break
        if acc_ok:
            ok_count += 1
        else:
            print(f"❌ 账号 {email} 所有节点尝试均失败")
            send_tg_message("❌", "节点尝试均失败", f"{max_attempts} 次不同代理节点")
    print("\n" + "#" * 25)
    print(f"  全部账号处理完毕: {ok_count}/{len(ACCOUNTS)} 成功")
    print("#" * 25)
    if ok_count < len(ACCOUNTS):
        raise SystemExit(1)

if __name__ == "__main__":
    main()
