// Join the frames, the captions and the sound. node edit.mjs [--draft] [--local]
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync } from 'node:fs'
import ffmpeg from '@ffmpeg-installer/ffmpeg'

const draft = process.argv.includes('--draft')
const set = process.argv.includes('--local') ? '-local' : ''
const time = JSON.parse(readFileSync('timeline.json', 'utf8'))
const total = Math.round(time.duration * time.fps)
const step = draft ? 2 : 1
const picture = f => draft ? `build/film/draft/${String(f).padStart(4, '0')}.jpg` : `build/film/frames/${String(f).padStart(4, '0')}.png`
for (let f = 0; f < total; f += step) if (!existsSync(picture(f))) throw new Error(`Missing frame ${f}`)

// Consecutive caption frames form one input with its own start time.
const runs = []
for (let f = 0; f < total; f++) {
  if (!existsSync(`build/film/overlay${set}/${String(f).padStart(4, '0')}.png`)) continue
  const last = runs.at(-1)
  if (last && last.end === f) last.end++
  else runs.push({ start: f, end: f + 1 })
}
const input = draft
  ? ['-framerate', String(time.fps / 2), '-pattern_type', 'glob', '-i', 'build/film/draft/*.jpg']
  : ['-framerate', String(time.fps), '-start_number', '0', '-i', 'build/film/frames/%04d.png']
const args = ['-loglevel', 'error', '-y', ...input, '-i', `build/film/mix${set}.wav`]
for (const run of runs) args.push('-framerate', String(time.fps), '-start_number', String(run.start), '-i', `build/film/overlay${set}/%04d.png`)
// A light grain hides the banding of the smooth paper. The captions stay clean.
const chain = [`[0:v]fps=${time.fps},scale=1920:1080:flags=lanczos,format=gbrp16le,noise=alls=3:allf=t[v0]`]
runs.forEach((run, i) => {
  chain.push(`[${i + 2}:v]trim=end_frame=${run.end - run.start},setpts=PTS+${run.start / time.fps}/TB[c${i}]`)
  chain.push(`[v${i}][c${i}]overlay=eof_action=pass:format=auto[v${i + 1}]`)
})
chain.push(`[v${runs.length}]fade=t=out:st=${time.duration - 0.6}:d=0.6,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v]`)
mkdirSync('renders', { recursive: true })
const output = draft ? `renders/red-phone-draft${set}.mp4` : `renders/red-phone${set}.mp4`
execFileSync(ffmpeg.path, [...args, '-filter_complex', chain.join(';'), '-map', '[v]', '-map', '1:a', '-t', String(time.duration),
  '-c:v', 'libx264', '-preset', 'slow', '-crf', draft ? '23' : '16', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
  '-c:a', 'aac', '-b:a', '256k', '-movflags', '+faststart', output], { stdio: 'inherit' })
console.log(output)
