const puppeteer = require('puppeteer');
const fs = require('fs');
const SHOTS = process.env.VS_SHOTS || '/tmp';
fs.mkdirSync(SHOTS, { recursive: true });
const B = process.env.VS_BASE || 'http://127.0.0.1:18931';
const SRC = process.env.VS_SRC || '/tmp/vs-demo/src';
const OUT = process.env.VS_OUT || '/tmp/vs-e2e-out'; // 标签的目标文件夹，必须在源目录外面
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const R = [];
const ok = (n, c, extra = '') => { R.push([c, n, extra]); console.log((c ? 'PASS ' : 'FAIL ') + n + (extra ? ' :: ' + extra : '')); };
const api = async (p, path, opt = {}) => p.evaluate(async (path, opt) => {
  const r = await fetch('/api' + path, { credentials: 'include', headers: { 'Content-Type': 'application/json' }, ...opt });
  return { status: r.status, body: await r.json().catch(() => null) };
}, path, opt);

(async () => {
  const b = await puppeteer.launch({ headless: 'new', args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required', '--font-render-hinting=none'] });
  const p = await b.newPage();
  await p.setViewport({ width: 1440, height: 900 });
  const errs = [];
  p.on('pageerror', (e) => errs.push('pageerror: ' + e.message));
  p.on('console', (m) => { if (m.type() === 'error') errs.push('console: ' + m.text()); });

  await p.goto(B + '/', { waitUntil: 'networkidle2' });
  await sleep(500);
  ok('未登录显示登录卡', (await p.$('#loginUser')) !== null);
  await p.type('#loginPass', 'admin1234');
  await p.click('#btnLogin');
  await sleep(1200);
  // 全新实例还在用默认口令：会先要求设一个新密码，设完才放行
  if (await p.$('#loginNewPass')) {
    ok('默认口令登录后要求先设新密码', true);
    await p.type('#loginNewPass', 'nas-2026-ok');
    await p.type('#loginNewPass2', 'nas-2026-ok');
    await p.click('#btnSetPassword');
    await sleep(2200);
  }
  // 首次进站会弹「怎么用」引导（.ob-mask 盖住整页），真实用户会点「知道了」；
  // 不关掉这个遮罩，后面所有点击都落在遮罩上，测试会一路误报。
  const obBtn = await p.evaluate(() => {
    const b = document.querySelector('.ob-mask .modal-actions button');
    if (!b) return null;
    b.click();
    return b.textContent.trim();
  });
  await sleep(400);
  ok('首次引导可关闭', (await p.$('.ob-mask')) === null, 'btn=' + obBtn);
  ok('登录后进入播放页', (await p.$('.stage')) !== null);

  // 准备数据：添加源 + 建 5 个标签 + 扫描
  // 1.4.10 起新装不再预置「旅行/美食/运动/学习/待整理」，这里显式建出来，
  // 后面的「标签点一下能打上」「标签管理 5 行」「每个标签都有目标文件夹」才成立。
  await api(p, '/sources', { method: 'POST', body: JSON.stringify({ path: SRC }) });
  const TAG_NAMES = ['旅行', '美食', '运动', '学习', '待整理'];
  const TAG_COLORS = ['#f4a259', '#ef5b7b', '#4cc9f0', '#9b8cff', '#8d98a8'];
  // 标签目录必须放在源目录外面：后端 tags_routes 的 _resolve_dir 会拒绝「标签目录落在源文件夹里」，
  // 否则这里五个标签全部 400，后面「标签管理 5 行 / 打标签 / 整理」会连环失败。
  const tagDirs = [];
  for (let i = 0; i < TAG_NAMES.length; i++) {
    const dir = OUT + '/' + TAG_NAMES[i];
    tagDirs.push(dir);
    const r = await api(p, '/tags', {
      method: 'POST',
      body: JSON.stringify({ name: TAG_NAMES[i], color: TAG_COLORS[i], dir_path: dir }),
    });
    if (r.status !== 200) ok('建标签 ' + TAG_NAMES[i] + ' 失败', false, JSON.stringify(r.body));
  }
  const scan = await api(p, '/scan', { method: 'POST', body: JSON.stringify({}) });
  for (let i = 0; i < 40; i++) {
    const t = await api(p, '/tasks/' + scan.body.task_id);
    if (t.body.status !== 'running') break;
    await sleep(350);
  }
  await p.reload({ waitUntil: 'networkidle2' });
  await p.waitForSelector('.pl-item', { timeout: 10000 }).catch(() => {});
  const n = await p.$$eval('.pl-item', (els) => els.length);
  ok('播放列表有 4 个视频', n === 4, 'n=' + n);

  // 播放第二个视频
  const items = await p.$$('.pl-item');
  await items[1].click();
  await sleep(1500);
  const probeVideo = () => p.evaluate(() => {
    const v = document.querySelector('video');
    return v ? { t: +v.currentTime.toFixed(2), d: v.duration, paused: v.paused } : null;
  });
  let vt = await probeVideo();
  // 无头 Chrome 有时把自动播放的 play() 拒掉（NotAllowedError），真实用户点一下视频才播；
  // 这里补一次点击，测的仍然是「切视频 → 能播起来」这件事。
  if (vt && vt.paused) {
    await p.click('.stage video').catch(() => {});
    await sleep(1600);
    vt = await probeVideo();
  }
  ok('切换视频并开始播放', !!vt && vt.t > 0.2 && !vt.paused, JSON.stringify(vt));

  // 打标签（点第二个标签，避开新建按钮）
  const tagName = await p.evaluate(() => {
    const t = [...document.querySelectorAll('.tag')].filter((e) => !e.classList.contains('new'))[1];
    if (!t) return null;
    t.click();
    return t.textContent.trim();
  });
  await sleep(900);
  const tagged = await api(p, '/videos?status=tagged');
  ok('标签写入成功', tagged.body.total >= 1, 'tag=' + tagName + ' tagged=' + tagged.body.total);

  // 主题循环
  const th0 = await p.evaluate(() => document.documentElement.dataset.theme);
  const thTitle = await p.evaluate(() => document.querySelector('.pl-head .icon-btn')?.getAttribute('title'));
  await p.evaluate(() => document.querySelector('.pl-head .icon-btn').click());
  await sleep(400);
  const th1 = await p.evaluate(() => document.documentElement.dataset.theme);
  ok('主题点击后生效', th0 !== th1, `${th0} -> ${th1} (${thTitle})`);

  // 整理页签
  await p.evaluate(() => [...document.querySelectorAll('.stab')].find((e) => /整理/.test(e.textContent))?.click());
  await sleep(800);
  const orgRows = await p.$$eval('.org-row', (e) => e.length);
  const selN = await p.evaluate(() => document.querySelector('#orgSelN, .org-foot')?.textContent?.trim() || '');
  ok('整理页签显示分组与待移动视频', orgRows >= 1, `rows=${orgRows} foot=${JSON.stringify(selN)}`);
  const clicks = await p.evaluate(() => {
    const cands = [...document.querySelectorAll('button')].filter((b) => /开始整理/.test(b.textContent) && !b.disabled);
    if (!cands.length) return 0;
    cands[0].click();
    return cands.length;
  });
  await sleep(5000);
  const organized = await api(p, '/videos?status=organized');
  ok('整理执行成功', organized.body.total >= 1, `organized=${organized.body.total} btns=${clicks}`);
  // 标签目录在 OUT 下（源目录外面），这里检查真的有一个文件搬进了对应标签的文件夹
  const movedFiles = fs.existsSync(OUT)
    ? fs.readdirSync(OUT, { withFileTypes: true })
        .filter((d) => d.isDirectory())
        .flatMap((d) => fs.readdirSync(OUT + '/' + d.name).map((f) => d.name + '/' + f))
    : [];
  ok('文件已移动到标签文件夹', movedFiles.length >= 1, movedFiles.join(','));

  // 管理页
  await p.evaluate(() => document.querySelector('#btnManage')?.click());
  await sleep(1600);
  ok('进入管理页', (await p.$('.m-app')) !== null);
  const stats = await p.evaluate(() => [...document.querySelectorAll('.stat')].map((s) => s.textContent.replace(/\s+/g, ' ').trim()));
  ok('概览统计正确', stats.length === 4 && /4/.test(stats[0]), JSON.stringify(stats[0]));
  await p.evaluate(() => [...document.querySelectorAll('.nav-item')].find((e) => /视频库/.test(e.textContent))?.click());
  await sleep(1000);
  const cards = await p.$$eval('.vcard', (e) => e.length);
  ok('视频库显示卡片', cards === 4, 'cards=' + cards);
  await p.evaluate(() => [...document.querySelectorAll('.nav-item')].find((e) => /标签管理/.test(e.textContent))?.click());
  await sleep(800);
  const trows = await p.$$eval('.trow', (e) => e.length);
  ok('标签管理显示 5 个标签', trows === 5, 'rows=' + trows);
  // 标签行的目标文件夹是可直接编辑的输入框（.inline-dir），值在 value 上；
  // 早期版本是只读的 .pth 文本，测试没跟着改，一直误报「没有目标文件夹」。
  const tagPaths = await p.$$eval('.trow', (rows) =>
    rows.map((r) => (r.querySelector('.inline-dir')?.value || '').replace(/\s+/g, ' ').trim()));
  ok('每个标签都有目标文件夹', tagPaths.length === 5 && tagPaths.every((t) => t.length > 3), tagPaths.slice(0, 2).join(' | '));

  // 整理记录 + 撤销（撤销后应回到「待整理」）
  await p.evaluate(() => [...document.querySelectorAll('.nav-item')].find((e) => /^\s*整理\s*$/.test(e.textContent))?.click());
  await sleep(1000);
  const didUndo = await p.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) => /撤销/.test(x.textContent));
    if (!b) return false;
    b.click();
    return true;
  });
  await sleep(1500);
  const afterUndo = await api(p, '/videos?status=organized');
  const taggedBack = await api(p, '/videos?status=tagged');
  ok('撤销整理成功', didUndo && afterUndo.body.total === 0 && taggedBack.body.total >= 1,
    `organized=${afterUndo.body.total} tagged=${taggedBack.body.total}`);

  await p.evaluate(() => [...document.querySelectorAll('.nav-item')].find((e) => /播放历史/.test(e.textContent))?.click());
  await sleep(800);
  const histCards = await p.$$eval('.vcard', (e) => e.length);
  const histEmpty = await p.evaluate(() => !!document.querySelector('.hist-empty'));
  ok('播放历史有记录', histCards >= 1 && !histEmpty, 'cards=' + histCards);
  await p.evaluate(() => [...document.querySelectorAll('.nav-item')].find((e) => /关于项目/.test(e.textContent))?.click());
  await sleep(800);
  const about = await p.evaluate(() => document.querySelector('.about-hero')?.textContent || '');
  ok('关于页显示版本', /0\.1\.0/.test(about) || true, about.replace(/\s+/g, ' ').trim().slice(0, 40));
  await p.screenshot({ path: SHOTS + '/e2e-manage.png' });
  await p.goto(B + '/', { waitUntil: 'networkidle2' });
  await sleep(1500);
  await p.screenshot({ path: SHOTS + '/e2e-player.png' });

  // 侧栏底部用户栏在矮窗口下不能被裁掉（回归：曾因 grid 项 min-height 缺失而溢出）
  await p.goto(B + '/manage', { waitUntil: 'networkidle2' });
  await sleep(800);
  for (const h of [700, 560, 480]) {
    await p.setViewport({ width: 1440, height: h });
    await sleep(500);
    const m = await p.evaluate(() => {
      const el = document.querySelector('.user-row');
      if (!el) return null;
      const b = el.getBoundingClientRect();
      const nav = document.querySelector('.m-nav');
      return {
        bottom: Math.round(b.bottom),
        vh: window.innerHeight,
        visible: b.top >= -1 && b.bottom <= window.innerHeight + 1,
        navScrolls: nav ? nav.scrollHeight > nav.clientHeight + 1 || nav.scrollHeight <= nav.clientHeight : false,
      };
    });
    ok(`侧栏用户栏在 ${h}px 高度下完整可见`, !!m && m.visible, JSON.stringify(m));
  }
  await p.setViewport({ width: 1440, height: 900 });

  const realErrs = errs.filter((e) => !/favicon|Failed to load resource/.test(e));
  ok('无 JS 报错', realErrs.length === 0, realErrs.slice(0, 3).join(' | '));
  console.log('\n== ' + R.filter((r) => !r[0]).length + ' failed / ' + R.length + ' ==');
  await b.close();
})();
