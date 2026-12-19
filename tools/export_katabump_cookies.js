/*
 * Katabump Cookie 导出小工具（贴到浏览器 DevTools Console 里运行）
 *
 * ── 用法 1：自动模式（最简单，但读不到 HttpOnly 的 Cookie）──────────────
 *   1. 在已登录的 https://dashboard.katabump.com 页面打开 DevTools → Console
 *   2. 把本文件全部内容粘贴进去回车
 *   3. 如果输出 "✅ 关键 Cookie 已拿到"，Cookie 头已经复制到剪贴板，
 *      直接存成 GitHub secret：KATABUMP_COOKIES
 *
 * ── 用法 2：完整模式（能拿到 HttpOnly 的 katabump_s / kata_t）────────────
 *   1. DevTools → Network → 刷新页面
 *   2. 找到 dashboard.katabump.com 的文档请求（名称 dashboard，类型 document）
 *   3. 右键 → Copy → Copy as cURL (bash)   （Windows 上选 bash 版，cmd 版也兼容）
 *   4. 回到 Console，运行（把粘贴内容放在反引号里）：
 *        kbCookiesFromCurl(`在这里粘贴 Copy as cURL 的内容`)
 *      会自动提取 Cookie、打印并复制 KATABUMP_COOKIES 所需的 Cookie 头。
 *
 * 注意：导出的内容是登录凭据，不要发到公开地方或提交进仓库。
 */
(function () {
  var MUST_HAVE = ["katabump_s", "kata_t"]; // 判断关键 Cookie 是否齐全

  function parseHeader(header) {
    var out = {};
    String(header || "")
      .split(/;\s*/)
      .forEach(function (kv) {
        var i = kv.indexOf("=");
        if (i > 0) out[kv.slice(0, i).trim()] = kv.slice(i + 1).trim();
      });
    return out;
  }

  function report(pairs) {
    var names = Object.keys(pairs);
    var header = names
      .map(function (n) {
        return n + "=" + pairs[n];
      })
      .join("; ");
    var missing = MUST_HAVE.filter(function (n) {
      return names.indexOf(n) === -1;
    });
    console.log(
      "%c共 " + names.length + " 个 Cookie：" + names.join(", "),
      "font-weight:bold"
    );
    if (missing.length) {
      console.warn(
        "⚠️ 缺少关键 Cookie: " +
          missing.join(", ") +
          "（多半是 HttpOnly，document.cookie / cookieStore 读不到）。" +
          "请用完整模式：复制 Copy as cURL (bash) 后运行 kbCookiesFromCurl(`粘贴内容`)"
      );
    } else {
      console.log("%c✅ 关键 Cookie 已拿到", "color:green;font-weight:bold");
    }
    var text =
      "Cookie 头（KATABUMP_COOKIES 格式）:\n" +
      header +
      "\n\nJSON 数组格式:\n" +
      JSON.stringify(
        names.map(function (n) {
          return { name: n, value: pairs[n] };
        })
      );
    console.log(text);
    window.__kbCookieHeader = header;
    try {
      if (typeof copy === "function") {
        copy(header);
        console.log(
          "📋 已把 Cookie 头复制到剪贴板（如未生效，请手动复制上面那行）"
        );
      }
    } catch (e) {}
    console.log(
      "%c⚠️ 这是登录凭据，不要发到公开地方；直接粘贴到 GitHub secret KATABUMP_COOKIES 即可。",
      "color:#e67e22"
    );
    return header;
  }

  // 从 Chrome "Copy as cURL" 的文本里提取 Cookie（-b / --cookie / -H 'cookie: ...' 三种写法）
  window.kbCookiesFromCurl = function (curl) {
    var text = String(curl || "")
      .replace(/\\\r?\n/g, " ") // bash 风格续行
      .replace(/\^\r?\n/g, " "); // cmd 风格续行
    var cookie = "";
    var m;
    var hRe = /(?:-H|--header)\s+(['"])cookie:\s*([\s\S]*?)\1/gi;
    while ((m = hRe.exec(text))) {
      cookie += (cookie ? "; " : "") + m[2];
    }
    var bRe = /(?:^|\s)(?:-b|--cookie)\s+(['"])([\s\S]*?)\1/gi;
    while ((m = bRe.exec(text))) {
      cookie += (cookie ? "; " : "") + m[2];
    }
    if (!cookie) {
      console.error(
        "❌ 没找到 Cookie：请确认复制的是 Copy as cURL (bash)，且这条请求带了 Cookie 头"
      );
      return "";
    }
    cookie = cookie.replace(/^cookie:\s*/i, "");
    return report(parseHeader(cookie));
  };

  // 自动模式：优先 cookieStore（Chrome 新 API），失败回退 document.cookie
  (async function () {
    var pairs = {};
    try {
      if (window.cookieStore && cookieStore.getAll) {
        var list = await cookieStore.getAll();
        list.forEach(function (c) {
          pairs[c.name] = c.value;
        });
      }
    } catch (e) {}
    if (!Object.keys(pairs).length) {
      pairs = parseHeader(document.cookie);
    }
    if (!Object.keys(pairs).length) {
      console.warn(
        "⚠️ 当前页面没有读到任何 Cookie：请在 https://dashboard.katabump.com 的页面上运行，" +
          "或使用完整模式 kbCookiesFromCurl(`...`)"
      );
      return;
    }
    report(pairs);
  })();
})();
