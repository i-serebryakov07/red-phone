// Capture the MacBook screen and the captions, one image per film frame.
// node screen.mjs [screen|overlay] [seconds ...]
// With --local, time the captions to the local voices. The picture on the screen stays the same.
import { copyFileSync, mkdirSync, readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'
import { homedir } from 'node:os'
import puppeteer from 'puppeteer-core'
import { getInstalledBrowsers } from '@puppeteer/browsers'

const time = JSON.parse(readFileSync('timeline.json', 'utf8'))
const local = process.argv.includes('--local')
if (local) Object.assign(time.events, time.local)
const words = JSON.parse(readFileSync(`build/film/voice${local ? '-local' : ''}/words.json`, 'utf8'))
const [asked, ...moments] = process.argv.slice(2).filter(a => a !== '--local')
const only = local ? 'overlay' : asked
const chrome = (await getInstalledBrowsers({ cacheDir: `${homedir()}/.cache/puppeteer` })).at(-1)
const browser = await puppeteer.launch({ executablePath: chrome.executablePath, args: ['--allow-file-access-from-files'] })
const shot = name => { const [a, b] = time.shots[name]; return [Math.round(a * time.fps), Math.round(b * time.fps)] }
const E = time.events
const jobs = {
  screen: { file: 'index', width: 1512, height: 982, scale: 1.75, type: 'jpeg',
    ranges: ['07-usb', '08-mac', '09-build', '13-choice', '15-dark'].map(shot) },
  overlay: { file: 'overlay', width: 1920, height: 1080, scale: 1, type: 'png',
    ranges: [shot('04-request'), shot('12-earpiece'), [Math.round(E.ready * time.fps), shot('15-dark')[1]], shot('17-title')] },
}
// The page must sit beside its photographs.
for (const theme of ['light', 'dark']) copyFileSync(`build/film/photo-${theme}.jpg`, `screen/photo-${theme}.jpg`)
for (const [name, job] of Object.entries(jobs)) {
  if (only && only !== name) continue
  const folder = `build/film/${name}${local ? '-local' : ''}`
  mkdirSync(folder, { recursive: true })
  const frames = moments.length ? moments.map(s => Math.round(s * time.fps))
    : job.ranges.flatMap(([a, b]) => Array.from({ length: b - a + 2 }, (_, i) => a - 1 + i))
  const lanes = 3
  await Promise.all(Array.from({ length: lanes }, async (_, lane) => {
    const page = await browser.newPage()
    await page.setViewport({ width: job.width, height: job.height, deviceScaleFactor: job.scale })
    await page.goto(pathToFileURL(`screen/${job.file}.html`).href)
    for (let i = lane; i < frames.length; i += lanes) {
      const ready = `(async () => { render(${frames[i] / time.fps}, ${JSON.stringify(time)}, ${JSON.stringify(words)});
        await document.fonts.ready; await Promise.all(['light', 'dark'].map(n => { const p = new Image(); p.src = 'photo-' + n + '.jpg'; return p.decode() })) })()`
      await page.evaluate(name === 'screen' ? ready : ready.replace(/await Promise.all.*$/s, '})()'))
      await page.screenshot({ path: `${folder}/${String(frames[i]).padStart(4, '0')}.${job.type === 'png' ? 'png' : 'jpg'}`,
        type: job.type, ...(job.type === 'jpeg' ? { quality: 95 } : { omitBackground: true }) })
    }
  }))
}
await browser.close()
