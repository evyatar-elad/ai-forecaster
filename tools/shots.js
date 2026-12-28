// node tools/shots.js OUTDIR [name ...]: opens the pages of tools/scenarios.py in a real browser, phone and
// desktop, with the clock set to the scenario and no network, saves <name>-phone.png / <name>-desk.png and
// reports JavaScript errors, text wider than the screen and (on the phone) sideways scrolling.
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
(async () => {
  const dir = path.resolve(process.argv[2]), only = process.argv.slice(3);
  const pages = JSON.parse(fs.readFileSync(path.join(dir, 'pages.json'))).filter(p => !only.length || only.includes(p.name));
  const b = await chromium.launch();
  const bad = [];
  const one = async (p, kind) => {
    const c = await b.newContext({ viewport: kind === 'phone' ? { width: 390, height: 844 } : { width: 1366, height: 860 },
      locale: 'he-IL', timezoneId: 'Asia/Jerusalem', isMobile: kind === 'phone', serviceWorkers: 'block' });
    await c.route('**/*', r => r.request().url().startsWith('file:') ? r.continue() : r.abort());
    const g = await c.newPage();
    // the map library comes from the network, which is blocked here: its absence is not a fault
    g.on('pageerror', e => e.message === 'L is not defined' || bad.push(`${p.name} ${kind}: ${e.message}`));
    await g.clock.install({ time: p.t });
    await g.goto('file://' + p.file, { waitUntil: 'load' });
    await g.clock.runFor(1500);
    const wide = await g.evaluate(() => {
      const w = document.documentElement.clientWidth;
      return { over: document.documentElement.scrollWidth - w, head: (document.querySelector('#nowHead') || {}).innerText || '' };
    });
    if (wide.over > 2) bad.push(`${p.name} ${kind}: the page is ${wide.over}px wider than the screen`);
    if (!wide.head) bad.push(`${p.name} ${kind}: no headline on screen`);
    await g.screenshot({ path: path.join(dir, `${p.name}-${kind}.png`) });
    await c.close();
  };
  const jobs = pages.flatMap(p => [[p, 'phone'], [p, 'desk']]);
  await Promise.all([0, 1, 2].map(async () => { while (jobs.length) await one(...jobs.shift()); }));
  await b.close();
  console.log(bad.length ? 'PROBLEMS:\n - ' + bad.join('\n - ') : `${pages.length} pages x 2 sizes: no script errors, nothing too wide`);
  process.exit(bad.length ? 1 : 0);
})();
