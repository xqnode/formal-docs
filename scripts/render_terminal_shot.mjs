#!/usr/bin/env node
/**
 * 将真实终端命令与实跑输出渲染为 2× Retina 无损深色终端 WebP 截图。
 * 零第三方 npm 依赖：直连本机 Chrome/Edge headless CDP + ffmpeg libwebp -lossless 1。
 *
 * 用法：
 *   node scripts/render_terminal_shot.mjs --input spec.json --out /abs/path/shot.webp [--width 1160]
 *
 * 注意：仅允许传入真实执行捕获的终端输出，严禁编造或伪造运行结果。
 */
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

function parseArgs(argv) {
  const args = { width: 1160, chrome: "", ffmpeg: "ffmpeg" };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (k === "--input") args.input = argv[++i];
    else if (k === "--out") args.out = argv[++i];
    else if (k === "--width") args.width = Number(argv[++i]);
    else if (k === "--chrome") args.chrome = argv[++i];
    else if (k === "--ffmpeg") args.ffmpeg = argv[++i];
    else if (k === "--help" || k === "-h") {
      console.log("Usage: node render_terminal_shot.mjs --input <spec.json> --out <out.webp> [--width 1160]");
      process.exit(0);
    }
  }
  if (!args.input || !args.out) {
    throw new Error("必须提供 --input <spec.json> 与 --out <out.webp>");
  }
  return args;
}

function findChrome(explicit) {
  if (explicit && fs.existsSync(explicit)) return explicit;
  const candidates =
    process.platform === "win32"
      ? [
          "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
          "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
          "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
          "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
        ]
      : process.platform === "darwin"
        ? ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
        : ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"];
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  throw new Error("未找到本机 Chrome/Edge，请通过 --chrome 指定可执行文件路径");
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderHtml(spec, width) {
  const title = escapeHtml(spec.title || "Terminal");
  const blocks = Array.isArray(spec.blocks) ? spec.blocks : [];
  const blockHtml = blocks
    .map((blk) => {
      const parts = [];
      if (blk.prompt || blk.command) {
        parts.push(
          `<span class="prompt">${escapeHtml(blk.prompt || "$")}</span> <span class="cmd">${escapeHtml(blk.command || "")}</span>`
        );
      }
      for (const item of blk.lines || []) {
        const line = typeof item === "string" ? { text: item } : item;
        const text = escapeHtml(line.text || "");
        const badge = line.badge
          ? `<span class="badge bg-${escapeHtml(line.badgeColor || line.tone || "green")}">${escapeHtml(line.badge)}</span>`
          : "";
        if (line.tone === "green" || line.tone === "purple" || line.tone === "amber") {
          parts.push(`<span class="hl-${line.tone}">${text}${badge}</span>`);
        } else if (line.tone === "ok") {
          parts.push(`<span class="ok">${text}</span>${badge}`);
        } else if (line.tone === "dim") {
          parts.push(`<span class="dim">${text}</span>${badge}`);
        } else {
          parts.push(`${text}${badge}`);
        }
      }
      return parts.join("\n");
    })
    .join('\n<div class="sep"></div>');

  const legendItems = Array.isArray(spec.legend) ? spec.legend : [];
  const legendHtml = legendItems.length
    ? `<div class="legend">${legendItems
        .map(
          (l) =>
            `<span><span class="tag bg-${escapeHtml(l.color || "green")}">${escapeHtml(l.tag || "")}</span>${escapeHtml(l.text || "")}</span>`
        )
        .join("")}</div>`
    : "";

  return `<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    background: #ffffff;
    padding: 12px;
    font-family: "Cascadia Code", "JetBrains Mono", Consolas, "Microsoft YaHei", monospace;
    -webkit-font-smoothing: antialiased;
  }
  .term {
    width: ${width}px;
    background: #0f172a;
    border-radius: 12px;
    overflow: hidden;
    box-shadow: 0 8px 24px rgba(15, 23, 42, 0.16);
    border: 1px solid #1e293b;
  }
  .bar {
    height: 36px;
    background: #1e293b;
    display: flex;
    align-items: center;
    padding: 0 14px;
    gap: 8px;
    border-bottom: 1px solid #334155;
  }
  .dot { width: 11px; height: 11px; border-radius: 50%; }
  .r { background: #ef4444; }
  .y { background: #f59e0b; }
  .g { background: #22c55e; }
  .title {
    margin-left: 8px;
    color: #94a3b8;
    font-size: 13px;
    font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
  }
  .content {
    padding: 16px 20px 18px;
    color: #e2e8f0;
    font-size: 12.2px;
    line-height: 1.75;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .prompt { color: #38bdf8; font-weight: 600; }
  .cmd { color: #f8fafc; }
  .dim { color: #94a3b8; }
  .ok { color: #4ade80; font-weight: 600; }
  .hl-green { display: block; background: rgba(16, 185, 129, 0.16); border-left: 3px solid #10b981; margin: 3px -20px; padding: 3px 20px 3px 17px; }
  .hl-purple { display: block; background: rgba(139, 92, 246, 0.18); border-left: 3px solid #8b5cf6; margin: 3px -20px; padding: 3px 20px 3px 17px; }
  .hl-amber { display: block; background: rgba(245, 158, 11, 0.16); border-left: 3px solid #f59e0b; margin: 3px -20px; padding: 3px 20px 3px 17px; }
  .badge { float: right; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; font-size: 11.5px; font-weight: 600; color: #fff; padding: 0 9px; border-radius: 999px; line-height: 20px; }
  .legend { display: flex; flex-wrap: wrap; gap: 12px; padding: 10px 20px; background: #162033; border-top: 1px solid #1e293b; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; font-size: 12px; color: #cbd5e1; }
  .tag { display: inline-block; color: #fff; font-weight: 600; padding: 1px 8px; border-radius: 999px; margin-right: 6px; font-size: 11.5px; }
  .bg-green { background: #059669; }
  .bg-purple { background: #7c3aed; }
  .bg-amber { background: #d97706; }
  .sep { border-top: 1px dashed #334155; margin: 10px 0; }
</style>
</head>
<body>
  <div class="term" id="capture">
    <div class="bar"><span class="dot r"></span><span class="dot y"></span><span class="dot g"></span><span class="title">${title}</span></div>
    <div class="content">${blockHtml}</div>
    ${legendHtml}
  </div>
</body>
</html>`;
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitDevTools(port) {
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      if (res.ok) {
        const page = (await res.json()).find((t) => t.type === "page");
        if (page?.webSocketDebuggerUrl) return page.webSocketDebuggerUrl;
      }
    } catch {}
    await sleep(120);
  }
  throw new Error("Chrome DevTools 启动超时");
}

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.ready = new Promise((res, rej) => {
      this.ws.onopen = res;
      this.ws.onerror = rej;
    });
    this.ws.onmessage = (e) => {
      const msg = JSON.parse(e.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { res, rej } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) rej(new Error(JSON.stringify(msg.error)));
        else res(msg.result);
      }
    };
  }
  async send(method, params = {}) {
    await this.ready;
    const id = this.nextId++;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  close() {
    this.ws.close();
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const spec = JSON.parse(fs.readFileSync(args.input, "utf8"));
  const width = Number(spec.width || args.width || 1160);
  const chromeBin = findChrome(args.chrome);
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "formal-docs-term-"));
  const debugPort = 9300 + Math.floor(Math.random() * 400);

  const chrome = spawn(
    chromeBin,
    [
      "--headless=new",
      "--disable-gpu",
      `--remote-debugging-port=${debugPort}`,
      `--user-data-dir=${userDataDir}`,
      `--window-size=${width + 80},1400`,
      "--force-device-scale-factor=2",
      "about:blank",
    ],
    { stdio: "ignore" }
  );

  let cdp;
  try {
    const wsUrl = await waitDevTools(debugPort);
    cdp = new CDP(wsUrl);
    await cdp.send("Page.enable");
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: width + 80,
      height: 1400,
      deviceScaleFactor: 2,
      mobile: false,
    });
    const html = renderHtml(spec, width);
    await cdp.send("Page.navigate", { url: "data:text/html;charset=utf-8," + encodeURIComponent(html) });
    await sleep(250);
    const evalRes = await cdp.send("Runtime.evaluate", {
      expression: `(() => {
        const r = document.getElementById('capture').getBoundingClientRect();
        return { x: Math.floor(r.left - 8), y: Math.floor(r.top - 8), width: Math.ceil(r.width + 16), height: Math.ceil(r.height + 16) };
      })()`,
      returnByValue: true,
    });
    const rect = evalRes.result.value;
    const shot = await cdp.send("Page.captureScreenshot", {
      format: "png",
      captureBeyondViewport: true,
      clip: { ...rect, scale: 1 },
    });
    const pngPath = path.join(userDataDir, "shot.png");
    fs.writeFileSync(pngPath, Buffer.from(shot.data, "base64"));
    fs.mkdirSync(path.dirname(path.resolve(args.out)), { recursive: true });
    execFileSync(args.ffmpeg, ["-y", "-i", pngPath, "-c:v", "libwebp", "-lossless", "1", args.out], {
      stdio: "ignore",
    });
    console.log(JSON.stringify({ out: path.resolve(args.out), width: rect.width * 2, height: rect.height * 2 }));
  } finally {
    if (cdp) {
      try { cdp.close(); } catch {}
    }
    try { chrome.kill("SIGKILL"); } catch {}
    await sleep(300);
    try { fs.rmSync(userDataDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch {}
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
